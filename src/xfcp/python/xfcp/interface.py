# SPDX-License-Identifier: CERN-OHL-S-2.0
"""

Copyright (c) 2017-2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import serial
import socket

from . import packet
from . import node


def cobs_encode(block):
    block = bytearray(block)
    enc = bytearray()

    seg = bytearray()
    code = 1

    new_data = True

    for b in block:
        if b == 0:
            enc.append(code)
            enc.extend(seg)
            code = 1
            seg = bytearray()
            new_data = True
        else:
            code += 1
            seg.append(b)
            new_data = True
            if code == 255:
                enc.append(code)
                enc.extend(seg)
                code = 1
                seg = bytearray()
                new_data = False

    if new_data:
        enc.append(code)
        enc.extend(seg)

    return bytes(enc)


def cobs_decode(block):
    block = bytearray(block)
    dec = bytearray()

    code = 0

    i = 0

    if 0 in block:
        return None

    while i < len(block):
        code = block[i]
        i += 1
        if i+code-1 > len(block):
            return None
        dec.extend(block[i:i+code-1])
        i += code-1
        if code < 255 and i < len(block):
            dec.append(0)

    return bytes(dec)


class Interface(object):
    def __init__(self):
        self._root = None
        # Maximum single-request read size supported by the design, in bytes.
        # Measured at runtime by node.MemoryNode.probe_max_read(); while None,
        # reads are chunked at node.DEFAULT_MAX_READ.
        self.max_read_size = None

    def send(self, packet):
        raise NotImplementedError()

    def receive(self):
        raise NotImplementedError()

    def enumerate(self):
        self._root = node.enumerate_interface(self)
        return self._root

    def get_root(self):
        if self._root is None:
            self.enumerate()
        return self._root


class SerialInterface(Interface):
    def __init__(self, port='/dev/ttyUSB0', baud=115200, timeout=10):
        super().__init__()

        self.port = port
        self.baud = baud
        self.serial_port = serial.Serial(port, baud, timeout=timeout)

    @property
    def timeout(self):
        return self.serial_port.timeout

    @timeout.setter
    def timeout(self, value):
        self.serial_port.timeout = value

    def send(self, pkt):
        self.serial_port.write(cobs_encode(pkt.build())+b'\x00')

    def receive(self):
        return packet.parse(cobs_decode(self.serial_port.read_until(b'\x00')[:-1]))


class UDPInterface(Interface):
    def __init__(self, host, port=14000, timeout=10):
        super().__init__()

        if ':' in host:
            host, port = host.rsplit(':', 2)
            port = int(port)

        self.host = host
        self.port = port
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.settimeout(timeout)

    @property
    def timeout(self):
        return self.socket.gettimeout()

    @timeout.setter
    def timeout(self, value):
        self.socket.settimeout(value)

    def send(self, pkt):
        self.socket.sendto(pkt.build(), (self.host, self.port))

    def receive(self):
        return packet.parse(self.socket.recvfrom(1500)[0])
