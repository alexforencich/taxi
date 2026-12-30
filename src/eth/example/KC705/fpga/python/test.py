#!/usr/bin/env python
"""

Copyright (c) 2017-2026 FPGA Ninja, LLC

Authors:
- Alex Forencich

"""

import argparse

import xfcp.interface
import xfcp.i2c_node
import xfcp.stats_node


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('-p', '--port', type=str, default='/dev/ttyUSB1', help="Port")
    parser.add_argument('-b', '--baud', type=int, default=0, help="Baud rate")
    parser.add_argument('-H', '--host', type=str, help="Host (i.e. 192.168.1.128:14000)")

    args = parser.parse_args()

    port = args.port
    baud = args.baud
    host = args.host

    intf = None

    if host is not None:
        # ethernet interface
        intf = xfcp.interface.UDPInterface(host)
    else:
        # serial interface
        intf = xfcp.interface.SerialInterface(port, baud)

    root = intf.enumerate()

    print("XFCP node tree:")
    root.print_tree()

    i2c_nodes = root.find_by_type(xfcp.i2c_node.I2CNode)

    if len(i2c_nodes) == 0:
        print("No I2C nodes exposed via XFCP")

    for i2c in i2c_nodes:
        print(f"{i2c.path_string()}: I2C bus device addresses:")
        for dev in i2c.enum_devices():
            print(hex(dev))

    stats_nodes = root.find_by_type(xfcp.stats_node.StatsNode)

    if len(stats_nodes) == 0:
        print("No statistics nodes exposed via XFCP")

    for stats in stats_nodes:
        print(f"{stats.path_string()}: Statistics counters:")

        names = stats.get_names()
        values = stats.read_counters()

        for k in range(len(values)):
            name = names[k] if names is not None and k < len(names) else None
            if name is None:
                # empty name implies an unused counter - suppress by default
                if names is not None:
                    continue
                print(f"[{k}]: {values[k]}")
            else:
                print(f"[{k}] {name}: {values[k]}")


if __name__ == "__main__":
    main()
