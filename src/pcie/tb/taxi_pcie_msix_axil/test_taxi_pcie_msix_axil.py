#!/usr/bin/env python
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""

Copyright (c) 2022-2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import itertools
import logging
import os
import re
import sys
from contextlib import contextmanager

from cocotb_tools.runner import get_runner
import pytest

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge

from cocotbext.axi import AxiLiteBus, AxiLiteMaster
from cocotbext.axi import AxiStreamBus, AxiStreamSource


try:
    from pcie_if import PcieIfSink, PcieIfTxBus
except ImportError:
    # attempt import from current directory
    sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
    try:
        from pcie_if import PcieIfSink, PcieIfTxBus
    finally:
        del sys.path[0]


@contextmanager
def assert_raises(exc_type, pattern=None):
    try:
        yield
    except exc_type as e:
        if pattern:
            assert re.match(pattern, str(e)), \
                "Correct exception type caught, but message did not match pattern"
        pass
    else:
        raise AssertionError("{} was not raised".format(exc_type.__name__))


class TB(object):
    def __init__(self, dut):
        self.dut = dut

        self.log = logging.getLogger("cocotb.tb")
        self.log.setLevel(logging.DEBUG)

        cocotb.start_soon(Clock(dut.clk, 4, units="ns").start())

        self.axil_master = AxiLiteMaster(AxiLiteBus.from_entity(dut.s_axil), dut.clk, dut.rst)

        self.irq_source = AxiStreamSource(AxiStreamBus.from_entity(dut.s_axis_irq), dut.clk, dut.rst)

        self.tlp_sink = PcieIfSink(PcieIfTxBus.from_entity(dut.tx_wr_req_tlp), dut.clk, dut.rst)

        dut.bus_num.setimmediatevalue(0)
        dut.func_num.setimmediatevalue(0)
        dut.msix_enable.setimmediatevalue(0)
        dut.msix_mask.setimmediatevalue(0)

    def set_idle_generator(self, generator=None):
        if generator:
            self.axil_master.write_if.aw_channel.set_pause_generator(generator())
            self.axil_master.write_if.w_channel.set_pause_generator(generator())
            self.axil_master.read_if.ar_channel.set_pause_generator(generator())

    def set_backpressure_generator(self, generator=None):
        if generator:
            self.axil_master.write_if.b_channel.set_pause_generator(generator())
            self.axil_master.read_if.r_channel.set_pause_generator(generator())
            self.tlp_sink.set_pause_generator(generator())

    async def cycle_reset(self):
        self.dut.rst.setimmediatevalue(0)
        await RisingEdge(self.dut.clk)
        await RisingEdge(self.dut.clk)
        self.dut.rst.value = 1
        await RisingEdge(self.dut.clk)
        await RisingEdge(self.dut.clk)
        self.dut.rst.value = 0
        await RisingEdge(self.dut.clk)
        await RisingEdge(self.dut.clk)


def cycle_pause():
    return itertools.cycle([1, 1, 1, 0])


@cocotb.test()
@cocotb.parametrize(
    ("idle_inserter", [None, cycle_pause]),
    ("backpressure_inserter", [None, cycle_pause]),
)
async def run_test_table_write(dut, idle_inserter=None, backpressure_inserter=None):

    tb = TB(dut)

    byte_lanes = tb.axil_master.write_if.byte_lanes

    await tb.cycle_reset()

    tb.set_idle_generator(idle_inserter)
    tb.set_backpressure_generator(backpressure_inserter)

    for length in range(1, byte_lanes*4):
        for offset in range(byte_lanes):
            tb.log.info("length %d, offset %d", length, offset)
            addr = offset+0x100
            test_data = bytearray([x % 256 for x in range(length)])

            await tb.axil_master.write(addr-4, b'\xaa'*(length+8))

            await tb.axil_master.write(addr, test_data)

            data = await tb.axil_master.read(addr-1, length+2)

            assert data.data == b'\xaa'+test_data+b'\xaa'

    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)


@cocotb.test()
@cocotb.parametrize(
    ("idle_inserter", [None, cycle_pause]),
    ("backpressure_inserter", [None, cycle_pause]),
)
async def run_test_table_read(dut, idle_inserter=None, backpressure_inserter=None):

    tb = TB(dut)

    byte_lanes = tb.axil_master.write_if.byte_lanes

    await tb.cycle_reset()

    tb.set_idle_generator(idle_inserter)
    tb.set_backpressure_generator(backpressure_inserter)

    for length in range(1, byte_lanes*4):
        for offset in range(byte_lanes):
            tb.log.info("length %d, offset %d", length, offset)
            addr = offset+0x100
            test_data = bytearray([x % 256 for x in range(length)])

            await tb.axil_master.write(addr, test_data)

            data = await tb.axil_master.read(addr, length)

            assert data.data == test_data

    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)


@cocotb.test()
@cocotb.parametrize(
    ("idle_inserter", [None, cycle_pause]),
    ("backpressure_inserter", [None, cycle_pause]),
)
async def run_test_msix(dut, idle_inserter=None, backpressure_inserter=None):

    tb = TB(dut)

    tbl_offset = 0
    pba_offset = 2**(tb.axil_master.write_if.address_width-1)

    await tb.cycle_reset()

    tb.set_idle_generator(idle_inserter)
    tb.set_backpressure_generator(backpressure_inserter)

    dut.msix_enable.value = 1

    tb.log.info("Init table")

    for k in range(2**len(dut.s_axis_irq.tdata)):
        await tb.axil_master.write_qword(tbl_offset+k*16+0, 0x1234567800000000 + k*4)
        await tb.axil_master.write_dword(tbl_offset+k*16+8, k)
        await tb.axil_master.write_dword(tbl_offset+k*16+12, 0)

    tb.log.info("Test unmasked interrupts")

    for k in range(8):
        await tb.irq_source.send([k])

    for k in range(8):
        frame = await tb.tlp_sink.recv()
        tlp = frame.to_tlp()

        tb.log.info("TLP: %s", tlp)

        assert tlp.address == 0x1234567800000000 + k*4
        assert tlp.data == k.to_bytes(4, 'little')
        assert tlp.first_be == 0xf

    val = await tb.axil_master.read_dword(pba_offset+0)

    tb.log.info("PBA value: 0x%02x", val)

    assert val == 0x00

    tb.log.info("Test global mask")

    dut.msix_mask.value = 1

    for k in range(8):
        await tb.irq_source.send([k])

    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    while int(dut.s_axis_irq.tvalid.value):
        await RisingEdge(dut.clk)
    for k in range(10):
        await RisingEdge(dut.clk)

    val = await tb.axil_master.read_dword(pba_offset+0)

    tb.log.info("PBA value: 0x%02x", val)

    assert val == 0xff

    dut.msix_mask.value = 0

    for k in range(8):
        frame = await tb.tlp_sink.recv()
        tlp = frame.to_tlp()

        tb.log.info("TLP: %s", tlp)

        assert tlp.address == 0x1234567800000000 + k*4
        assert tlp.data == k.to_bytes(4, 'little')
        assert tlp.first_be == 0xf

    val = await tb.axil_master.read_dword(pba_offset+0)

    tb.log.info("PBA value: 0x%02x", val)

    assert val == 0x00

    tb.log.info("Test vector masks")

    for k in range(8):
        await tb.axil_master.write_dword(tbl_offset+k*16+12, 1)

    for k in range(8):
        await tb.irq_source.send([k])

    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    while int(dut.s_axis_irq.tvalid.value):
        await RisingEdge(dut.clk)
    for k in range(10):
        await RisingEdge(dut.clk)

    val = await tb.axil_master.read_dword(pba_offset+0)

    tb.log.info("PBA value: 0x%02x", val)

    assert val == 0xff

    for k in range(8):
        await tb.axil_master.write_dword(tbl_offset+k*16+12, 0)

    for k in range(8):
        frame = await tb.tlp_sink.recv()
        tlp = frame.to_tlp()

        tb.log.info("TLP: %s", tlp)

        assert tlp.address == 0x1234567800000000 + k*4
        assert tlp.data == k.to_bytes(4, 'little')
        assert tlp.first_be == 0xf

    val = await tb.axil_master.read_dword(pba_offset+0)

    tb.log.info("PBA value: 0x%02x", val)

    assert val == 0x00

    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)


# cocotb runner

tests_dir = os.path.abspath(os.path.dirname(__file__))
rtl_dir = os.path.abspath(os.path.join(tests_dir, '..', '..', 'rtl'))
lib_dir = os.path.abspath(os.path.join(tests_dir, '..', '..', 'lib'))
taxi_src_dir = os.path.abspath(os.path.join(lib_dir, 'taxi', 'src'))


def process_f_files(files):
    lst = {}
    for f in files:
        if f[-2:].lower() == '.f':
            with open(f, 'r') as fp:
                l = fp.read().split()
            for f in process_f_files([os.path.join(os.path.dirname(f), x) for x in l]):
                lst[os.path.basename(f)] = f
        else:
            lst[os.path.basename(f)] = f
    return list(lst.values())


@pytest.mark.parametrize("axil_data_w", [32, 64])
def test_taxi_pcie_msix_axil(request, axil_data_w):
    dut = "taxi_pcie_msix_axil"
    module = os.path.splitext(os.path.basename(__file__))[0]
    toplevel = module

    sources = [
        os.path.join(tests_dir, f"{toplevel}.sv"),
        os.path.join(rtl_dir, f"{dut}.sv"),
        os.path.join(rtl_dir, "taxi_pcie_tlp_if.sv"),
        os.path.join(taxi_src_dir, "axis", "rtl", "taxi_axis_if.sv"),
        os.path.join(taxi_src_dir, "axi", "rtl", "taxi_axil_if.sv"),
    ]

    parameters = {}

    parameters['IRQ_INDEX_W'] = 11
    parameters['AXIL_DATA_W'] = axil_data_w
    parameters['AXIL_ADDR_W'] = parameters['IRQ_INDEX_W']+5
    parameters['TLP_FORCE_64_BIT_ADDR'] = 0

    extra_env = {f'PARAM_{k}': str(v) for k, v in parameters.items()}

    sim_build = os.path.join(tests_dir, "sim_build",
        request.node.name.replace('[', '-').replace(']', ''))

    timescale = ("1ns", "1fs")
    sim = os.getenv("SIM", "verilator")
    waves = bool(int(os.getenv("WAVES", 0)))

    runner = get_runner(sim)
    runner.build(
        sources=sources,
        hdl_toplevel=toplevel,
        parameters=parameters,
        always=True,
        build_dir=sim_build,
        timescale=timescale,
        waves=waves,
    )
    runner.test(
        hdl_toplevel=toplevel,
        test_module=module,
        test_dir=tests_dir,
        parameters=parameters,
        extra_env=extra_env,
        build_dir=sim_build,
        timescale=timescale,
        waves=waves,
    )
