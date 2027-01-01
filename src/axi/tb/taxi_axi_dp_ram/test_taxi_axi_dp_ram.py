#!/usr/bin/env python
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""

Copyright (c) 2020-2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import itertools
import logging
import os
import random

from cocotb_tools.runner import get_runner
import pytest

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

from cocotbext.axi import AxiBus, AxiBurstType, AxiMaster


class TB(object):
    def __init__(self, dut):
        self.dut = dut

        self.log = logging.getLogger("cocotb.tb")
        self.log.setLevel(logging.DEBUG)

        cocotb.start_soon(Clock(dut.a_clk, 8, units="ns").start())
        cocotb.start_soon(Clock(dut.b_clk, 10, units="ns").start())

        self.axi_master = []

        self.axi_master.append(AxiMaster(AxiBus.from_entity(dut.s_axi_a), dut.a_clk, dut.a_rst))
        self.axi_master.append(AxiMaster(AxiBus.from_entity(dut.s_axi_b), dut.b_clk, dut.b_rst))

    def set_idle_generator(self, generator=None):
        if generator:
            for axi_master in self.axi_master:
                axi_master.write_if.aw_channel.set_pause_generator(generator())
                axi_master.write_if.w_channel.set_pause_generator(generator())
                axi_master.read_if.ar_channel.set_pause_generator(generator())

    def set_backpressure_generator(self, generator=None):
        if generator:
            for axi_master in self.axi_master:
                axi_master.write_if.b_channel.set_pause_generator(generator())
                axi_master.read_if.r_channel.set_pause_generator(generator())

    async def cycle_reset(self):
        self.dut.a_rst.setimmediatevalue(0)
        self.dut.b_rst.setimmediatevalue(0)
        await RisingEdge(self.dut.a_clk)
        await RisingEdge(self.dut.a_clk)
        self.dut.a_rst.value = 1
        self.dut.b_rst.value = 1
        await RisingEdge(self.dut.a_clk)
        await RisingEdge(self.dut.a_clk)
        self.dut.a_rst.value = 0
        await RisingEdge(self.dut.b_clk)
        self.dut.b_rst.value = 0
        await RisingEdge(self.dut.a_clk)
        await RisingEdge(self.dut.a_clk)


max_burst_size = 0

if getattr(cocotb, 'top', None) is not None:
    data_width = len(cocotb.top.s_axi_a.wdata)
    byte_lanes = data_width // 8
    max_burst_size = (byte_lanes-1).bit_length()


def cycle_pause():
    return itertools.cycle([1, 1, 1, 0])


@cocotb.test()
@cocotb.parametrize(
    ("idle_inserter", [None, cycle_pause]),
    ("backpressure_inserter", [None, cycle_pause]),
    ("size", [None]+list(range(max_burst_size))),
    ("port", [0, 1]),
)
async def run_test_write(dut, port=0, idle_inserter=None, backpressure_inserter=None, size=None):

    tb = TB(dut)

    axi_master = tb.axi_master[port]
    byte_lanes = axi_master.write_if.byte_lanes
    max_burst_size = axi_master.write_if.max_burst_size

    if size is None:
        size = max_burst_size

    await tb.cycle_reset()

    tb.set_idle_generator(idle_inserter)
    tb.set_backpressure_generator(backpressure_inserter)

    for length in list(range(1, byte_lanes*2))+[1024]:
        for offset in list(range(byte_lanes, byte_lanes*2))+list(range(4096-byte_lanes, 4096)):
            tb.log.info("length %d, offset %d, size %d", length, offset, size)
            addr = offset+0x1000
            test_data = bytearray([x % 256 for x in range(length)])

            await axi_master.write(addr-4, b'\xaa'*(length+8))

            await axi_master.write(addr, test_data, size=size)

            data = await axi_master.read(addr-1, length+2)

            assert data.data == b'\xaa'+test_data+b'\xaa'

    await RisingEdge(dut.a_clk)
    await RisingEdge(dut.a_clk)


@cocotb.test()
@cocotb.parametrize(
    ("idle_inserter", [None, cycle_pause]),
    ("backpressure_inserter", [None, cycle_pause]),
    ("size", [None]+list(range(max_burst_size))),
    ("port", [0, 1]),
)
async def run_test_read(dut, port=0, idle_inserter=None, backpressure_inserter=None, size=None):

    tb = TB(dut)

    axi_master = tb.axi_master[port]
    byte_lanes = axi_master.write_if.byte_lanes
    max_burst_size = axi_master.write_if.max_burst_size

    if size is None:
        size = max_burst_size

    await tb.cycle_reset()

    tb.set_idle_generator(idle_inserter)
    tb.set_backpressure_generator(backpressure_inserter)

    for length in list(range(1, byte_lanes*2))+[1024]:
        for offset in list(range(byte_lanes, byte_lanes*2))+list(range(4096-byte_lanes, 4096)):
            tb.log.info("length %d, offset %d, size %d", length, offset, size)
            addr = offset+0x1000
            test_data = bytearray([x % 256 for x in range(length)])

            await axi_master.write(addr, test_data)

            data = await axi_master.read(addr, length, size=size)

            assert data.data == test_data

    await RisingEdge(dut.a_clk)
    await RisingEdge(dut.a_clk)


@cocotb.test()
@cocotb.parametrize(
    ("idle_inserter", [None, cycle_pause]),
    ("backpressure_inserter", [None, cycle_pause]),
)
async def run_test_arb(dut, idle_inserter=None, backpressure_inserter=None):

    tb = TB(dut)

    await tb.cycle_reset()

    tb.set_idle_generator(idle_inserter)
    tb.set_backpressure_generator(backpressure_inserter)

    async def worker(master, offset):
        wr_op = master.init_write(offset, b'\x11\x22\x33\x44')
        rd_op = master.init_read(offset, 4)

        await wr_op.wait()
        await rd_op.wait()

    workers = []

    for k in range(10):
        workers.append(cocotb.start_soon(worker(tb.axi_master[0], k*256)))
        workers.append(cocotb.start_soon(worker(tb.axi_master[1], k*256)))

    while workers:
        await workers.pop(0).join()

    await RisingEdge(dut.a_clk)
    await RisingEdge(dut.a_clk)


@cocotb.test()
@cocotb.parametrize(
    ("idle_inserter", [None, cycle_pause]),
    ("backpressure_inserter", [None, cycle_pause]),
)
async def run_stress_test(dut, idle_inserter=None, backpressure_inserter=None):

    tb = TB(dut)

    await tb.cycle_reset()

    tb.set_idle_generator(idle_inserter)
    tb.set_backpressure_generator(backpressure_inserter)

    async def worker(master, offset, aperture, count=16):
        for k in range(count):
            length = random.randint(1, min(512, aperture))
            addr = offset+random.randint(0, aperture-length)
            test_data = bytearray([x % 256 for x in range(length)])

            await Timer(random.randint(1, 100), 'ns')

            await master.write(addr, test_data)

            await Timer(random.randint(1, 100), 'ns')

            data = await master.read(addr, length)
            assert data.data == test_data

    workers = []

    for k in range(16):
        workers.append(cocotb.start_soon(worker(tb.axi_master[k % len(tb.axi_master)], k*0x1000, 0x1000, count=16)))

    while workers:
        await workers.pop(0).join()

    await RisingEdge(dut.a_clk)
    await RisingEdge(dut.a_clk)


def wrap_beat_addrs(start, num_bytes, length):
    # reference implementation of AXI WRAP burst beat addresses, independent
    # of the models under test: beats increment by the transfer size and wrap
    # to the aligned boundary below when the top of the region is reached
    total = num_bytes*length
    lower = (start // total) * total
    upper = lower + total
    addrs = []
    cur = start
    for n in range(length):
        addrs.append(cur)
        cur += num_bytes
        if cur == upper:
            cur = lower
    return addrs


@cocotb.test()
@cocotb.parametrize(
    ("size", [None]+list(range(max_burst_size))),
    ("port", [0, 1]),
)
async def run_test_wrap(dut, size=None, port=0):

    tb = TB(dut)

    axi_master = tb.axi_master[port]

    if size is None:
        size = axi_master.write_if.max_burst_size

    num_bytes = 2**size

    await tb.cycle_reset()

    base = 0x8000

    for beats in (2, 4, 8, 16):
        total = num_bytes*beats

        # canaries around the working region to catch stray beat placement
        pre_fill = bytes([0xc0 + i % 16 for i in range(32)])
        await axi_master.write(base-32, pre_fill)
        await axi_master.write(base+total, pre_fill)

        for pre in range(1, beats):
            # critical word first style: `pre` beats at the top of the wrap
            # region, the remainder wraps to the bottom
            start = base + total - pre*num_bytes

            test_data = bytearray([(i*11 + 3) % 256 for i in range(total)])

            await axi_master.write(start, test_data, burst=AxiBurstType.WRAP, size=size)

            # read the whole region back with a plain INCR burst and check
            # every beat landed at its spec address
            addrs = wrap_beat_addrs(start, num_bytes, beats)

            expected = bytearray(pre_fill + bytes(total) + pre_fill)
            for n, addr in enumerate(addrs):
                rel = addr - (base-32)
                expected[rel:rel+num_bytes] = test_data[n*num_bytes:(n+1)*num_bytes]

            data = await axi_master.read(base-32, total+64)

            assert data.data == bytes(expected), f"wrap beat placement mismatch at beats {beats} pre {pre}"

            # read back through the master from the wrapped start; beat order
            # must round trip
            resp = await axi_master.read(start, total, burst=AxiBurstType.WRAP, size=size)
            assert bytes(resp.data) == bytes(test_data), "wrapped readback mismatch"

            # read back from a different offset within the region; expectation
            # derived from the region contents in wrap order
            start2 = base + ((pre + 1) % beats)*num_bytes
            addrs2 = wrap_beat_addrs(start2, num_bytes, beats)
            region = bytes(data.data)[32:32+total]
            expected2 = b''.join(region[addr-base:addr-base+num_bytes] for addr in addrs2)

            resp = await axi_master.read(start2, total, burst=AxiBurstType.WRAP, size=size)
            assert bytes(resp.data) == expected2, "offset wrapped readback mismatch"

    await RisingEdge(dut.a_clk)
    await RisingEdge(dut.a_clk)


@cocotb.test()
@cocotb.parametrize(
    ("size", [None]+list(range(max_burst_size))),
    ("port", [0, 1]),
)
async def run_test_fixed(dut, size=None, port=0):

    tb = TB(dut)

    axi_master = tb.axi_master[port]

    byte_lanes = axi_master.write_if.byte_lanes

    if size is None:
        size = axi_master.write_if.max_burst_size

    num_bytes = 2**size

    await tb.cycle_reset()

    base = 0x8000

    for beats in (1, 2, 3, 4, 8, 16):
        total = num_bytes*beats

        # lane offsets within the word that are multiples of the transfer size;
        # start addresses stay aligned to the transfer so the beat count is exact
        for off in range(0, byte_lanes, num_bytes):
            addr = base+off

            tb.log.info("beats %d, offset %d", beats, off)

            # canary around the working region to catch stray beat placement
            pre_fill = bytes([0xc0 + i % 16 for i in range(96)])
            await axi_master.write(base-32, pre_fill)

            # every beat carries distinct data; under a FIXED burst all beats
            # land on the same address, so the final memory contents must be
            # the last beat's data with everything else untouched
            test_data = bytearray([(i*13 + 7) % 256 for i in range(total)])

            await axi_master.write(addr, test_data, burst=AxiBurstType.FIXED, size=size)

            # read the whole canary region back and check placement
            post = bytes((await axi_master.read(base-32, 96)).data)
            rel = off + 32

            assert post[:rel] == pre_fill[:rel], f"beat strayed low: addr 0x{addr:x}"
            assert post[rel:rel+num_bytes] == bytes(test_data[-num_bytes:]), \
                f"fixed write mismatch at addr 0x{addr:x}, got {post[rel:rel+num_bytes].hex()} want {bytes(test_data[-num_bytes:]).hex()}"
            assert post[rel+num_bytes:] == pre_fill[rel+num_bytes:], f"beat strayed high: addr 0x{addr:x}"

            # a FIXED read returns the same data on every beat; expectation
            # derived from the region read back above
            expected = post[rel:rel+num_bytes]*beats

            resp = await axi_master.read(addr, total, burst=AxiBurstType.FIXED, size=size)

            assert len(resp.data) == total, f"fixed read returned {len(resp.data)} bytes, want {total}"
            assert bytes(resp.data) == expected, "fixed readback mismatch"

    await RisingEdge(dut.a_clk)
    await RisingEdge(dut.a_clk)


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


@pytest.mark.parametrize("data_w", [8, 16, 32])
def test_taxi_axi_dp_ram(request, data_w):
    dut = "taxi_axi_dp_ram"
    module = os.path.splitext(os.path.basename(__file__))[0]
    toplevel = module

    sources = [
        os.path.join(tests_dir, f"{toplevel}.sv"),
        os.path.join(rtl_dir, f"{dut}.f"),
    ]

    sources = process_f_files(sources)

    parameters = {}

    parameters['DATA_W'] = data_w
    parameters['ADDR_W'] = 16
    parameters['STRB_W'] = parameters['DATA_W'] // 8
    parameters['ID_W'] = 8
    parameters['A_PIPELINE_OUTPUT'] = 0
    parameters['B_PIPELINE_OUTPUT'] = 0
    parameters['A_INTERLEAVE'] = 0
    parameters['B_INTERLEAVE'] = 0
    parameters['A_WRAP_EN'] = 1
    parameters['B_WRAP_EN'] = 1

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
