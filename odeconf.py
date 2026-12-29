#!/usr/bin/env python3
"""Find an Enttec Open DMX Ethernet (ODE) Mk1 and change its IP address.

  python3 odeconf.py                          find the node
  python3 odeconf.py --set-ip 2.0.0.2         show what would be sent
  python3 odeconf.py --set-ip 2.0.0.2 --write change the address
  python3 odeconf.py --restart                only restart the node

Unofficial and not affiliated with Enttec. Use at your own risk.
See PROTOCOL.md for the packet formats and what is still unknown.
"""
import argparse
import ipaddress
import re
import select
import socket
import subprocess
import sys
import time

POLL_PORT = 3333
COMMAND_PORT = 3330  # the node also sends all its replies to this port
BROADCAST = "255.255.255.255"

# Writing is limited to the one setup that has been recorded and tested.
KNOWN_TYPE = b"\x00\x0b"
KNOWN_FIRMWARE = 22  # 2.2
KNOWN_NAME = b"Open DMX Ethernet"
KNOWN_REPLY = KNOWN_NAME + bytes([0, 0, 0, 1, 1]) + bytes(14) + b"\xff" * 16 + bytes(4)
KNOWN_SETTINGS = bytes([1]) + KNOWN_NAME + bytes([0, 0, 1, 1, 1, 0])


def config_packet(node_type, ip, mac):
    return (b"ESCP" + node_type + ipaddress.IPv4Address(ip).packed + mac
            + len(KNOWN_SETTINGS).to_bytes(2, "big") + KNOWN_SETTINGS)


def restart_packet(mac):
    return b"ESZZ" + mac


def is_known_setup(reply):
    return (reply[10:12] == KNOWN_TYPE and reply[12] == KNOWN_FIRMWARE
            and reply[24:27] == b"\x01\0\0" and reply[27:] == KNOWN_REPLY)


def masked(reply):
    """Hex dump of a reply without the device-specific half of the MAC address."""
    parts = reply.hex(" ").split(" ")
    parts[7:10] = ["xx"] * 3
    return " ".join(parts)


def masked_mac(mac):
    """MAC address without its device-specific half."""
    return mac[:3].hex(":") + ":xx:xx:xx"


def find_interface(ip):
    if sys.platform != "darwin":
        return None
    out = subprocess.run(["route", "-n", "get", ip], capture_output=True, text=True).stdout
    m = re.search(r"interface: (\S+)", out)
    return m and m.group(1)


def local_networks(iface):
    """The computer's addresses on this network port. Empty if unknown (always, except on macOS)."""
    if sys.platform != "darwin" or not iface:
        return []
    out = subprocess.run(["ifconfig", iface], capture_output=True, text=True).stdout
    return [ipaddress.IPv4Interface((ip, bin(int(mask, 16)).count("1")))
            for ip, mask in re.findall(r"\binet (\S+) netmask (0x[0-9a-f]+)", out)]


def is_own_address(ip):
    """Only an address of this computer can be bound. Sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.bind((str(ip), 0))
        except OSError:
            return False
    return True


def address_problem(ip, networks, other_range=False):
    """Say why the node shouldn't get this address, or return None."""
    if ip.packed[0] == 0 or ip.is_loopback or ip.is_multicast or ip.is_reserved:
        return f"{ip} is not a usable device address."
    matching = [n.network for n in networks if ip in n.network]
    for net in matching:
        if net.prefixlen < 31 and ip in (net.network_address, net.broadcast_address):
            return f"{ip} is the network or broadcast address of {net}."
    if is_own_address(ip):
        return f"{ip} is this computer's own address."
    if not matching and not other_range:
        where = ("outside this computer's range (" + ", ".join(str(n.network) for n in networks) + ")"
                 if networks else "in a range this tool can't check here")
        return (f"{ip} is {where}. You may not reach the node there until you change the\n"
                "computer's address. If that is what you want, add --other-range.")
    return None


def open_socket(port, iface):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    if iface and sys.platform == "darwin":  # IP_BOUND_IF: broadcast on this port only
        s.setsockopt(socket.IPPROTO_IP, 25, socket.if_nametoindex(iface))
    s.bind(("", port))
    return s


def listen(socks, seconds):
    end = time.time() + seconds
    while (left := end - time.time()) > 0:
        for s in select.select(socks, [], [], left)[0]:
            data, addr = s.recvfrom(2048)
            if data[:4] == b"ESPR" and len(data) >= 27:
                yield data, addr[0]


def discover(tx, rx, tries=3):
    nodes = {}
    for _ in range(tries):
        tx.sendto(b"ESPP\x01", (BROADCAST, POLL_PORT))
        for data, ip in listen([tx, rx], 1):
            nodes[data[4:10]] = (ip, data)
    return nodes


def longest_silence(tx, rx, seconds):
    """Poll the node constantly and return the longest gap between its replies."""
    start = last = time.time()
    gap = 0
    while time.time() - start < seconds:
        try:
            tx.sendto(b"ESPP\x01", (BROADCAST, POLL_PORT))
            for _ in listen([tx, rx], 0.25):
                gap, last = max(gap, time.time() - last), time.time()
        except OSError:  # the link drops while a directly connected node restarts
            time.sleep(0.25)
    return max(gap, time.time() - last)


def wait_for_restart(tx, rx, seconds=20):
    print(f"watching the node for {seconds} seconds ...")
    gap = longest_silence(tx, rx, seconds)
    restarted = gap > 1
    print(f"longest silence: {gap:.1f} s -", "it restarted" if restarted else "no restart seen")
    return restarted


def main(argv=None):
    p = argparse.ArgumentParser(description="IP configuration for the Enttec ODE Mk1 (unofficial)")
    p.add_argument("--set-ip", metavar="IP", type=ipaddress.IPv4Address, help="new address (dry run)")
    p.add_argument("--write", action="store_true", help="really send the new address")
    p.add_argument("--other-range", action="store_true",
                   help="allow a new address outside this computer's range")
    p.add_argument("--restart", action="store_true", help="only restart the node")
    p.add_argument("--raw", action="store_true", help="show the full reply, MAC address masked")
    p.add_argument("--near", metavar="IP", default="2.0.0.1",
                   help="macOS: use the network port that leads to this address (default: %(default)s)")
    p.add_argument("--interface", metavar="NAME", help="macOS: use this network port, e.g. en11")
    a = p.parse_args(argv)
    if a.write and not a.set_ip:
        p.error("--write needs --set-ip")
    if a.other_range and not a.set_ip:
        p.error("--other-range needs --set-ip")
    if a.restart and a.set_ip:
        p.error("use either --restart or --set-ip")

    iface = a.interface or find_interface(a.near)
    print("network port:", iface or "system default")
    if a.set_ip:
        problem = address_problem(a.set_ip, local_networks(iface), a.other_range)
        if problem:
            sys.exit(f"{problem}\nNothing sent.")
    try:
        tx, rx = open_socket(POLL_PORT, iface), open_socket(COMMAND_PORT, iface)
    except OSError as e:
        sys.exit(f"Can't open UDP port 3330/3333 ({e.strerror}). Quit NMU, EMU and lighting software.")

    try:
        nodes = discover(tx, rx)
    except OSError as e:
        sys.exit(f"Can't search on this network port ({e.strerror}).")
    for mac, (ip, d) in nodes.items():
        print(f"found: {ip}  mac {masked_mac(mac)}  type {d[10:12].hex()}  firmware {d[12] / 10}")
        if a.raw:
            print("reply:", masked(d))
    if not nodes:
        sys.exit("No node found.")
    if not (a.restart or a.set_ip):
        return
    if len(nodes) > 1:
        sys.exit("More than one node found. Connect only the one you want to change.")

    (mac, (old_ip, reply)), = nodes.items()
    if a.restart:
        try:
            rx.sendto(restart_packet(mac), (old_ip, COMMAND_PORT))
        except OSError as e:
            sys.exit(f"Sending the restart failed ({e.strerror}). Check the cable and power.")
        print("restart sent to", old_ip)
        wait_for_restart(tx, rx)
        return

    if not is_known_setup(reply):
        sys.exit("This node's type, firmware or settings differ from the tested ones. Nothing sent.\n"
                 "Please open an issue with the output of --raw.")
    config = config_packet(reply[10:12], a.set_ip, mac)
    print(f"change: {old_ip} -> {a.set_ip}")
    print("packet:", config.hex(" "))
    if not a.write:
        print("Dry run, nothing changed. Add --write to send it.")
        return

    try:
        rx.sendto(config, (old_ip, COMMAND_PORT))
    except OSError as e:
        sys.exit(f"Sending the settings failed ({e.strerror}). The address has probably not changed.\n"
                 "Check the cable and power, then run the tool without options to see the\n"
                 "node's address before you try again.")
    print("settings sent to", old_ip)
    if not wait_for_restart(tx, rx):  # firmware 2.2 appears to restart by itself
        try:
            rx.sendto(restart_packet(mac), (old_ip, COMMAND_PORT))
            print("restart sent to", old_ip)
        except OSError as e:  # the settings are out, so still check the address below
            print(f"restart not sent ({e.strerror})")
        wait_for_restart(tx, rx)
    tx.close()
    rx.close()
    try:
        tx, rx = open_socket(POLL_PORT, iface), open_socket(COMMAND_PORT, iface)
        now = discover(tx, rx).get(mac)
    except OSError as e:
        sys.exit(f"Network port not ready ({e.strerror}). Run the tool again without options.")
    if not now:
        sys.exit("No answer yet. Wait a moment and run the tool again without options.")
    if now[0] != str(a.set_ip):
        sys.exit(f"node is still at {now[0]} - NOT changed")
    print("node is now at", now[0], "- success")


if __name__ == "__main__":
    main()
