#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""

Copyright (c) 2020-2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import itertools
import logging
import os
import sys

import pytest
from cocotb_tools.runner import get_runner

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Combine

from cocotbext.eth import EthMacFrame, EthMac
from cocotbext.eth import GmiiFrame, GmiiSource, GmiiSink
from cocotbext.eth import XgmiiFrame
from cocotbext.axi import AxiStreamBus
from cocotbext.uart import UartSource, UartSink

try:
    from baser import BaseRSerdesSource, BaseRSerdesSink
except ImportError:
    # attempt import from current directory
    sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
    try:
        from baser import BaseRSerdesSource, BaseRSerdesSink
    finally:
        del sys.path[0]


class TB:
    def __init__(self, dut, speed=1000e6):
        self.dut = dut

        self.log = logging.getLogger("cocotb.tb")
        self.log.setLevel(logging.DEBUG)

        cocotb.start_soon(Clock(dut.clk_125mhz, 8, units="ns").start())
        cocotb.start_soon(Clock(dut.phy_gmii_clk, 8, units="ns").start())
        cocotb.start_soon(Clock(dut.qsfp1_mgt_refclk_0_p, 6.4, units="ns").start())

        self.gmii_source = GmiiSource(dut.phy_gmii_rxd, dut.phy_gmii_rx_er, dut.phy_gmii_rx_dv,
            dut.phy_gmii_clk, dut.phy_gmii_rst, dut.phy_gmii_clk_en)
        self.gmii_sink = GmiiSink(dut.phy_gmii_txd, dut.phy_gmii_tx_er, dut.phy_gmii_tx_en,
            dut.phy_gmii_clk, dut.phy_gmii_rst, dut.phy_gmii_clk_en)

        self.uart_source = UartSource(dut.uart_rxd, baud=921600, bits=8, stop_bits=1)
        self.uart_sink = UartSink(dut.uart_txd, baud=921600, bits=8, stop_bits=1)

        self.qsfp_sources = []
        self.qsfp_sinks = []

        has_cmac = False

        for quad in dut.gt_quad:
            if dut.MAC_DATA_W.value == 512:
                inst = quad.mac.mac_inst

                has_cmac = True

                mac = EthMac(
                    tx_clk=inst.ch[0].ch_inst.gt.gt_inst.gt_txoutclk,
                    tx_rst=inst.tx_rst_out,
                    tx_bus=AxiStreamBus.from_entity(inst.cmac.cmac_axis_tx),
                    # tx_ptp_time=inst.tx_ptp_ts_out,
                    # tx_ptp_ts=inst.tx_ptp_ts,
                    # tx_ptp_ts_tag=inst.tx_ptp_ts_tag,
                    # tx_ptp_ts_valid=inst.tx_ptp_ts_valid,
                    rx_clk=inst.ch[0].ch_inst.gt.gt_inst.gt_rxoutclk,
                    rx_rst=inst.rx_rst_out,
                    rx_bus=AxiStreamBus.from_entity(inst.cmac.cmac_axis_rx),
                    # rx_ptp_time=inst.rx_ptp_ts_out,
                    ifg=12, speed=100e9
                )

                self.qsfp_sources.append(mac.rx)
                self.qsfp_sinks.append(mac.tx)

            for ch in quad.mac.mac_inst.ch:
                gt_inst = ch.ch_inst.gt.gt_inst

                if has_cmac:
                    clk = 3.102
                    cocotb.start_soon(Clock(gt_inst.gt_txoutclk, clk, units="ns").start())
                    cocotb.start_soon(Clock(gt_inst.gt_rxoutclk, clk, units="ns").start())
                    continue
                elif ch.ch_inst.DATA_W.value == 64:
                    if ch.ch_inst.CFG_LOW_LATENCY.value:
                        clk = 2.482
                        gbx_cfg = (66, [64, 65])
                    else:
                        clk = 2.56
                        gbx_cfg = None
                else:
                    if ch.ch_inst.CFG_LOW_LATENCY.value:
                        clk = 3.102
                        gbx_cfg = (66, [64, 65])
                    else:
                        clk = 3.2
                        gbx_cfg = None

                cocotb.start_soon(Clock(gt_inst.tx_clk, clk, units="ns").start())
                cocotb.start_soon(Clock(gt_inst.rx_clk, clk, units="ns").start())

                self.qsfp_sources.append(BaseRSerdesSource(
                    data=gt_inst.serdes_rx_data,
                    data_valid=gt_inst.serdes_rx_data_valid,
                    hdr=gt_inst.serdes_rx_hdr,
                    hdr_valid=gt_inst.serdes_rx_hdr_valid,
                    clock=gt_inst.rx_clk,
                    slip=gt_inst.serdes_rx_bitslip,
                    reverse=True,
                    gbx_cfg=gbx_cfg
                ))
                self.qsfp_sinks.append(BaseRSerdesSink(
                    data=gt_inst.serdes_tx_data,
                    data_valid=gt_inst.serdes_tx_data_valid,
                    hdr=gt_inst.serdes_tx_hdr,
                    hdr_valid=gt_inst.serdes_tx_hdr_valid,
                    gbx_sync=gt_inst.serdes_tx_gbx_sync,
                    clock=gt_inst.tx_clk,
                    reverse=True,
                    gbx_cfg=gbx_cfg
                ))

        dut.phy_gmii_clk_en.setimmediatevalue(1)

        dut.btnu.setimmediatevalue(0)
        dut.btnl.setimmediatevalue(0)
        dut.btnd.setimmediatevalue(0)
        dut.btnr.setimmediatevalue(0)
        dut.btnc.setimmediatevalue(0)
        dut.sw.setimmediatevalue(0)
        dut.uart_rts.setimmediatevalue(0)

    async def init(self):

        self.dut.rst_125mhz.setimmediatevalue(0)
        self.dut.phy_gmii_rst.setimmediatevalue(0)

        for k in range(10):
            await RisingEdge(self.dut.clk_125mhz)

        self.dut.rst_125mhz.value = 1
        self.dut.phy_gmii_rst.value = 1

        for k in range(10):
            await RisingEdge(self.dut.clk_125mhz)

        self.dut.rst_125mhz.value = 0
        self.dut.phy_gmii_rst.value = 0

        for k in range(10):
            await RisingEdge(self.dut.clk_125mhz)



async def mac_test(tb, source, sink, frame_type=GmiiFrame):
    tb.log.info("Test MAC")

    sink.clear()

    tb.log.info("Multiple small packets")

    count = 64

    pkts = [bytearray([(x+k) % 256 for x in range(60)]) for k in range(count)]

    for p in pkts:
        await source.send(frame_type.from_payload(p))

    for k in range(count):
        rx_frame = await sink.recv()

        tb.log.info("RX frame: %s", rx_frame)

        assert rx_frame.get_payload() == pkts[k]
        assert rx_frame.check_fcs()

    tb.log.info("Multiple large packets")

    count = 32

    pkts = [bytearray([(x+k) % 256 for x in range(1514)]) for k in range(count)]

    for p in pkts:
        await source.send(frame_type.from_payload(p))

    for k in range(count):
        rx_frame = await sink.recv()

        tb.log.info("RX frame: %s", rx_frame)

        assert rx_frame.get_payload() == pkts[k]
        assert rx_frame.check_fcs()

    tb.log.info("MAC test done")


@cocotb.test()
async def run_test(dut):

    tb = TB(dut)

    await tb.init()

    tests = []

    tb.log.info("Wait for block lock")
    for k in range(1200):
        await RisingEdge(dut.clk_125mhz)

    tb.log.info("Start BASE-T MAC loopback test")

    tests.append(cocotb.start_soon(mac_test(tb, tb.gmii_source, tb.gmii_sink, GmiiFrame)))

    ft = XgmiiFrame
    if dut.MAC_DATA_W.value == 512:
        ft = EthMacFrame

    for k in range(len(tb.qsfp_sources)):
        tb.log.info("Start QSFP %d MAC loopback test", k)

        tests.append(cocotb.start_soon(mac_test(tb, tb.qsfp_sources[k], tb.qsfp_sinks[k], ft)))

    await Combine(*tests)

    await RisingEdge(dut.clk_125mhz)
    await RisingEdge(dut.clk_125mhz)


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


@pytest.mark.parametrize("mac_data_w", [32, 64, 512])
def test_fpga_core(request, mac_data_w):
    dut = "fpga_core"
    module = os.path.splitext(os.path.basename(__file__))[0]
    toplevel = dut

    sources = [
        os.path.join(rtl_dir, f"{dut}.sv"),
        os.path.join(taxi_src_dir, "eth", "rtl", "taxi_eth_mac_1g_fifo.f"),
        os.path.join(taxi_src_dir, "eth", "rtl", "us", "taxi_eth_mac_25g_us.f"),
        os.path.join(taxi_src_dir, "eth", "rtl", "us", "taxi_eth_mac_100g_us.f"),
        os.path.join(taxi_src_dir, "xfcp", "rtl", "taxi_xfcp_if_uart.f"),
        os.path.join(taxi_src_dir, "xfcp", "rtl", "taxi_xfcp_switch.sv"),
        os.path.join(taxi_src_dir, "xfcp", "rtl", "taxi_xfcp_mod_apb.f"),
        os.path.join(taxi_src_dir, "xfcp", "rtl", "taxi_xfcp_mod_stats.f"),
        os.path.join(taxi_src_dir, "lss", "rtl", "taxi_mdio_master.sv"),
        os.path.join(taxi_src_dir, "sync", "rtl", "taxi_sync_reset.sv"),
        os.path.join(taxi_src_dir, "sync", "rtl", "taxi_sync_signal.sv"),
        os.path.join(taxi_src_dir, "io", "rtl", "taxi_debounce_switch.sv"),
    ]

    sources = process_f_files(sources)

    parameters = {}

    parameters['SIM'] = "1'b1"
    parameters['VENDOR'] = "\"XILINX\""
    parameters['FAMILY'] = "\"virtexuplus\""
    parameters['CFG_LOW_LATENCY'] = "1'b1"
    parameters['COMBINED_MAC_PCS'] = "1'b1"
    parameters['MAC_DATA_W'] = mac_data_w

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
