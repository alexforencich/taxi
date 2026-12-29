#!/usr/bin/env python
# SPDX-License-Identifier: CERN-OHL-S-2.0
"""

Copyright (c) 2017-2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import argparse

from . import interface
from . import node
from . import i2c_node


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('-p', '--port', type=str, default='/dev/ttyUSB0', help="Port")
    parser.add_argument('-b', '--baud', type=int, default=115200, help="Baud rate")
    parser.add_argument('-H', '--host', type=str, help="Host (i.e. 192.168.1.128:14000)")
    parser.add_argument('--enum', action='store_true', help="Enumerate modules")
    parser.add_argument('--id', type=str, nargs=1, metavar=('PATH',), action='append', help="Identify module")
    parser.add_argument('--write', type=str, nargs=3, metavar=('PATH', 'ADDR', 'DATA'), action='append', help="Memory write")
    parser.add_argument('--read', type=str, nargs=3, metavar=('PATH', 'ADDR', 'LEN'), action='append', help="Memory read")
    parser.add_argument('--write_i2c', type=str, nargs=3, metavar=('PATH', 'ADDR', 'DATA'), action='append', help="I2C write")
    parser.add_argument('--read_i2c', type=str, nargs=3, metavar=('PATH', 'ADDR', 'LEN'), action='append', help="I2C read")
    parser.add_argument('--enum_i2c', type=str, nargs=1, metavar=('PATH'), action='append', help="I2C enumerate")

    args = parser.parse_args()

    port = args.port
    baud = args.baud
    host = args.host

    intf = None

    if host is not None:
        # Ethernet interface
        intf = interface.UDPInterface(host)
    else:
        # serial interface
        intf = interface.SerialInterface(port, baud)

    n = intf.enumerate()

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
                print(f"Error: invalid path ({path})")
            else:
                print(' '.join(('{:02x}'.format(x) for x in n2.id_pkt.payload)))

    if args.write is not None:
        do_enumerate = False
        for item in args.write:
            path = item[0]
            n2 = n.get_by_path(path)
            if n2 is None:
                print(f"Error: invalid path ({path})")
            elif isinstance(n2, xfcp.node.MemoryNode):
                addr = int(item[1], 0)
                i = n2.write(addr, bytearray.fromhex(item[2]))
                print(f"{path}: Wrote {i} bytes to addr {addr:#x}")
            else:
                print(f"Error: not a MemoryNode ({path})")

    if args.read is not None:
        do_enumerate = False
        for item in args.read:
            path = item[0]
            n2 = n.get_by_path(path)
            if n2 is None:
                print(f"Error: invalid path ({path})")
            elif isinstance(n2, xfcp.node.MemoryNode):
                data = n2.read(int(item[1], 0), int(item[2], 0))
                print(' '.join(('{:02x}'.format(x) for x in data)))
            else:
                print(f"Error: not a MemoryNode ({path})")

    if args.write_i2c is not None:
        do_enumerate = False
        for item in args.write_i2c:
            path = item[0]
            n2 = n.get_by_path(path)
            if n2 is None:
                print(f"Error: invalid path ({path})")
            elif isinstance(n2, xfcp.i2c_node.I2CNode):
                addr = int(item[1], 0)
                i = n2.write_i2c(addr, bytearray.fromhex(item[2]))
                print(f"{path}: Wrote {i} bytes to addr {addr:#x}")
            else:
                print(f"Error: not a I2CNode ({path})")

    if args.read_i2c is not None:
        do_enumerate = False
        for item in args.read_i2c:
            path = item[0]
            n2 = n.get_by_path(path)
            if n2 is None:
                print(f"Error: invalid path ({path})")
            elif isinstance(n2, xfcp.i2c_node.I2CNode):
                data = n2.read_i2c(int(item[1], 0), int(item[2], 0))
                print(' '.join(('{:02x}'.format(x) for x in data)))
            else:
                print(f"Error: not a I2CNode ({path})")

    if args.enum_i2c is not None:
        do_enumerate = False
        for item in args.enum_i2c:
            path = item[0]
            n2 = n.get_by_path(path)
            if n2 is None:
                print(f"Error: invalid path ({path})")
            elif isinstance(n2, xfcp.i2c_node.I2CNode):
                s = f"{path}: I2C bus device addresses: "
                for dev in n2.enum_devices():
                    s += hex(dev) + " "
                print(s)
            else:
                print(f"Error: not an I2CNode ({path})")

    if do_enumerate:
        n.print_tree()


if __name__ == "__main__":
    main()
