#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""

Copyright (c) 2020-2025 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import logging
import os
import struct
import sys

import pytest
from cocotb_tools.runner import get_runner

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, Timer

from cocotbext.axi import AxiStreamBus
from cocotbext.eth import XgmiiFrame
from cocotbext.i2c import I2cMemory
from cocotbext.pcie.core import RootComplex
from cocotbext.pcie.xilinx.us import UltraScalePlusPcieDevice

try:
    from baser import BaseRSerdesSource, BaseRSerdesSink
    from basex import BaseXSerdesSource, BaseXSerdesSink
    import cndm
except ImportError:
    # attempt import from current directory
    sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
    try:
        from baser import BaseRSerdesSource, BaseRSerdesSink
        from basex import BaseXSerdesSource, BaseXSerdesSink
        import cndm
    finally:
        del sys.path[0]


class TB:
    def __init__(self, dut):
        self.dut = dut

        self.log = logging.getLogger("cocotb.tb")
        self.log.setLevel(logging.DEBUG)

        # Clocks
        cocotb.start_soon(Clock(dut.clk_125mhz, 8, units="ns").start())

        # PCIe
        self.rc = RootComplex()

        self.rc.max_payload_size = 0x1  # 256 bytes
        self.rc.max_read_request_size = 0x2  # 512 bytes

        self.dev = UltraScalePlusPcieDevice(
            # configuration options
            pcie_generation=3,
            pcie_link_width=8,
            user_clk_frequency=250e6,
            alignment="dword",
            cq_straddle=False,
            cc_straddle=False,
            rq_straddle=False,
            rc_straddle=False,
            rc_4tlp_straddle=False,
            pf_count=1,
            max_payload_size=1024,
            enable_client_tag=True,
            enable_extended_tag=True,
            enable_parity=False,
            enable_rx_msg_interface=False,
            enable_sriov=False,
            enable_extended_configuration=False,

            pf0_msi_enable=True,
            pf0_msi_count=32,
            pf1_msi_enable=False,
            pf1_msi_count=1,
            pf2_msi_enable=False,
            pf2_msi_count=1,
            pf3_msi_enable=False,
            pf3_msi_count=1,
            pf0_msix_enable=False,
            pf0_msix_table_size=31,
            pf0_msix_table_bir=4,
            pf0_msix_table_offset=0x00000000,
            pf0_msix_pba_bir=4,
            pf0_msix_pba_offset=0x00008000,
            pf1_msix_enable=False,
            pf1_msix_table_size=0,
            pf1_msix_table_bir=0,
            pf1_msix_table_offset=0x00000000,
            pf1_msix_pba_bir=0,
            pf1_msix_pba_offset=0x00000000,
            pf2_msix_enable=False,
            pf2_msix_table_size=0,
            pf2_msix_table_bir=0,
            pf2_msix_table_offset=0x00000000,
            pf2_msix_pba_bir=0,
            pf2_msix_pba_offset=0x00000000,
            pf3_msix_enable=False,
            pf3_msix_table_size=0,
            pf3_msix_table_bir=0,
            pf3_msix_table_offset=0x00000000,
            pf3_msix_pba_bir=0,
            pf3_msix_pba_offset=0x00000000,

            # signals
            # Clock and Reset Interface
            user_clk=dut.pcie_clk,
            user_reset=dut.pcie_rst,
            # user_lnk_up
            # sys_clk
            # sys_clk_gt
            # sys_reset
            # phy_rdy_out

            # Requester reQuest Interface
            rq_bus=AxiStreamBus.from_entity(dut.m_axis_pcie_rq),
            pcie_rq_seq_num0=dut.pcie_rq_seq_num0,
            pcie_rq_seq_num_vld0=dut.pcie_rq_seq_num_vld0,
            pcie_rq_seq_num1=dut.pcie_rq_seq_num1,
            pcie_rq_seq_num_vld1=dut.pcie_rq_seq_num_vld1,
            # pcie_rq_tag0
            # pcie_rq_tag1
            # pcie_rq_tag_av
            # pcie_rq_tag_vld0
            # pcie_rq_tag_vld1

            # Requester Completion Interface
            rc_bus=AxiStreamBus.from_entity(dut.s_axis_pcie_rc),

            # Completer reQuest Interface
            cq_bus=AxiStreamBus.from_entity(dut.s_axis_pcie_cq),
            # pcie_cq_np_req
            # pcie_cq_np_req_count

            # Completer Completion Interface
            cc_bus=AxiStreamBus.from_entity(dut.m_axis_pcie_cc),

            # Transmit Flow Control Interface
            # pcie_tfc_nph_av=dut.pcie_tfc_nph_av,
            # pcie_tfc_npd_av=dut.pcie_tfc_npd_av,

            # Configuration Management Interface
            cfg_mgmt_addr=dut.cfg_mgmt_addr,
            cfg_mgmt_function_number=dut.cfg_mgmt_function_number,
            cfg_mgmt_write=dut.cfg_mgmt_write,
            cfg_mgmt_write_data=dut.cfg_mgmt_write_data,
            cfg_mgmt_byte_enable=dut.cfg_mgmt_byte_enable,
            cfg_mgmt_read=dut.cfg_mgmt_read,
            cfg_mgmt_read_data=dut.cfg_mgmt_read_data,
            cfg_mgmt_read_write_done=dut.cfg_mgmt_read_write_done,
            # cfg_mgmt_debug_access

            # Configuration Status Interface
            # cfg_phy_link_down
            # cfg_phy_link_status
            # cfg_negotiated_width
            # cfg_current_speed
            cfg_max_payload=dut.cfg_max_payload,
            cfg_max_read_req=dut.cfg_max_read_req,
            # cfg_function_status
            # cfg_vf_status
            # cfg_function_power_state
            # cfg_vf_power_state
            # cfg_link_power_state
            # cfg_err_cor_out
            # cfg_err_nonfatal_out
            # cfg_err_fatal_out
            # cfg_local_error_out
            # cfg_local_error_valid
            # cfg_rx_pm_state
            # cfg_tx_pm_state
            # cfg_ltssm_state
            cfg_rcb_status=dut.cfg_rcb_status,
            # cfg_obff_enable
            # cfg_pl_status_change
            # cfg_tph_requester_enable
            # cfg_tph_st_mode
            # cfg_vf_tph_requester_enable
            # cfg_vf_tph_st_mode

            # Configuration Received Message Interface
            # cfg_msg_received
            # cfg_msg_received_data
            # cfg_msg_received_type

            # Configuration Transmit Message Interface
            # cfg_msg_transmit
            # cfg_msg_transmit_type
            # cfg_msg_transmit_data
            # cfg_msg_transmit_done

            # Configuration Flow Control Interface
            cfg_fc_ph=dut.cfg_fc_ph,
            cfg_fc_pd=dut.cfg_fc_pd,
            cfg_fc_nph=dut.cfg_fc_nph,
            cfg_fc_npd=dut.cfg_fc_npd,
            cfg_fc_cplh=dut.cfg_fc_cplh,
            cfg_fc_cpld=dut.cfg_fc_cpld,
            cfg_fc_sel=dut.cfg_fc_sel,

            # Configuration Control Interface
            # cfg_hot_reset_in
            # cfg_hot_reset_out
            # cfg_config_space_enable
            # cfg_dsn
            # cfg_bus_number
            # cfg_ds_port_number
            # cfg_ds_bus_number
            # cfg_ds_device_number
            # cfg_ds_function_number
            # cfg_power_state_change_ack
            # cfg_power_state_change_interrupt
            # cfg_err_cor_in=dut.status_error_cor,
            # cfg_err_uncor_in=dut.status_error_uncor,
            # cfg_flr_in_process
            # cfg_flr_done
            # cfg_vf_flr_in_process
            # cfg_vf_flr_func_num
            # cfg_vf_flr_done
            # cfg_pm_aspm_l1_entry_reject
            # cfg_pm_aspm_tx_l0s_entry_disable
            # cfg_req_pm_transition_l23_ready
            # cfg_link_training_enable

            # Configuration Interrupt Controller Interface
            # cfg_interrupt_int
            # cfg_interrupt_sent
            # cfg_interrupt_pending
            cfg_interrupt_msi_enable=dut.cfg_interrupt_msi_enable,
            cfg_interrupt_msi_mmenable=dut.cfg_interrupt_msi_mmenable,
            cfg_interrupt_msi_mask_update=dut.cfg_interrupt_msi_mask_update,
            cfg_interrupt_msi_data=dut.cfg_interrupt_msi_data,
            cfg_interrupt_msi_select=dut.cfg_interrupt_msi_select,
            cfg_interrupt_msi_int=dut.cfg_interrupt_msi_int,
            cfg_interrupt_msi_pending_status=dut.cfg_interrupt_msi_pending_status,
            cfg_interrupt_msi_pending_status_data_enable=dut.cfg_interrupt_msi_pending_status_data_enable,
            cfg_interrupt_msi_pending_status_function_num=dut.cfg_interrupt_msi_pending_status_function_num,
            cfg_interrupt_msi_sent=dut.cfg_interrupt_msi_sent,
            cfg_interrupt_msi_fail=dut.cfg_interrupt_msi_fail,
            # cfg_interrupt_msix_enable=dut.cfg_interrupt_msix_enable,
            # cfg_interrupt_msix_mask=dut.cfg_interrupt_msix_mask,
            # cfg_interrupt_msix_vf_enable=dut.cfg_interrupt_msix_vf_enable,
            # cfg_interrupt_msix_vf_mask=dut.cfg_interrupt_msix_vf_mask,
            # cfg_interrupt_msix_address=dut.cfg_interrupt_msix_address,
            # cfg_interrupt_msix_data=dut.cfg_interrupt_msix_data,
            # cfg_interrupt_msix_int=dut.cfg_interrupt_msix_int,
            # cfg_interrupt_msix_vec_pending=dut.cfg_interrupt_msix_vec_pending,
            # cfg_interrupt_msix_vec_pending_status=dut.cfg_interrupt_msix_vec_pending_status,
            # cfg_interrupt_msix_sent=dut.cfg_interrupt_msix_sent,
            # cfg_interrupt_msix_fail=dut.cfg_interrupt_msix_fail,
            cfg_interrupt_msi_attr=dut.cfg_interrupt_msi_attr,
            cfg_interrupt_msi_tph_present=dut.cfg_interrupt_msi_tph_present,
            cfg_interrupt_msi_tph_type=dut.cfg_interrupt_msi_tph_type,
            cfg_interrupt_msi_tph_st_tag=dut.cfg_interrupt_msi_tph_st_tag,
            cfg_interrupt_msi_function_number=dut.cfg_interrupt_msi_function_number,

            # Configuration Extend Interface
            # cfg_ext_read_received
            # cfg_ext_write_received
            # cfg_ext_register_number
            # cfg_ext_function_number
            # cfg_ext_write_data
            # cfg_ext_write_byte_enable
            # cfg_ext_read_data
            # cfg_ext_read_data_valid
        )

        # self.dev.log.setLevel(logging.DEBUG)

        self.rc.make_port().connect(self.dev)

        self.dev.functions[0].configure_bar(0, 2**int(dut.uut.cndm_inst.axil_ctrl_bar.ADDR_W))

        # Ethernet
        cocotb.start_soon(Clock(dut.sfp_mgt_refclk_p, 6.4, units="ns").start())

        self.sfp_sources = []
        self.sfp_sinks = []

        for ch in dut.uut.sfp_mac.sfp_mac_inst.ch:
            gt_inst = ch.ch_inst.gt.gt_inst

            if dut.MAC_DATA_W.value == 16:
                if ch.ch_inst.CFG_LOW_LATENCY.value:
                    clk = 16
                    gbx_cfg = None
                else:
                    clk = 16
                    gbx_cfg = None

                cocotb.start_soon(Clock(gt_inst.tx_clk, clk, units="ns").start())
                cocotb.start_soon(Clock(gt_inst.rx_clk, clk, units="ns").start())

                self.sfp_sources.append(BaseXSerdesSource(
                    data=gt_inst.serdes_rx_data,
                    data_k=gt_inst.serdes_rx_data_k,
                    data_valid=gt_inst.serdes_rx_data_valid,
                    clock=gt_inst.rx_clk,
                    enc_8b10b=False,
                    gbx_cfg=gbx_cfg
                ))
                self.sfp_sinks.append(BaseXSerdesSink(
                    data=gt_inst.serdes_tx_data,
                    data_k=gt_inst.serdes_tx_data_k,
                    data_valid=gt_inst.serdes_tx_data_valid,
                    gbx_sync=gt_inst.serdes_tx_gbx_sync,
                    clock=gt_inst.tx_clk,
                    dec_8b10b=False,
                    gbx_cfg=gbx_cfg
                ))

            else:
                if ch.ch_inst.DATA_W.value == 64:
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

                self.sfp_sources.append(BaseRSerdesSource(
                    data=gt_inst.serdes_rx_data,
                    data_valid=gt_inst.serdes_rx_data_valid,
                    hdr=gt_inst.serdes_rx_hdr,
                    hdr_valid=gt_inst.serdes_rx_hdr_valid,
                    clock=gt_inst.rx_clk,
                    slip=gt_inst.serdes_rx_bitslip,
                    reverse=True,
                    gbx_cfg=gbx_cfg
                ))
                self.sfp_sinks.append(BaseRSerdesSink(
                    data=gt_inst.serdes_tx_data,
                    data_valid=gt_inst.serdes_tx_data_valid,
                    hdr=gt_inst.serdes_tx_hdr,
                    hdr_valid=gt_inst.serdes_tx_hdr_valid,
                    gbx_sync=gt_inst.serdes_tx_gbx_sync,
                    clock=gt_inst.tx_clk,
                    reverse=True,
                    gbx_cfg=gbx_cfg
                ))

        dut.sfp_npres.setimmediatevalue(0)
        dut.sfp_tx_fault.setimmediatevalue(0)
        dut.sfp_los.setimmediatevalue(0)

        # I2C
        self.sfp0_i2c = I2cMemory(sda=dut.sfp_i2c_sda_o[0], sda_o=dut.sfp_i2c_sda_i[0],
            scl=dut.sfp_i2c_scl_o[0], scl_o=dut.sfp_i2c_scl_i[0], addr=0x50, size=256)

        self.sfp0_i2c.write_mem(0, bytes.fromhex("""
            03 04 21 00 00 00 00 00 04 00 00 00 67 00 00 00
            00 00 03 00 41 6d 70 68 65 6e 6f 6c 20 20 20 20
            20 20 20 20 00 41 50 48 35 37 31 35 34 30 30 30
            32 20 20 20 20 20 20 20 4b 20 20 20 01 00 00 f7
            00 00 00 00 41 50 46 30 39 34 38 30 30 32 30 32
            37 39 20 20 30 39 31 31 32 34 20 20 00 00 00 c1
            ff ff ff ff ff ff ff ff ff ff ff ff ff ff ff ff
            ff ff ff ff ff ff ff ff ff ff ff ff ff ff ff 00
        """ + " ff"*128))

        self.sfp1_i2c = I2cMemory(sda=dut.sfp_i2c_sda_o[1], sda_o=dut.sfp_i2c_sda_i[1],
            scl=dut.sfp_i2c_scl_o[1], scl_o=dut.sfp_i2c_scl_i[1], addr=0x50, size=256)

        self.sfp1_i2c.write_mem(0, bytes.fromhex("""
            03 04 21 00 00 00 00 00 04 00 00 00 67 00 00 00
            00 00 03 00 41 6d 70 68 65 6e 6f 6c 20 20 20 20
            20 20 20 20 00 41 50 48 35 37 31 35 34 30 30 30
            32 20 20 20 20 20 20 20 4b 20 20 20 01 00 00 f7
            00 00 00 00 41 50 46 30 39 34 38 30 30 32 30 32
            37 39 20 20 30 39 31 31 32 34 20 20 00 00 00 c1
            ff ff ff ff ff ff ff ff ff ff ff ff ff ff ff ff
            ff ff ff ff ff ff ff ff ff ff ff ff ff ff ff 00
        """ + " ff"*128))

        self.eeprom_i2c = I2cMemory(sda=dut.i2c_sda_o, sda_o=dut.i2c_sda_i,
            scl=dut.i2c_scl_o, scl_o=dut.i2c_scl_i, addr=0x51, size=2**13)

        self.eeprom_smb = I2cMemory(sda=dut.smbdat_o, sda_o=dut.smbdat_i,
            scl=dut.smbclk_o, scl_o=dut.smbclk_i, addr=0x50, size=2**13)

        self.loopback_enable = False
        cocotb.start_soon(self._run_loopback())

    async def init(self):

        self.dut.rst_125mhz.setimmediatevalue(0)

        await FallingEdge(self.dut.pcie_rst)
        await Timer(100, 'ns')

        for k in range(10):
            await RisingEdge(self.dut.clk_125mhz)

        self.dut.rst_125mhz.value = 1

        for k in range(10):
            await RisingEdge(self.dut.clk_125mhz)

        self.dut.rst_125mhz.value = 0

        for k in range(10):
            await RisingEdge(self.dut.clk_125mhz)

        await self.rc.enumerate()

    async def _run_loopback(self):
        while True:
            await RisingEdge(self.dut.pcie_clk)

            if self.loopback_enable:
                for src, snk in zip(self.sfp_sources, self.sfp_sinks):
                    while not snk.empty():
                        await src.send(await snk.recv())

@cocotb.test()
async def run_test(dut):

    tb = TB(dut)

    await tb.init()

    tb.log.info("Init driver model")
    driver = cndm.Driver()
    await driver.init_pcie_dev(tb.rc.find_device(tb.dev.functions[0].pcie_id))

    tb.log.info("Init complete")

    tb.log.info("Read SFP0")

    rsp = await driver.exec_cmd(struct.pack("<HHLHHLbbbbLLL",
        0, # rsvd
        cndm.CNDM_CMD_OP_HWMON, # opcode
        0x00000000, # flags
        0, # index
        cndm.CNDM_CMD_BRD_OP_OPTIC_RD, # board op
        0, # flags
        0, # rsvd
        0, # dev addr offset
        0, # bank
        0, # page
        0x00, # addr
        32, # len
        0, # rsvd
    ))

    print(rsp)

    tb.log.info("Data: %s", rsp[32:32+32].hex())

    tb.log.info("Wait for block lock")
    for k in range(1200):
        await RisingEdge(tb.dut.clk_125mhz)

    for snk in tb.sfp_sinks:
        snk.clear()

    tb.log.info("Send and receive single packet on each port")

    for k in range(len(driver.ports)):
        data = f"Corundum rocks on port {k}!".encode('ascii')

        await driver.ports[k].start_xmit(data)

        pkt = await tb.sfp_sinks[k].recv()
        tb.log.info("Got TX packet: %s", pkt)

        assert pkt.get_payload() == data.ljust(60, b'\x00')
        assert pkt.check_fcs()

        await tb.sfp_sources[k].send(pkt)

        pkt = await driver.ports[k].recv()
        tb.log.info("Got RX packet: %s", pkt)

        assert bytes(pkt) == data.ljust(60, b'\x00')

    tb.log.info("Multiple small packets")

    count = 64
    pkts = [bytearray([(x+k) % 256 for x in range(60)]) for k in range(count)]

    tb.loopback_enable = True

    for p in pkts:
        await driver.ports[0].start_xmit(p)

    for k in range(count):
        pkt = await driver.ports[0].recv()

        tb.log.info("Got RX packet: %s", pkt)

        assert bytes(pkt) == pkts[k].ljust(60, b'\x00')

    tb.loopback_enable = False

    tb.log.info("Multiple large packets")

    count = 64
    pkts = [bytearray([(x+k) % 256 for x in range(1514)]) for k in range(count)]

    tb.loopback_enable = True

    for p in pkts:
        await driver.ports[0].start_xmit(p)

    for k in range(count):
        pkt = await driver.ports[0].recv()

        tb.log.info("Got RX packet: %s", pkt)

        assert bytes(pkt) == pkts[k].ljust(60, b'\x00')

    tb.loopback_enable = False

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


@pytest.mark.parametrize("mac_data_w", [16, 32, 64])
def test_fpga_core(request, mac_data_w):
    dut = "fpga_core"
    module = os.path.splitext(os.path.basename(__file__))[0]
    toplevel = module

    sources = [
        os.path.join(tests_dir, f"{toplevel}.sv"),
        os.path.join(rtl_dir, f"{dut}.sv"),
        os.path.join(taxi_src_dir, "cndm", "rtl", "cndm_micro_pcie_us.f"),
        os.path.join(taxi_src_dir, "cndm", "rtl", "cndm_brd_ctrl_i2c.f"),
        os.path.join(taxi_src_dir, "eth", "rtl", "us", "taxi_eth_mac_25g_us.f"),
        os.path.join(taxi_src_dir, "eth", "rtl", "us", "taxi_eth_mac_1g_basex_us.f"),
        os.path.join(taxi_src_dir, "axis", "rtl", "taxi_axis_async_fifo.f"),
        os.path.join(taxi_src_dir, "sync", "rtl", "taxi_sync_reset.sv"),
        os.path.join(taxi_src_dir, "sync", "rtl", "taxi_sync_signal.sv"),
        os.path.join(taxi_src_dir, "pyrite", "rtl", "pyrite_pcie_us_vpd_qspi.f"),
    ]

    sources = process_f_files(sources)

    parameters = {}

    parameters['SIM'] = "1'b1"
    parameters['VENDOR'] = "\"XILINX\""
    parameters['FAMILY'] = "\"kintexuplus\""

    # PTP configuration
    parameters['PTP_TS_EN'] = 1

    # AXI lite interface configuration (control)
    parameters['AXIL_CTRL_DATA_W'] = 32
    parameters['AXIL_CTRL_ADDR_W'] = 24

    # MAC configuration
    parameters['CFG_LOW_LATENCY'] = 1
    parameters['COMBINED_MAC_PCS'] = 1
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
