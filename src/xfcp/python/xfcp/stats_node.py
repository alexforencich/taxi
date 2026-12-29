# SPDX-License-Identifier: CERN-OHL-S-2.0
"""

Copyright (c) 2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

from . import node

STATS_NODE_TYPE = 0x8080
STATS_STRING_NODE_TYPE = 0x8081

NAME_STR_LEN = 16
COUNTER_LEN = 8


def parse_name_strings(data):
    """Parse a table of 16-byte name entries.

    Each entry holds two 8-byte ASCII fields joined as "field.counter".

    Returns a positional list of names, None for entries with either field
    empty (index = counter index).
    """
    names = []

    for k in range(0, len(data)//NAME_STR_LEN):
        chunk = data[k*NAME_STR_LEN:(k+1)*NAME_STR_LEN]
        # XFCP strings are stored in LUTRAM in DEC SIXBIT encoding and
        # converted back to ASCII at readout: names come back uppercased,
        # and control characters alias with the symbols row - in particular
        # NUL (0) padding reads back as spaces. Strip both.
        s1 = chunk[0:8].strip(b'\x00 ').decode('ascii', errors='replace')
        s2 = chunk[8:16].strip(b'\x00 ').decode('ascii', errors='replace')
        if not s1 or not s2:
            names.append(None)
        else:
            names.append(s1 + "." + s2)

    return names


def parse_counter_values(data):
    """Parse a table of 8-byte little-endian counter values."""
    return [int.from_bytes(data[k*COUNTER_LEN:(k+1)*COUNTER_LEN], 'little') for k in range(0, len(data)//COUNTER_LEN)]


class StatsStringNode(node.MemoryNode):
    pass

node.register(StatsStringNode, STATS_STRING_NODE_TYPE)


class StatsNode(node.MemoryNode):
    """Statistics counter node (taxi_xfcp_mod_stats, XFCP_ID_TYPE 0x8080).

    Counter values are 64-bit little-endian. Counter names, when available,
    are stored in a sibling StatsStringNode (XFCP_ID_TYPE 0x8081) exposed by
    the same taxi_xfcp_mod_stats instance.

    The name table is static for a given design, so fetched names are cached
    on the node in two tiers: a positional list holding the full table (set
    by get_names(), takes precedence) and a sparse dict of individually
    fetched entries (populated by get_name()). Counter values are never
    cached.
    """

    def __init__(self, obj=None):
        super().__init__(obj)

        # full name table cache (positional list, None until fetched)
        self._name_list = None
        # sparse single-entry name cache {index: name or None}
        self._name_dict = {}

    def get_string_node(self):
        # string node is a sibling under the internal switch of the stats module
        if self.parent is not None:
            for sib in self.parent.children:
                if isinstance(sib, StatsStringNode):
                    return sib
            # fallback: fixed port order in taxi_xfcp_mod_stats (0 = counters, 1 = strings)
            if len(self.parent.children) > 1 and self.parent.children[1] is not self:
                return self.parent.children[1]

        return None

    def get_count(self):
        """Number of counters, or None if it cannot be determined.

        Derived from this node's own address width. taxi_xfcp_mod_axil
        reports the counter AXI-Lite ADDR_W = ID_W + log2(entry_bytes),
        so with 8-byte counters (STAT_COUNT_W > 32):

            count = 2**(addr_width - 3)
        """
        if self.addr_width <= 3:
            return None

        return 2**(self.addr_width-3)

    def has_names(self):
        """Whether counter names are available for this node.

        True if a Stats Strings node is present and the name table can be
        fetched (e.g. STAT_STR_EN enabled in the design). Individual entries
        within the table may still be empty.
        """
        return self.get_string_node() is not None

    def get_names(self, refresh=False):
        """Counter names as a positional list (None entries where empty),
        or None if no string node is available.

        Fetches the full name table once and caches it (the table is static);
        pass refresh=True to force a re-read. The cached list takes
        precedence over entries fetched individually by get_name().
        """
        if self._name_list is not None and not refresh:
            return self._name_list

        s = self.get_string_node()

        if s is None:
            return None

        count = self.get_count()

        # MemoryNode.read chunks to the interface transfer limit automatically
        data = s.read(0, count*NAME_STR_LEN)

        self._name_list = parse_name_strings(data)

        return self._name_list

    def get_name(self, k):
        """Read a single counter name by index.

        Serves from the cached full table when available, otherwise falls
        back to (and populates) the sparse single-entry cache, fetching just
        this entry from the string table. Repeated lookups are free. Returns
        None if no string node is available or the entry is empty.
        """
        count = self.get_count()

        if count is not None and k >= count:
            raise IndexError(f"Counter index {k} out of range (count {count})")

        # full table cache takes precedence
        if self._name_list is not None:
            return self._name_list[k] if k < len(self._name_list) else None

        if k in self._name_dict:
            return self._name_dict[k]

        s = self.get_string_node()

        if s is None:
            return None

        data = s.read(k*NAME_STR_LEN, NAME_STR_LEN)

        if len(data) == 0:
            raise Exception("Short read while fetching statistics name")

        parsed = parse_name_strings(data)

        # cache the result, including empty entries (None), to avoid refetching
        self._name_dict[k] = parsed[0] if parsed else None

        return self._name_dict[k]

    def read_counters(self, count=None):
        """Read all counter values as a list of integers.

        Raises if the counter count cannot be determined and is not given.
        """
        if count is None:
            count = self.get_count()

        if count is None:
            raise Exception("Cannot determine counter count")

        # MemoryNode.read chunks to the interface transfer limit automatically
        data = self.read(0, count*COUNTER_LEN)

        return parse_counter_values(data)

    def read_counter(self, k):
        """Read a single counter value by index."""
        count = self.get_count()

        if count is not None and k >= count:
            raise IndexError(f"Counter index {k} out of range (count {count})")

        data = self.read(k*COUNTER_LEN, COUNTER_LEN)

        if len(data) == 0:
            raise Exception("Short read while fetching statistics counter")

        return parse_counter_values(data)[0]

node.register(StatsNode, STATS_NODE_TYPE)
