# SPDX-License-Identifier: CERN-OHL-S-2.0
"""

Copyright (c) 2017-2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import struct

from . import packet

node_types = []

# Conservative maximum single-request read size, used until the interface
# measures its actual limit via MemoryNode.probe_max_read(). Some designs
# silently drop reads whose response exceeds an internal FIFO; staying at or
# below this value is safe across known designs.
DEFAULT_MAX_READ = 128


def register(cls, ntype, prefix=16):
    prefix = min(max(int(prefix), 1), 16)
    ntype = ntype & (0xffff0000 >> prefix)
    if any(ntype == nt[1] and prefix == nt[2] for nt in node_types):
        raise Exception("ntype with same prefix already registered")
    assert issubclass(cls, Node)
    node_types.append((cls, ntype, prefix))


def enumerate_interface(interface, path=(), parent=None):
    node = Node()
    node.interface = interface
    node.path = path
    node.parent = parent
    node.init()

    match_cls = None
    match_prefix = 0

    for nt in node_types:
        if node.ntype & (0xffff0000 >> nt[2]) == nt[1] and nt[2] > match_prefix:
            match_cls = nt[0]
            match_prefix = nt[2]

    if match_cls is not None:
        return match_cls(node).init()

    return node


class Node(object):
    def __init__(self, obj=None):
        self.interface = None
        self.path = ()
        self.ntype = 0
        self.name = ''
        self.ext_str = ''
        self.parent = None
        self.children = []
        self.id_pkt = None

        if isinstance(obj, Node):
            self.interface = obj.interface
            self.path = obj.path
            self.ntype = obj.ntype
            self.name = obj.name
            self.ext_str = obj.ext_str
            self.parent = obj.parent
            self.children = obj.children
            self.id_pkt = obj.id_pkt

    def init(self, id_pkt=None):
        if id_pkt is not None:
            self.id_pkt = id_pkt

        if self.id_pkt is None:
            self.interface.send(packet.IDRequestPacket(path=self.path))
            self.id_pkt = self.interface.receive()

        self.ntype = struct.unpack_from('<H', self.id_pkt.payload, 0)[0]
        self.name = struct.unpack_from('16s', self.id_pkt.payload, 16)[0].rstrip(b'\x00').decode('utf-8')

        if len(self.id_pkt.payload) > 32:
            self.ext_str = struct.unpack_from('16s', self.id_pkt.payload, 48)[0].rstrip(b'\x00').decode('utf-8')

        return self

    def get_by_path(self, path):
        if type(path) is str:
            if len(path.strip()) == 0:
                path = []
            else:
                path = [int(x) for x in path.split('.')]

        n = self

        for part in path:
            if part < len(n):
                n = n[part]
            else:
                return None

        return n

    def find_by_type(self, t, prefix=16):
        l = []

        for n in self.children:
            if type(t) is int:
                if t & (0xffff0000 >> prefix) == n.ntype & (0xffff0000 >> prefix):
                    l.append(n)
            else:
                if isinstance(n, t):
                    l.append(n)

            l.extend(n.find_by_type(t, prefix))

        return l

    def path_string(self):
        return '.'.join(str(x) for x in self.path)

    def format_tree(self):
        s = ''
        if len(self.path) > 0:
            s += '[{}] '.format(self.path_string())
        s += type(self).__name__ + ' [{}]'.format(self.name)
        if len(self.ext_str) > 0:
            s += ' [{}]'.format(self.ext_str)

        lst = [s]

        for i in range(len(self.children)):
            lst2 = self[i].format_tree()
            lst.append(' |__'+lst2[0])
            for s in lst2[1:]:
                if i == len(self.children)-1:
                    lst.append('    '+s)
                else:
                    lst.append(' |  '+s)

        return lst

    def print_tree(self):
        print('\n'.join(self.format_tree()))

    def __repr__(self):
        return (
            f"{type(self).__name__}(interface={self.interface}, "
            f"path={self.path}, "
            f"ntype={self.ntype:#x}, "
            f"name={self.name!r}, "
            f"ext_str={self.ext_str!r}, "
            f"children={self.children})"
        )

    def __getitem__(self, key):
        if type(key) is slice:
            return self.children[key]
        return self.children[key]

    def __iter__(self):
        return self.children.__iter__()

    def __len__(self):
        return len(self.children)

    def count(self):
        return len(self.children)

    def get_max_read_size(self):
        """Effective maximum single-request transfer size, in bytes.

        Returns the limit measured by MemoryNode.probe_max_read() on the
        interface, or DEFAULT_MAX_READ if not yet measured. Applies to both
        read and write requests, which are subject to the same drop behavior.
        """
        return getattr(self.interface, 'max_read_size', None) or DEFAULT_MAX_READ


class SwitchNode(Node):
    def __init__(self, obj=None):
        super().__init__(obj)

        self.up_ports = 0
        self.down_ports = 0

        if isinstance(obj, SwitchNode):
            self.up_ports = obj.up_ports
            self.down_ports = obj.down_ports

    def init(self, id_pkt=None):
        super().init(id_pkt)

        self.up_ports, self.down_ports = struct.unpack_from('BB', self.id_pkt.payload, 2)

        for p in range(self.down_ports):
            self.children.append(enumerate_interface(self.interface, self.path+(p,), self))

        return self

register(SwitchNode, 0x0100, 8)


class MemoryNode(Node):
    def __init__(self, obj=None):
        super().__init__(obj)

        self.addr_width = 32
        self.data_width = 32
        self.word_size = 8
        self.count_width = 16

        if isinstance(obj, MemoryNode):
            self.addr_width = obj.addr_width
            self.data_width = obj.data_width
            self.word_size = obj.word_size
            self.count_width = obj.count_width

        self.byte_addr_width = self.addr_width+((self.word_size-1)//8).bit_length()

    def init(self, id_pkt=None):
        super().init(id_pkt)

        self.addr_width, self.data_width, self.word_size, self.count_width = struct.unpack_from('<HHHH', self.id_pkt.payload, 2)
        self.byte_addr_width = self.addr_width+((self.word_size-1)//8).bit_length()

        return self

    def _maybe_probe(self, size):
        """Lazily measure the interface transfer limit on the first oversized request.

        Requests at or below DEFAULT_MAX_READ never trigger a probe; once the
        interface has been measured, later requests reuse the result. Best
        effort only - probe failures leave the default limit in place.
        """
        if size > DEFAULT_MAX_READ and getattr(self.interface, 'max_read_size', None) is None:
            try:
                self.probe_max_read()
            except Exception:
                pass

    def _read_chunks(self, chunks, max_pending=64):
        """Issue pipelined reads for (addr, size) chunks and return the data.

        max_pending acts as an in-flight budget: requests are issued
        continuously until the budget is full, then each collected response
        frees one credit and the next chunk is issued immediately, keeping
        the window full instead of draining a whole group before refilling.
        Responses for a single node arrive in issue order; each response's
        echoed type, address and length are verified, and any mismatch
        raises. Chunks are used exactly as given - no probing or chunk-size
        limiting here.
        """
        datas = []

        next_send = 0
        next_recv = 0

        while next_recv < len(chunks):
            # top up the in-flight budget before waiting for completions
            if next_send < len(chunks) and next_send-next_recv < max_pending:
                (addr, size) = chunks[next_send]

                pkt = packet.ReadRequestPacket()
                pkt.path = self.path
                pkt.addr = addr
                pkt.data = b''
                pkt.count = size
                pkt.addr_width = self.byte_addr_width
                pkt.count_width = self.count_width
                self.interface.send(pkt)

                next_send += 1
                continue

            (addr, size) = chunks[next_recv]

            pkt = self.interface.receive()
            pkt.addr_width = self.byte_addr_width
            pkt.count_width = self.count_width
            pkt.parse()

            if pkt.ptype != 0x11:
                raise Exception(f"Unexpected response type {pkt.ptype:#x} while reading [{self.path_string()}]")

            if pkt.addr != addr:
                raise Exception(f"Read response address mismatch at [{self.path_string()}]: expected {addr:#x}, got {pkt.addr:#x}")

            if len(pkt.data) != size:
                raise Exception(f"Short read at [{self.path_string()}] offset {addr:#x}: expected {size} bytes, got {len(pkt.data)}")

            datas.append(pkt.data)

            next_recv += 1

        return datas

    def read_many(self, ops, max_pending=64):
        """Read multiple (addr, count) regions as one pipelined transaction.

        All read requests are issued before their responses are collected, so
        the batch costs wire transfer time rather than one round trip per
        request. This is the fast path for workloads made of many small
        independent register reads, which would otherwise serialize at one
        request round trip each.

        Requests to a single node return in order; each response's echoed
        address and length are still verified to catch link desynchronization
        or misrouted traffic early.

        Args:
            ops: iterable of (addr, count) pairs.
            max_pending: in-flight budget - maximum number of wire requests
                kept outstanding at once. Requests are issued continuously
                until the budget is full, and each completed response frees
                a credit for the next request, keeping the window full. This
                bounds in-flight data as well - lower it for transports
                without flow control (e.g. UDP), where a burst of requests
                could overflow the design's receive path.

        Returns:
            List of bytes objects, one per op, in issue order. Empty ops
            (count == 0) yield empty bytes.
        """
        ops = [(int(addr), int(count)) for addr, count in ops]

        if len(ops) == 0:
            return []

        self._maybe_probe(max(count for _, count in ops))
        limit = min(self.get_max_read_size(), (1 << self.count_width)-1)

        # expand into wire-level chunks, tracking the owning op of each
        chunks = []
        owners = []
        for i, (addr, count) in enumerate(ops):
            offset = 0
            while offset < count:
                n = min(count - offset, limit)
                chunks.append((addr+offset, n))
                owners.append(i)
                offset += n

        datas = self._read_chunks(chunks, max_pending)

        results = [bytearray() for _ in ops]
        for i, data in zip(owners, datas):
            results[i].extend(data)

        return [bytes(r) for r in results]

    def read(self, addr, count):
        """Read count bytes.

        Thin wrapper around read_many() for a single region; the batch path
        handles probing, chunking to the interface transfer limit, and
        response verification.
        """
        return self.read_many([(addr, count)])[0]

    def probe_max_read(self, sizes=None, timeout=1.0):
        """Measure the largest single-request read this design supports.

        Sends escalating read requests from address 0 until one fails (some
        designs silently drop oversized responses) and records the result on
        the interface as max_read_size, which read() then uses for chunking.

        Called automatically (lazily, best effort) by read()/write() when a
        request exceeds DEFAULT_MAX_READ and the interface has not been
        measured yet; may also be called explicitly.

        Note: reads address 0 of this node, so avoid probing nodes where
        reads have side effects. Returns the measured size in bytes, or 0
        if even the smallest request failed (baud/link problem).
        """
        if sizes is None:
            sizes = [64, 128, 256, 384, 448, 512, 768, 1024, 2048, 4096]

        old_timeout = getattr(self.interface, 'timeout', None)
        best = 0

        try:
            if old_timeout is not None:
                self.interface.timeout = timeout

            for size in sizes:
                try:
                    # single chunk, sent as-is: no probing or chunk-size
                    # limiting applies inside _read_chunks()
                    self._read_chunks([(0, size)])
                except Exception:
                    break
                best = size
        finally:
            if old_timeout is not None:
                self.interface.timeout = old_timeout

        if best > 0:
            self.interface.max_read_size = best

        return best

    def read_words(self, addr, count, ws=2):
        data = self.read(addr, count*ws)
        words = []
        for k in range(count):
            words.append(int.from_bytes(data[ws*k:ws*(k+1)], 'little'))
        return words

    def read_dwords(self, addr, count):
        return self.read_words(addr, count, 4)

    def read_qwords(self, addr, count):
        return self.read_words(addr, count, 8)

    def read_byte(self, addr):
        return self.read(addr, 1)[0]

    def read_word(self, addr):
        return self.read_words(addr, 1)[0]

    def read_dword(self, addr):
        return self.read_dwords(addr, 1)[0]

    def read_qword(self, addr):
        return self.read_qwords(addr, 1)[0]

    def _write_chunks(self, chunks, max_pending=64):
        """Issue pipelined writes for (addr, data) chunks and return the
        acknowledged byte counts.

        Companion to _read_chunks(), with the same in-flight budget
        semantics; chunks are used exactly as given - no probing or
        chunk-size limiting here.
        """
        counts = []

        next_send = 0
        next_recv = 0

        while next_recv < len(chunks):
            # top up the in-flight budget before waiting for completions
            if next_send < len(chunks) and next_send-next_recv < max_pending:
                (addr, data) = chunks[next_send]

                pkt = packet.WriteRequestPacket()
                pkt.path = self.path
                pkt.addr = addr
                pkt.data = data
                pkt.count = len(data)
                pkt.addr_width = self.byte_addr_width
                pkt.count_width = self.count_width
                self.interface.send(pkt)

                next_send += 1
                continue

            (addr, data) = chunks[next_recv]

            pkt = self.interface.receive()
            pkt.addr_width = self.byte_addr_width
            pkt.count_width = self.count_width
            pkt.parse()

            if pkt.ptype != 0x13:
                raise Exception(f"Unexpected response type {pkt.ptype:#x} while writing [{self.path_string()}]")

            if pkt.addr != addr:
                raise Exception(f"Write response address mismatch at [{self.path_string()}]: expected {addr:#x}, got {pkt.addr:#x}")

            if pkt.count != len(data):
                raise Exception(f"Short write at [{self.path_string()}] offset {addr:#x}: sent {len(data)} bytes, design acknowledged {pkt.count}")

            counts.append(pkt.count)

            next_recv += 1

        return counts

    def write_many(self, ops, max_pending=64):
        """Write multiple (addr, data) regions as one pipelined transaction.

        Companion to read_many(): all write requests are issued before their
        responses are collected, for workloads of many small independent
        register writes. Each response's echoed address and byte count are
        verified. See read_many() for notes on max_pending and transports
        without flow control.

        Args:
            ops: iterable of (addr, data) pairs, data being bytes-like.
            max_pending: in-flight budget - maximum number of wire requests
                kept outstanding at once (see read_many()).

        Returns:
            List of ints, one per op: the number of bytes the design
            acknowledged for that region. Empty writes yield 0.
        """
        ops = [(int(addr), bytes(data)) for addr, data in ops]

        if len(ops) == 0:
            return []

        self._maybe_probe(max(len(data) for _, data in ops))
        limit = min(self.get_max_read_size(), (1 << self.count_width)-1)

        chunks = []
        owners = []
        for i, (addr, data) in enumerate(ops):
            offset = 0
            while offset < len(data):
                n = min(len(data) - offset, limit)
                chunks.append((addr+offset, data[offset:offset+n]))
                owners.append(i)
                offset += n

        counts = self._write_chunks(chunks, max_pending)

        results = [0]*len(ops)
        for i, count in zip(owners, counts):
            results[i] += count

        return results

    def write(self, addr, data):
        """Write data.

        Thin wrapper around write_many() for a single region; the batch path
        handles probing, chunking to the interface transfer limit (oversized
        writes are subject to the same drop behavior as oversized reads, so
        get_max_read_size() applies in both directions), and response
        verification. Returns the total number of bytes acknowledged.
        """
        return self.write_many([(addr, data)])[0]

    def write_words(self, addr, data, ws=2):
        words = data
        data = b''
        for w in words:
            data += w.to_bytes(ws, 'little')
        return int(self.write(addr, data)/ws)

    def write_dwords(self, addr, data):
        return self.write_words(addr, data, 4)

    def write_qwords(self, addr, data):
        return self.write_words(addr, data, 8)

    def write_byte(self, addr, data):
        return self.write(addr, [data])

    def write_word(self, addr, data):
        return self.write_words(addr, [data])

    def write_dword(self, addr, data):
        return self.write_dwords(addr, [data])

    def write_qword(self, addr, data):
        return self.write_qwords(addr, [data])

register(MemoryNode, 0x8000, 1)
