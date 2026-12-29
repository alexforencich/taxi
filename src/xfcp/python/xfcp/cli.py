#!/usr/bin/env python
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""

Copyright (c) 2017-2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import argparse
import sys

from . import interface
from . import node
from . import i2c_node
from . import stats_node


def resolve_nodes(root, path, cls, all_matches):
    """Resolve target node(s) for an operation.

    With an explicit path, resolves and type-checks that single node.
    Without a path, auto-detects nodes of the given class; if multiple
    matches are found, --all is required (or an explicit path).

    Returns (list of nodes, error message or None).
    """
    if path is not None:
        n = root.get_by_path(path)

        if n is None:
            return [], f"Error: invalid path ({path})"

        if not isinstance(n, cls):
            return [], f"Error: not a {cls.__name__} ({path})"

        return [n], None

    matches = root.find_by_type(cls)

    if len(matches) == 0:
        return [], f"Error: no {cls.__name__} nodes found"

    if len(matches) > 1 and not all_matches:
        paths = ', '.join('[' + m.path_string() + ']' for m in matches)
        return [], f"Error: multiple {cls.__name__} nodes found ({paths}) - specify a path or use --all"

    return matches, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('-p', '--port', type=str, default='/dev/ttyUSB0', help="Port")
    parser.add_argument('-b', '--baud', type=int, default=115200, help="Baud rate (0 = auto-detect)")
    parser.add_argument('-H', '--host', type=str, help="Host (i.e. 192.168.1.128:14000)")
    parser.add_argument('--all', action='store_true', help="Operate on all auto-detected nodes (multiple matches)")
    parser.add_argument('--enum', action='store_true', help="Enumerate modules")
    parser.add_argument('--id', type=str, nargs=1, metavar=('PATH',), action='append', help="Identify module")
    parser.add_argument('--write', type=str, nargs='+', action='append', help="Memory write: [PATH] ADDR DATA (PATH optional - auto-detect)")
    parser.add_argument('--read', type=str, nargs='+', action='append', help="Memory read: [PATH] ADDR LEN (PATH optional - auto-detect)")
    parser.add_argument('--write_i2c', type=str, nargs='+', action='append', help="I2C write: [PATH] DEV_ADDR DATA (PATH optional - auto-detect)")
    parser.add_argument('--read_i2c', type=str, nargs='+', action='append', help="I2C read: [PATH] DEV_ADDR LEN (PATH optional - auto-detect)")
    parser.add_argument('--enum_i2c', type=str, nargs='*', action='append', help="I2C enumerate: [PATH...] (no PATH - auto-detect)")
    parser.add_argument('--stats', type=str, nargs='*', action='append', help="Read statistics counters: [PATH...] (no PATH - auto-detect)")
    parser.add_argument('--stats_all', action='store_true', help="Also display statistics counters without names (suppressed by default when a name table exists)")

    args = parser.parse_args()

    if args.host is not None:
        # Ethernet interface
        intf = interface.UDPInterface(args.host)
    else:
        # serial interface
        intf = interface.SerialInterface(args.port, args.baud)

    n = intf.enumerate()

    if args.baud == 0:
        # diagnostic feedback on what auto-detection found (stderr keeps stdout clean)
        try:
            bridge = getattr(intf, 'bridge', None)
            bdesc = f"{bridge[2]} [{bridge[0]:04x}:{bridge[1]:04x}]" if bridge else "unknown"
            print(f"auto-detect: bridge {bdesc}, candidates {getattr(intf, 'baud_candidates', ())}, locked {getattr(intf, 'baud', '?')} baud (nominal)", file=sys.stderr)
        except Exception:
            pass

    status = 0

    do_enumerate = args.enum

    if do_enumerate:
        do_enumerate = False
        n.print_tree()
    else:
        do_enumerate = True

    if args.id is not None:
        do_enumerate = False
        for item in args.id:
            path = item[0]
            n2 = n.get_by_path(path)
            if n2 is None:
                print(f"Error: invalid path ({path})", file=sys.stderr)
                status = 1
            else:
                print(' '.join(('{:02x}'.format(x) for x in n2.id_pkt.payload)))

    if args.write is not None:
        do_enumerate = False
        for item in args.write:
            if len(item) == 3:
                path, addr_str, data_str = item
            elif len(item) == 2:
                path, addr_str, data_str = None, item[0], item[1]
            else:
                print(f"Error: invalid write arguments (expected [PATH] ADDR DATA)", file=sys.stderr)
                status = 1
                continue

            nodes, err = resolve_nodes(n, path, node.MemoryNode, args.all)

            if err is not None:
                print(err, file=sys.stderr)
                status = 1
                continue

            for n2 in nodes:
                try:
                    addr = int(addr_str, 0)
                    data = bytearray.fromhex(data_str)
                    i = n2.write(addr, data)
                except ValueError as e:
                    print(f"Error: invalid write arguments ({e})", file=sys.stderr)
                    status = 1
                    continue

                print(f"{n2.path_string()}: Wrote {i} bytes to addr {addr:#x}")

    if args.read is not None:
        do_enumerate = False
        for item in args.read:
            if len(item) == 3:
                path, addr_str, len_str = item
            elif len(item) == 2:
                path, addr_str, len_str = None, item[0], item[1]
            else:
                print(f"Error: invalid read arguments (expected [PATH] ADDR LEN)", file=sys.stderr)
                status = 1
                continue

            nodes, err = resolve_nodes(n, path, node.MemoryNode, args.all)

            if err is not None:
                print(err, file=sys.stderr)
                status = 1
                continue

            for n2 in nodes:
                try:
                    addr = int(addr_str, 0)
                    count = int(len_str, 0)
                    data = n2.read(addr, count)
                except ValueError as e:
                    print(f"Error: invalid read arguments ({e})", file=sys.stderr)
                    status = 1
                    continue

                print(' '.join(('{:02x}'.format(x) for x in data)))

    if args.write_i2c is not None:
        do_enumerate = False
        for item in args.write_i2c:
            if len(item) == 3:
                path, addr_str, data_str = item
            elif len(item) == 2:
                path, addr_str, data_str = None, item[0], item[1]
            else:
                print(f"Error: invalid write_i2c arguments (expected [PATH] ADDR DATA)", file=sys.stderr)
                status = 1
                continue

            nodes, err = resolve_nodes(n, path, i2c_node.I2CNode, args.all)

            if err is not None:
                print(err, file=sys.stderr)
                status = 1
                continue

            for n2 in nodes:
                try:
                    addr = int(addr_str, 0)
                    data = bytearray.fromhex(data_str)
                    i = n2.write_i2c(addr, data)
                except ValueError as e:
                    print(f"Error: invalid write_i2c arguments ({e})", file=sys.stderr)
                    status = 1
                    continue

                print(f"{n2.path_string()}: Wrote {i} bytes to addr {addr:#x}")

    if args.read_i2c is not None:
        do_enumerate = False
        for item in args.read_i2c:
            if len(item) == 3:
                path, addr_str, len_str = item
            elif len(item) == 2:
                path, addr_str, len_str = None, item[0], item[1]
            else:
                print(f"Error: invalid read_i2c arguments (expected [PATH] ADDR LEN)", file=sys.stderr)
                status = 1
                continue

            nodes, err = resolve_nodes(n, path, i2c_node.I2CNode, args.all)

            if err is not None:
                print(err, file=sys.stderr)
                status = 1
                continue

            for n2 in nodes:
                try:
                    addr = int(addr_str, 0)
                    count = int(len_str, 0)
                    data = n2.read_i2c(addr, count)
                except ValueError as e:
                    print(f"Error: invalid read_i2c arguments ({e})", file=sys.stderr)
                    status = 1
                    continue

                print(' '.join(('{:02x}'.format(x) for x in data)))

    if args.enum_i2c is not None:
        do_enumerate = False

        paths = []

        for item in args.enum_i2c:
            paths.extend(item)

        if len(paths) == 0:
            nodes, err = resolve_nodes(n, None, i2c_node.I2CNode, args.all)
        else:
            nodes, err = [], None
            for path in paths:
                n2 = n.get_by_path(path)
                if n2 is None:
                    print(f"Error: invalid path ({path})", file=sys.stderr)
                    status = 1
                elif not isinstance(n2, i2c_node.I2CNode):
                    print(f"Error: not an I2CNode ({path})", file=sys.stderr)
                    status = 1
                else:
                    nodes.append(n2)

        if err is not None:
            print(err, file=sys.stderr)
            status = 1

        for n2 in nodes:
            s = f"{n2.path_string()}: I2C bus device addresses: "
            for dev in n2.enum_devices():
                s += hex(dev) + " "
            print(s)

    if args.stats is not None:
        do_enumerate = False

        paths = []

        for item in args.stats:
            paths.extend(item)

        if len(paths) == 0:
            nodes, err = resolve_nodes(n, None, stats_node.StatsNode, args.all)
        else:
            nodes, err = [], None
            for path in paths:
                n2 = n.get_by_path(path)
                if n2 is None:
                    print(f"Error: invalid path ({path})", file=sys.stderr)
                    status = 1
                elif not isinstance(n2, stats_node.StatsNode):
                    print(f"Error: not a StatsNode ({path})", file=sys.stderr)
                    status = 1
                else:
                    nodes.append(n2)

        if err is not None:
            print(err, file=sys.stderr)
            status = 1

        for n2 in nodes:
            try:
                names = n2.get_names()
                values = n2.read_counters()
            except Exception as e:
                print(f"Error: failed to read statistics ({e})", file=sys.stderr)
                status = 1
                continue

            nstr = n2.path_string()
            for k in range(len(values)):
                name = names[k] if names is not None and k < len(names) else None
                if name is None:
                    # empty name implies an unused counter - suppress by default
                    if names is not None and not args.stats_all:
                        continue
                    print(f"{nstr} [{k}]: {values[k]}")
                else:
                    print(f"{nstr} [{k}] {name}: {values[k]}")

    if do_enumerate:
        n.print_tree()

    sys.exit(status)


if __name__ == "__main__":
    main()
