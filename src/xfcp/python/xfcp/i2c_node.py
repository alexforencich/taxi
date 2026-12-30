# SPDX-License-Identifier: CERN-OHL-S-2.0
"""

Copyright (c) 2017-2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import struct

from . import packet
from . import node


I2C_NODE_TYPE = 0x2C00


class I2CPacket(packet.Packet):
    def __init__(self, payload=b'', path=(), rpath=(), ptype=0x2C):
        super().__init__(payload, path, rpath, ptype)

    def pack_status_query_req(self):
        self.payload += struct.pack("B", 0x40)

    def unpack_status_query_req(self):
        if len(self.payload) < 1:
            return None
        if self.payload[0] == 0x40:
            self.payload = self.payload[1:]
            return True
        else:
            return None

    def pack_status_query_resp(self, status):
        self.payload += struct.pack("BB", 0x40, status)

    def unpack_status_query_resp(self):
        if len(self.payload) < 2:
            return None
        if self.payload[0] == 0x40:
            status = self.payload[1]
            self.payload = self.payload[2:]
            return status
        else:
            return None

    def pack_set_prescale(self, prescale):
        self.payload += struct.pack("<BH", 0x60, prescale)

    def unpack_set_prescale(self):
        if len(self.payload) < 3:
            return None
        if self.payload[0] == 0x60:
            prescale = struct.unpack_from("<BH", self.payload)[1]
            self.payload = self.payload[3:]
            return prescale
        else:
            return None

    def pack_set_addr(self, addr):
        self.payload += struct.pack('B', 0x80 | addr)

    def unpack_set_addr(self):
        if len(self.payload) < 1:
            return None
        if self.payload[0] & 0x80 == 0x80:
            addr = self.payload[0] & 0x7F
            self.payload = self.payload[1:]
            return addr
        else:
            return None

    def pack_read_req(self, count=1, start=False, stop=False):
        cmd = 0x02
        if start:
            cmd |= 0x01
        if stop:
            cmd |= 0x08
        if count == 1:
            self.payload += struct.pack('B', cmd)
        else:
            self.payload += struct.pack('BB', cmd | 0x10, count)

    def unpack_read_req(self):
        if len(self.payload) < 1:
            return None
        if self.payload[0] & 0x02 == 0x02:
            start = self.payload[0] & 0x01 != 0
            stop = self.payload[0] & 0x08 != 0
            count = 1
            if self.payload[0] & 0x10 == 0x10:
                count = self.payload[1]
                self.payload = self.payload[2:]
            else:
                self.payload = self.payload[1:]
            return (count, start, stop)
        else:
            return None

    def pack_read_resp(self, data, start=False, stop=False):
        cmd = 0x02
        if start:
            cmd |= 0x01
        if stop:
            cmd |= 0x08
        if len(data) == 1:
            self.payload += struct.pack('B', cmd) + data
        else:
            self.payload += struct.pack('BB', cmd | 0x10, len(data)) + data

    def unpack_read_resp(self):
        if len(self.payload) < 2:
            return None
        if self.payload[0] & 0x02 == 0x02:
            start = self.payload[0] & 0x01 != 0
            stop = self.payload[0] & 0x08 != 0
            data = bytearray([self.payload[1]])
            if self.payload[0] & 0x10 == 0x10:
                count = self.payload[1]
                data = self.payload[2:count+2]
                self.payload = self.payload[2+count:]
            else:
                self.payload = self.payload[2:]
            return (data, start, stop)
        else:
            return None

    def pack_write_req(self, data, start=False, stop=False):
        cmd = 0x04
        if start:
            cmd |= 0x01
        if stop:
            cmd |= 0x08
        if len(data) == 1:
            self.payload += struct.pack('B', cmd) + data
        else:
            self.payload += struct.pack('BB', cmd | 0x10, len(data)) + data

    def unpack_write_req(self):
        if len(self.payload) < 2:
            return None
        if self.payload[0] & 0x04 == 0x04:
            start = self.payload[0] & 0x01 != 0
            stop = self.payload[0] & 0x08 != 0
            data = bytearray([self.payload[1]])
            if self.payload[0] & 0x10 == 0x10:
                count = self.payload[1]
                data = self.payload[2:count+2]
                self.payload = self.payload[2+count:]
            else:
                self.payload = self.payload[2:]
            return (data, start, stop)
        else:
            return None

    def pack_write_resp(self, data, start=False, stop=False):
        self.pack_write_req(data, start, stop)

    def unpack_write_resp(self):
        return self.unpack_write_req()


class I2CRequestPacket(I2CPacket):
    def __init__(self, payload=b'', path=(), rpath=(), ptype=0x2C):
        super().__init__(payload, path, rpath, ptype)

    def pack_status_query(self):
        self.pack_status_query_req()

    def unpack_status_query(self):
        return self.unpack_status_query_req()

    def pack_read(self, count=1, start=False, stop=False):
        self.pack_read_req(count, start, stop)

    def unpack_read(self):
        return self.unpack_read_req()

    def pack_write(self, data, start=False, stop=False):
        self.pack_write_req(data, start, stop)

    def unpack_write(self):
        return self.unpack_write_req()

packet.register(I2CRequestPacket, 0x2C)


class I2CResponsePacket(I2CPacket):
    def __init__(self, payload=b'', path=(), rpath=(), ptype=0x2D):
        super().__init__(payload, path, rpath, ptype)

    def pack_status_query(self, status):
        self.pack_status_query_resp(status)

    def unpack_status_query(self):
        return self.unpack_status_query_resp()

    def pack_read(self, data, start=False, stop=False):
        self.pack_read_resp(data, start, stop)

    def unpack_read(self):
        return self.unpack_read_resp()

    def pack_write(self, data, start=False, stop=False):
        self.pack_write_resp(data, start, stop)

    def unpack_write(self):
        return self.unpack_write_resp()

packet.register(I2CResponsePacket, 0x2D)


class I2CNode(node.Node):
    def __init__(self, obj=None):
        super(I2CNode, self).__init__(obj)

    def read_i2c(self, addr, count):
        pkt = I2CRequestPacket()
        pkt.path = self.path
        pkt.pack_set_addr(addr)
        pkt.pack_read(count, stop=True)
        pkt = self.interface.query(pkt)
        pkt.unpack_set_addr()
        read = pkt.unpack_read()
        return read[0]

    def write_i2c(self, addr, data):
        pkt = I2CRequestPacket()
        pkt.path = self.path
        pkt.pack_set_addr(addr)
        pkt.pack_write(data, stop=True)
        pkt = self.interface.query(pkt)
        pkt.unpack_set_addr()
        write = pkt.unpack_write()
        return len(write[0])

    def write_read_i2c(self, addr, data, count):
        pkt = I2CRequestPacket()
        pkt.path = self.path
        pkt.pack_set_addr(addr)
        pkt.pack_write(data)
        pkt.pack_read(count, stop=True)
        pkt = self.interface.query(pkt)
        pkt.unpack_set_addr()
        write = pkt.unpack_write()
        read = pkt.unpack_read()
        return read[0]

    def get_i2c_status(self):
        pkt = I2CRequestPacket()
        pkt.path = self.path
        pkt.pack_status_query()
        pkt = self.interface.query(pkt)
        return pkt.unpack_status_query()

    def set_i2c_prescale(self, prescale):
        pkt = I2CRequestPacket()
        pkt.path = self.path
        pkt.pack_set_prescale(prescale)
        pkt = self.interface.query(pkt)
        return pkt.unpack_set_prescale()

    def enum_devices(self, max_pending=32):
        """Scan 7-bit addresses 0-127 for devices that acknowledge.

        Each address costs ONE combined request: set-address + single-byte
        read + status query as back-to-back command bytes in a single packet.
        The module processes the commands in order and returns one response
        frame containing the read response followed by the status response, so
        the two round trips of separate read_i2c()/get_i2c_status() calls
        collapse into one. Up to max_pending requests are kept in flight so
        bridge latency is amortized across the window instead of paid per
        transaction (max_pending=1 reproduces strict sequential behavior).

        Correctness of the windowed approach relies on the module processing
        requests strictly in order, and on each status query reporting (and
        clearing) the missed-ack caused by its own preceding read only.

        Keep max_pending modest: ~128 outstanding combined requests overflowed
        the design-side request buffering on the RK example (receive timeout /
        desync); 32-64 was stable there.
        """
        reqs = []

        for k in range(128):
            pkt = I2CRequestPacket()
            pkt.path = self.path
            pkt.pack_set_addr(k)
            pkt.pack_read(1, stop=True)
            pkt.pack_status_query()
            reqs.append(pkt)

        devs = []

        for k, resp in zip(range(128), self.interface.query_many(reqs, max_pending)):
            # response layout: echoed set-address byte, read response
            # ([cmd][data]), then the status response ([0x40][status])
            resp.unpack_set_addr()
            resp.unpack_read()
            status = resp.unpack_status_query()

            # test only the missed-ack bit: because the status query executes
            # immediately after the read in the same packet, busy/bus_control/
            # bus_active may still be set (they read 0 in the settled-bus case
            # that a separate sequential status query would observe)
            if (status & 8) == 0:
                devs.append(k)

        return devs

node.register(I2CNode, I2C_NODE_TYPE, 8)
