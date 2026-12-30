# SPDX-License-Identifier: CERN-OHL-S-2.0
"""

Copyright (c) 2017-2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import os
import time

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

    def query(self, packet):
        """Send a request packet and return its response.

        Convenience wrapper for the common one-request-one-response pattern,
        so node classes do not repeat send()+receive() in every method.
        """
        self.send(packet)
        return self.receive()

    def query_many(self, packets, max_pending=32):
        """Pipeline request packets and return responses in issue order.

        Credit-based in-flight window: requests are issued continuously until
        max_pending are outstanding, then each collected response frees a
        credit and the next request is issued immediately - keeping the window
        full instead of draining groups. Responses for requests to a single
        destination arrive in issue order.

        max_pending bounds in-flight data as well - lower it for transports
        without flow control (e.g. UDP), where a burst of requests could
        overflow the design's receive path, and keep it modest for designs
        with shallow request buffering (~128 outstanding small requests
        overflowed the RK example's I2C module path; 32-64 was stable).

        If a response fails to arrive (timeout or malformed frame), the
        exception propagates and the link state is then undefined: remaining
        responses may still be buffered, so callers should reset the interface
        (e.g. flush plus an idle-delimiter nudge) before retrying.
        """
        packets = list(packets)
        responses = []

        next_send = 0
        next_recv = 0

        while next_recv < len(packets):
            # top up the in-flight budget before waiting for completions
            if next_send < len(packets) and next_send-next_recv < max_pending:
                self.send(packets[next_send])
                next_send += 1
                continue

            responses.append(self.receive())
            next_recv += 1

        return responses

    def enumerate(self):
        self._root = node.enumerate_interface(self)
        return self._root

    def get_root(self):
        if self._root is None:
            self.enumerate()
        return self._root


# Candidate baud rates for auto-detection (baud=0), fastest first so boards
# running at high rates lock in immediately. Caveat: on CP210x bridges a 3M
# request can link marginally at a lower realized rate; if a marginal lock is
# suspected, retry with an explicit baud.
#   3000000 - ZCU111, NetFPGA_SUME, Arty, XUPP3R, Alveo, RK_XCKU5P_F
#   2000000 - ZCU102, ZCU106
#   921600  - KC705, AC701, KCU105, VCU118, VCU108, VC709,
#             HTG_ZRF8, HTG940, HTG9200
#   115200  - legacy default
DEFAULT_BAUD_CANDIDATES = (3000000, 2000000, 921600, 115200)

# Per-candidate timeout for baud auto-detection, in seconds. A valid ID
# response is small (tens of bytes): even at the slowest candidate (115200)
# it arrives in ~3 ms plus USB bridge latency (~16 ms worst case), so 200 ms
# leaves an order of magnitude of margin while bounding a full silent scan
# to len(DEFAULT_BAUD_CANDIDATES) x this value. Garbage responses return
# early and don't wait out the timeout.
DEFAULT_BAUD_PROBE_TIMEOUT = 0.2

# Maximum UART baud rates typically supported by USB-UART bridge chips, keyed
# by (USB vendor ID, product ID). Used to skip candidates the bridge cannot
# generate: an unsupported rate request on CP210x SCI parts is ignored entirely
# (the port keeps its previous config). Unlisted (vid, pid): no filtering.
#   Silicon Labs CP2102/3/4/5: the SCI/VCP interface supports a fixed rate
#       list up to 921600 (CP2105 datasheet Table 10, Rev 1.2 and Table 13;
#       ~/Datasheets/Silicon Labs; the "300 bps to 2.0 Mbps" Enhanced
#       Communication Interface is USBXpress-API only, not available through
#       the VCP).
#   Silicon Labs CP2108: unlike the SCI parts, its VCP has a flexible baud
#       rate generator supporting 300 bps to 2.0 Mbps on all four UARTs
#       (CP2108 datasheet Table 8.1 / §8.1)
#   FTDI parts sustain ~3M; Digilent Adept and Xilinx cables are FT2232-based.
BRIDGE_MAX_BAUD = {
    (0x10c4, 0xea60): 921600,    # Silicon Labs CP2102/3/4 (SCI fixed list)
    (0x10c4, 0xea70): 921600,    # Silicon Labs CP2105 (SCI fixed list)
    (0x10c4, 0xea71): 2000000,   # Silicon Labs CP2108 (flexible BRG, VCP max)
    (0x0403, 0x6001): 3000000,   # FTDI FT232R
    (0x0403, 0x6010): 3000000,   # FTDI FT2232 (Digilent Adept, Xilinx cables)
    (0x0403, 0x6011): 3000000,   # FTDI FT4232
    (0x0403, 0x6014): 3000000,   # FTDI FT232H
}


def detect_bridge(port):
    """Identify the USB-UART bridge chip behind a serial port.

    Returns (vid, pid, description) from the USB descriptors, or None if the
    port is not a recognized USB serial device. Used to tailor baud candidates
    to what the bridge can actually generate.
    """
    from serial.tools import list_ports

    try:
        real = os.path.realpath(port)
    except OSError:
        return None

    for c in list_ports.comports():
        if c.vid is not None and os.path.realpath(c.device) == real:
            return (c.vid, c.pid, c.description)

    return None


class SerialInterface(Interface):
    def __init__(self, port='/dev/ttyUSB0', baud=115200, timeout=10):
        super().__init__()

        self.port = port
        self.bridge = None
        self.baud_candidates = ()

        # internal buffer for bulk-read frame collection (see receive())
        self._rx_buf = bytearray()

        if baud == 0:
            # auto-detect: probe candidate rates until an ID query gets a valid response
            probe_timeout = min(timeout, DEFAULT_BAUD_PROBE_TIMEOUT) if timeout > 0 else DEFAULT_BAUD_PROBE_TIMEOUT

            # identify the USB-UART bridge and skip rates it cannot generate
            try:
                self.bridge = detect_bridge(port)
            except Exception:
                pass

            candidates = DEFAULT_BAUD_CANDIDATES

            if self.bridge is not None:
                max_baud = BRIDGE_MAX_BAUD.get((self.bridge[0], self.bridge[1]))

                if max_baud is not None:
                    filtered = tuple(c for c in candidates if c <= max_baud)

                    if filtered:
                        candidates = filtered

            self.baud_candidates = candidates

            for cand in candidates:
                self.baud = cand
                self.serial_port = serial.Serial(port, cand, timeout=probe_timeout)
                ok = False
                try:
                    ok = self._probe_id()
                finally:
                    if not ok:
                        # close failed attempts so the next candidate reopens
                        # with flushed buffers; on success the port must stay
                        # open or later use raises PortNotOpenError
                        self.serial_port.close()
                if ok:
                    return

            raise Exception(f"No response to ID query at any candidate baud rate ({', '.join(str(c) for c in candidates)}) on {port} - the port may be holding an incompatible prior baud config (CP210x ignores unsupported rate requests); try forcing a known-good baud explicitly")

        self.baud = baud
        self.serial_port = serial.Serial(port, baud, timeout=timeout)

    def _probe_id(self):
        """Send a root ID request and check for a valid ID response.

        Used by baud auto-detection; returns False on timeout or garbage.
        """
        pkt = packet.IDRequestPacket()
        self.serial_port.write(cobs_encode(pkt.build())+b'\x00')

        data = self.serial_port.read_until(b'\x00')

        if len(data) == 0 or data[-1:] != b'\x00':
            return False

        try:
            decoded = cobs_decode(data[:-1])
            if decoded is None:
                return False
            resp = packet.parse(decoded)
        except Exception:
            return False

        return isinstance(resp, packet.IDResponsePacket) and len(resp.payload) >= 2

    @property
    def timeout(self):
        return self.serial_port.timeout

    @timeout.setter
    def timeout(self, value):
        self.serial_port.timeout = value

    def send(self, pkt):
        self.serial_port.write(cobs_encode(pkt.build())+b'\x00')

    # bulk read parameters for receive(): large non-blocking reads drain the
    # kernel buffer at line rate. pyserial's read(size) blocks until it has
    # collected size bytes or its timeout expires - it does NOT return early
    # when partial data arrives - so a long slice timeout would charge every
    # sequential round trip the full slice as latency (observed: a 50 ms slice
    # turned ~1 ms transactions into 50 ms each, making a 256-transaction I2C
    # bus scan take 13 s of silent output). Poll instead: non-blocking reads
    # return whatever is buffered immediately, and a short sleep paces the
    # empty-buffer case.
    _RX_READ_SIZE = 65536
    _RX_POLL_INTERVAL = 0.001

    def receive(self):
        """Collect one delimited frame using buffered bulk reads.

        pyserial's read_until() consumes the port one byte at a time (a
        select+read syscall pair per byte), which cannot keep up with
        sustained high-baud response streams - observed on FTDI at ~3 Mbaud,
        where the resulting kernel/driver backlog corrupted frames (clean but
        short packets, spurious delimiters). Bulk reading into an internal
        buffer and scanning for the delimiter keeps host-side consumption at
        line rate. Timeout semantics match the original: the port timeout
        bounds the wait for one complete frame; partial data is discarded on
        expiry so stale bytes cannot poison later reads.
        """
        buf = self._rx_buf

        total_timeout = self.serial_port.timeout
        start = time.monotonic()

        data = None
        old_timeout = self.serial_port.timeout
        try:
            # non-blocking: read() returns whatever is buffered, immediately
            self.serial_port.timeout = 0

            while True:
                i = buf.find(b'\x00')
                if i >= 0:
                    data = bytes(buf[:i+1])
                    del buf[:i+1]
                    break

                if total_timeout is not None and time.monotonic() - start >= total_timeout:
                    buf.clear()
                    raise Exception("XFCP receive timeout - no complete response (check baud rate / link)")

                chunk = self.serial_port.read(self._RX_READ_SIZE)
                if chunk:
                    buf.extend(chunk)
                else:
                    # nothing buffered yet; pace the poll and re-check deadline
                    time.sleep(self._RX_POLL_INTERVAL)
        finally:
            self.serial_port.timeout = old_timeout

        decoded = cobs_decode(data[:-1])

        if decoded is None:
            # terminated but structurally invalid - link desync or wrong baud garbage
            raise Exception("XFCP receive error - malformed response (link desync?)")

        return packet.parse(decoded)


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
