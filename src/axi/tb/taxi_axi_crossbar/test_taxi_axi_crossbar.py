#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""

Copyright (c) 2020-2025 FPGA Ninja, LLC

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

from cocotbext.axi import AxiBus, AxiMaster, AxiRam


class TB(object):
    def __init__(self, dut, read_interleave=1):
        self.dut = dut

        self.log = logging.getLogger("cocotb.tb")
        self.log.setLevel(logging.DEBUG)

        cocotb.start_soon(Clock(dut.clk, 10, units="ns").start())

        self.axi_master = [AxiMaster(AxiBus.from_entity(ch), dut.clk, dut.rst) for ch in dut.s_axi]
        self.axi_ram = [AxiRam(AxiBus.from_entity(ch), dut.clk, dut.rst, size=2**16, read_interleave=read_interleave) for ch in dut.m_axi]

        for ram in self.axi_ram:
            # prevent X propagation from screwing things up - "anything but X!"
            # (X on bid and rid can propagate X to ready/valid)
            ram.write_if.b_channel.bus.bid.setimmediatevalue(0)
            ram.read_if.r_channel.bus.rid.setimmediatevalue(0)

    def set_idle_generator(self, generator=None):
        if generator:
            for master in self.axi_master:
                master.write_if.aw_channel.set_pause_generator(generator())
                master.write_if.w_channel.set_pause_generator(generator())
                master.read_if.ar_channel.set_pause_generator(generator())
            for ram in self.axi_ram:
                ram.write_if.b_channel.set_pause_generator(generator())
                ram.read_if.r_channel.set_pause_generator(generator())

    def set_backpressure_generator(self, generator=None):
        if generator:
            for master in self.axi_master:
                master.write_if.b_channel.set_pause_generator(generator())
                master.read_if.r_channel.set_pause_generator(generator())
            for ram in self.axi_ram:
                ram.write_if.aw_channel.set_pause_generator(generator())
                ram.write_if.w_channel.set_pause_generator(generator())
                ram.read_if.ar_channel.set_pause_generator(generator())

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


s_count = 1
m_count = 1
max_burst_size = 0

if getattr(cocotb, 'top', None) is not None:
    s_count = len(cocotb.top.s_axi)
    m_count = len(cocotb.top.m_axi)

    data_width = len(cocotb.top.s_axi[0].wdata)
    byte_lanes = data_width // 8
    max_burst_size = (byte_lanes-1).bit_length()


def cycle_pause():
    return itertools.cycle([1, 1, 1, 0])


@cocotb.test()
@cocotb.parametrize(
    ("idle_inserter", [None, cycle_pause]),
    ("backpressure_inserter", [None, cycle_pause]),
    ("size", [None]+list(range(max_burst_size))),
    ("s", range(min(s_count, 2))),
    ("m", range(min(m_count, 2))),
)
async def run_test_write(dut, idle_inserter=None, backpressure_inserter=None, size=None, s=0, m=0):

    tb = TB(dut)

    byte_lanes = tb.axi_master[s].write_if.byte_lanes
    max_burst_size = tb.axi_master[s].write_if.max_burst_size

    if size is None:
        size = max_burst_size

    await tb.cycle_reset()

    tb.set_idle_generator(idle_inserter)
    tb.set_backpressure_generator(backpressure_inserter)

    for length in list(range(1, byte_lanes*2))+[1024]:
        for offset in list(range(byte_lanes, byte_lanes*2))+list(range(4096-byte_lanes, 4096)):
            tb.log.info("length %d, offset %d, size %d", length, offset, size)
            ram_addr = offset+0x1000
            addr = ram_addr + m*0x1000000
            test_data = bytearray([x % 256 for x in range(length)])

            tb.axi_ram[m].write(ram_addr-128, b'\xaa'*(length+256))

            await tb.axi_master[s].write(addr, test_data, size=size)

            tb.log.debug("%s", tb.axi_ram[m].hexdump_str((ram_addr & ~0xf)-16, (((ram_addr & 0xf)+length-1) & ~0xf)+48))

            assert tb.axi_ram[m].read(ram_addr, length) == test_data
            assert tb.axi_ram[m].read(ram_addr-1, 1) == b'\xaa'
            assert tb.axi_ram[m].read(ram_addr+length, 1) == b'\xaa'

    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)


@cocotb.test()
@cocotb.parametrize(
    ("idle_inserter", [None, cycle_pause]),
    ("backpressure_inserter", [None, cycle_pause]),
    ("size", [None]+list(range(max_burst_size))),
    ("s", range(min(s_count, 2))),
    ("m", range(min(m_count, 2))),
)
async def run_test_read(dut, idle_inserter=None, backpressure_inserter=None, size=None, s=0, m=0):

    tb = TB(dut)

    byte_lanes = tb.axi_master[s].write_if.byte_lanes
    max_burst_size = tb.axi_master[s].write_if.max_burst_size

    if size is None:
        size = max_burst_size

    await tb.cycle_reset()

    tb.set_idle_generator(idle_inserter)
    tb.set_backpressure_generator(backpressure_inserter)

    for length in list(range(1, byte_lanes*2))+[1024]:
        for offset in list(range(byte_lanes, byte_lanes*2))+list(range(4096-byte_lanes, 4096)):
            tb.log.info("length %d, offset %d, size %d", length, offset, size)
            ram_addr = offset+0x1000
            addr = ram_addr + m*0x1000000
            test_data = bytearray([x % 256 for x in range(length)])

            tb.axi_ram[m].write(ram_addr, test_data)

            data = await tb.axi_master[s].read(addr, length, size=size)

            assert data.data == test_data

    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)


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
            m = random.randrange(len(tb.axi_ram))
            length = random.randint(1, min(512, aperture))
            addr = offset+random.randint(0, aperture-length) + m*0x1000000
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

    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)


@cocotb.test()
async def run_test_decode_error(dut):

    tb = TB(dut)

    await tb.cycle_reset()

    async def run_with_timeout(coro, timeout_ns, name):
        # fail cleanly instead of hanging if the DUT stops accepting traffic
        task = cocotb.start_soon(coro)
        await cocotb.triggers.First(task, Timer(timeout_ns, 'ns'))
        if task.done():
            return task.result()
        task.cancel()
        tb.log.error("%s did not complete within %d ns", name, timeout_ns)
        return None

    # default addressing maps M_COUNT*16MB from address 0; anything beyond
    # that decodes to nothing
    unmapped_addr = 0x04000000

    # a write to an unmapped address must receive a DECERR response...
    resp = await run_with_timeout(tb.axi_master[0].write(unmapped_addr, b'\x00'*32), 10_000, "unmapped write")

    assert resp is not None, "no response to unmapped write"
    assert int(resp.resp) == 3, f"expected DECERR, got {resp.resp}"

    # ...same for a read...
    resp = await run_with_timeout(tb.axi_master[0].read(unmapped_addr, 32), 10_000, "unmapped read")

    assert resp is not None, "no response to unmapped read"
    assert int(resp.resp) == 3, f"expected DECERR, got {resp.resp}"

    # ...and the slave port must remain usable afterwards (regression: decode
    # error completions used to corrupt the admission control counters and
    # permanently block the port)
    test_data = bytearray([x % 256 for x in range(64)])
    ram_addr = 0x1000

    resp = await run_with_timeout(tb.axi_master[0].write(ram_addr, test_data), 50_000, "mapped write after decode error")

    assert resp is not None, "slave port blocked after decode error"

    data = await run_with_timeout(tb.axi_master[0].read(ram_addr, len(test_data)), 50_000, "mapped read after decode error")

    assert data is not None, "slave port blocked after decode error"
    assert data.data == test_data

    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)


@cocotb.test()
async def run_test_read_interleave(dut):

    tb = TB(dut, read_interleave=4)

    await tb.cycle_reset()

    async def run_with_timeout(coros, timeout_ns):
        # fail cleanly instead of hanging if the DUT stops accepting traffic;
        # the coroutines are started concurrently and each is awaited with
        # its own timeout window
        if not isinstance(coros, (list, tuple)):
            coros = [coros]
        tasks = [cocotb.start_soon(c) for c in coros]
        results = []
        for task in tasks:
            await cocotb.triggers.First(task, Timer(timeout_ns, 'ns'))
            if task.done():
                results.append(task.result())
            else:
                task.cancel()
                tb.log.error("operation did not complete within %d ns", timeout_ns)
                results.append(None)
        return results

    # region 0 (m_axi[0]) holds four windows, each preloaded with a distinct
    # constant pattern so any misrouted or reordered beat fails the check
    read_len = 64
    patterns = []

    for k in range(4):
        ram_addr = 0x100 + k*0x100
        fill = bytes([0xa0 + k]) * read_len
        tb.axi_ram[0].write(ram_addr, fill)
        patterns.append(fill)

    # monitor accepted R beats on m_axi[0] to confirm interleaving occurred
    r_seq = []

    async def r_monitor():
        while True:
            await RisingEdge(dut.clk)
            if dut.m_axi[0].rvalid.value == 1 and dut.m_axi[0].rready.value == 1:
                r_seq.append(int(dut.m_axi[0].rid.value))

    cocotb.start_soon(r_monitor())

    # four concurrent reads with distinct IDs into the same region, spread
    # across the available masters; the RAM model behind that m port sees
    # multiple outstanding transactions and interleaves their R beats, so the
    # crossbar must demux beats by rid, reassemble per-transaction streams,
    # and keep admission/thread accounting correct under reordering
    n_masters = len(tb.axi_master)

    coros = []

    for tx in range(4):
        m = tx % n_masters
        arid = tx // n_masters
        coros.append(tb.axi_master[m].read(0x100 + tx*0x100, read_len, arid=arid))

    results = await run_with_timeout(coros, 100_000)

    for tx, resp in enumerate(results):
        assert resp is not None, f"transaction {tx} did not complete"
        assert resp.data == patterns[tx], f"transaction {tx} data mismatch (interleave/reorder corruption)"

    tb.log.info("R beat rid sequence on m_axi[0]: %s", r_seq)

    # confirm the stimulus actually produced interleaving: a rid appearing in
    # more than one contiguous run means its beats were interrupted by beats
    # of another transaction
    runs = {}
    prev = None
    for rid in r_seq:
        if rid != prev:
            runs[rid] = runs.get(rid, 0) + 1
        prev = rid

    assert any(v > 1 for v in runs.values()), "no rid alternation observed - interleaving was not exercised"

    # sanity: sequential traffic still works after the interleave storm
    fill = bytes([0xfe]) * read_len
    tb.axi_ram[0].write(0x800, fill)

    results = await run_with_timeout(tb.axi_master[0].read(0x800, read_len), 50_000)

    assert results[0] is not None, "slave port blocked after interleave storm"
    assert results[0].data == fill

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


@pytest.mark.parametrize("data_w", [8, 16, 32])
@pytest.mark.parametrize("m_count", [1, 4])
@pytest.mark.parametrize("s_count", [1, 4])
def test_taxi_axi_crossbar(request, s_count, m_count, data_w):
    dut = "taxi_axi_crossbar"
    module = os.path.splitext(os.path.basename(__file__))[0]
    toplevel = module

    sources = [
        os.path.join(tests_dir, f"{toplevel}.sv"),
        os.path.join(rtl_dir, f"{dut}.f"),
    ]

    sources = process_f_files(sources)

    parameters = {}

    parameters['S_COUNT'] = s_count
    parameters['M_COUNT'] = m_count
    parameters['DATA_W'] = data_w
    parameters['ADDR_W'] = 32
    parameters['STRB_W'] = parameters['DATA_W'] // 8
    parameters['S_ID_W'] = 8
    parameters['M_ID_W'] = parameters['S_ID_W'] + (s_count-1).bit_length()
    parameters['AWUSER_EN'] = 0
    parameters['AWUSER_W'] = 1
    parameters['WUSER_EN'] = 0
    parameters['WUSER_W'] = 1
    parameters['BUSER_EN'] = 0
    parameters['BUSER_W'] = 1
    parameters['ARUSER_EN'] = 0
    parameters['ARUSER_W'] = 1
    parameters['RUSER_EN'] = 0
    parameters['RUSER_W'] = 1
    parameters['M_REGIONS'] = 1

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
