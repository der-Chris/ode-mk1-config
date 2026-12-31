#!/usr/bin/env python3
"""Find an Enttec Open DMX Ethernet (ODE) Mk1 and change its settings.

  python3 odeconf.py                          find the node, show its settings
  python3 odeconf.py --set-ip 2.0.0.2         show what would be sent
  python3 odeconf.py --set-ip 2.0.0.2 --write change the address
  python3 odeconf.py --universe 5 --name Bar  other settings, also --subnet,
                                              --protocol and --direction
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
from typing import NamedTuple

POLL_PORT = 3333
COMMAND_PORT = 3330  # the node also sends all its replies to this port
BROADCAST = "255.255.255.255"

OUTPUT, INPUT = 1, 2
ESP, ARTNET = 0, 1
DIRECTIONS = {"output": OUTPUT, "input": INPUT}
PROTOCOLS = {"esp": ESP, "artnet": ARTNET}
NAME_FIELD = 20  # including the zero byte at the end

# Writing is limited to this type and firmware, and to settings that were recorded.
KNOWN_TYPE = b"\x00\x0b"
KNOWN_FIRMWARE = 22  # 2.2
KNOWN_NAME = b"Open DMX Ethernet"
KNOWN_REPLY = KNOWN_NAME + bytes([0, 0, 0, 1, 1]) + bytes(14) + b"\xff" * 16 + bytes(4)
# What NMU 1.85 left in the unused end of the name field. A real node accepted it.
NAME_FILL = bytes(NAME_FIELD - 1) + b"\x01"


class Settings(NamedTuple):
    """Everything the node stores except its address."""
    name: bytes
    direction: int
    protocol: int
    universe: int  # Art-Net: subnet * 16 + universe

    def describe(self):
        """The settings as text, by name."""
        artnet = self.protocol == ARTNET
        return {"name": ascii(self.name.decode("latin-1")),
                "direction": "input" if self.direction == INPUT else "output",
                "protocol": "Art-Net" if artnet else "ESP",
                "universe": (f"subnet {self.universe >> 4}, universe {self.universe & 15}" if artnet
                             else f"universe {self.universe}")}


KNOWN_SETTINGS = Settings(KNOWN_NAME, OUTPUT, ARTNET, 0)


def config_packet(node_type, ip, mac, settings=KNOWN_SETTINGS):
    name = settings.name + b"\0"
    rest = b"\x01" + name + NAME_FILL[len(name):] + bytes(settings[1:])
    return (b"ESCP" + node_type + ipaddress.IPv4Address(ip).packed + mac
            + len(rest).to_bytes(2, "big") + rest)


def read_settings(reply):
    """The settings in a search reply, or None if they contain something unknown."""
    if len(reply) < 50:
        return None
    name, end, _ = reply[27:27 + NAME_FIELD].partition(b"\0")
    settings = Settings(name, *reply[47:50])
    if (not end or not is_plain(name) or settings.direction not in DIRECTIONS.values()
            or settings.protocol not in PROTOCOLS.values()):
        return None
    return settings


def is_plain(name):
    """Only printable ASCII characters."""
    return all(32 <= c < 127 for c in name)


def restart_packet(mac):
    return b"ESZZ" + mac


def is_known_setup(reply):
    return (reply[10:12] == KNOWN_TYPE and reply[12] == KNOWN_FIRMWARE
            and reply[24:27] == b"\x01\0\0" and read_settings(reply) is not None
            and reply[50:] == KNOWN_REPLY[23:])


def changed_settings(old, name=None, direction=None, protocol=None, subnet=None, universe=None):
    """The old settings with the given changes. Raises ValueError if they don't fit together."""
    new = old._replace(name=old.name if name is None else name,
                       direction=DIRECTIONS.get(direction, old.direction),
                       protocol=PROTOCOLS.get(protocol, old.protocol))
    if new.protocol == ESP:
        if subnet is not None:
            raise ValueError("ESP has no subnet. Use --universe with 0 to 255.")
        return new if universe is None else new._replace(universe=universe)
    if universe is not None and universe > 15:
        raise ValueError("Art-Net universes go from 0 to 15. Use --subnet for the rest.")
    return new._replace(universe=(old.universe >> 4 if subnet is None else subnet) << 4
                        | (old.universe & 15 if universe is None else universe))


def name_option(text):
    if not (text.isascii() and is_plain(text.encode()) and 1 <= len(text) < NAME_FIELD):
        raise argparse.ArgumentTypeError(
            f"the name needs 1 to {NAME_FIELD - 1} characters, without accents or special characters")
    return text.encode()


def number_option(highest):
    def parse(text):
        if not re.fullmatch("[0-9]{1,3}", text) or int(text) > highest:
            raise argparse.ArgumentTypeError(f"{text!r} is not a number from 0 to {highest}")
        return int(text)
    return parse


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


def search_again(mac, iface):
    """Search with new sockets. Returns (address, reply), or None without an answer."""
    tx = rx = None
    try:
        tx, rx = open_socket(POLL_PORT, iface), open_socket(COMMAND_PORT, iface)
        return discover(tx, rx).get(mac)
    except OSError as e:
        sys.exit(f"Network port not ready ({e.strerror}). Run the tool again without options.")
    finally:
        for s in (tx, rx):
            if s:
                s.close()


def wake_up(mac, target, iface):
    """Restart a node that has taken its new address but doesn't answer searches any more."""
    try:
        tx, rx = open_socket(POLL_PORT, iface), open_socket(COMMAND_PORT, iface)
        with tx, rx:
            rx.sendto(restart_packet(mac), target)
            print("no answer, restart sent to", target[0])
            wait_for_restart(tx, rx)
    except OSError as e:
        print(f"restart not sent ({e.strerror})")


def wait_for_restart(tx, rx, seconds=20):
    print(f"watching the node for {seconds} seconds ...")
    gap = longest_silence(tx, rx, seconds)
    restarted = gap > 1
    print(f"longest silence: {gap:.1f} s -", "no restart seen" if not restarted
          else "it restarted" if gap < seconds / 2 else "it may not be back yet")
    return restarted


def main(argv=None):
    p = argparse.ArgumentParser(description="Configuration tool for the Enttec ODE Mk1 (unofficial)")
    p.add_argument("--set-ip", metavar="IP", type=ipaddress.IPv4Address, help="new address (dry run)")
    p.add_argument("--name", type=name_option, help="new device name, up to 19 characters (dry run)")
    p.add_argument("--subnet", metavar="N", type=number_option(15),
                   help="new Art-Net subnet, 0 to 15 (dry run)")
    p.add_argument("--universe", metavar="N", type=number_option(255),
                   help="new universe, 0 to 15, with ESP 0 to 255 (dry run)")
    p.add_argument("--protocol", choices=PROTOCOLS, help="new protocol (dry run)")
    p.add_argument("--direction", choices=DIRECTIONS,
                   help="output: network to DMX, input: DMX to network (dry run)")
    p.add_argument("--write", action="store_true", help="really send the new settings")
    p.add_argument("--broadcast", action="store_true",
                   help="send to all devices, for a node outside this computer's range; "
                        "only the node with the right MAC address obeys")
    p.add_argument("--other-range", action="store_true",
                   help="allow a new address outside this computer's range")
    p.add_argument("--restart", action="store_true", help="only restart the node")
    p.add_argument("--raw", action="store_true", help="show the full reply, MAC address masked")
    p.add_argument("--near", metavar="IP", default="2.0.0.1",
                   help="macOS: use the network port that leads to this address (default: %(default)s)")
    p.add_argument("--interface", metavar="NAME", help="macOS: use this network port, e.g. en11")
    a = p.parse_args(argv)
    changes = {k: getattr(a, k) for k in ("name", "direction", "protocol", "subnet", "universe")}
    change = bool(a.set_ip) or any(v is not None for v in changes.values())
    if a.write and not change:
        p.error("--write needs --set-ip or another new setting")
    if a.broadcast and not (change or a.restart):
        p.error("--broadcast needs a new setting or --restart")
    if a.other_range and not a.set_ip:
        p.error("--other-range needs --set-ip")
    if a.restart and change:
        p.error("use either --restart or new settings")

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
        settings = read_settings(d) if d[10:12] == KNOWN_TYPE else None
        if settings:
            print("settings:", ", ".join(settings.describe().values()))
        if a.raw:
            print("reply:", masked(d))
    if not nodes:
        sys.exit("No node found.")
    if not (a.restart or change):
        return
    if len(nodes) > 1:
        sys.exit("More than one node found. Connect only the one you want to change.")

    (mac, (old_ip, reply)), = nodes.items()
    target = (BROADCAST if a.broadcast else old_ip, COMMAND_PORT)
    if a.restart:
        try:
            rx.sendto(restart_packet(mac), target)
        except OSError as e:
            sys.exit(f"Sending the restart failed ({e.strerror}). Check the cable and power.")
        print("restart sent to", target[0])
        wait_for_restart(tx, rx)
        return

    if not is_known_setup(reply):
        sys.exit("This node's type, firmware or settings differ from the tested ones. Nothing sent.\n"
                 "Please open an issue with the output of --raw.")
    old = read_settings(reply)
    new_ip = str(a.set_ip or old_ip)
    try:
        new = changed_settings(old, **changes)
    except ValueError as e:
        sys.exit(f"{e}\nNothing sent.")
    if (new_ip, new) == (old_ip, old):
        print("The node already has these settings. Nothing sent.")
        return
    config = config_packet(reply[10:12], new_ip, mac, new)
    if new_ip != old_ip:
        print(f"change address: {old_ip} -> {new_ip}")
    before, after = old.describe(), new.describe()
    for key in before:
        if before[key] != after[key]:
            print(f"change {key}: {before[key]} -> {after[key]}")
    print("packet:", config.hex(" "))
    if not a.write:
        print("Dry run, nothing changed. Add --write to send it.")
        return

    try:
        rx.sendto(config, target)
    except OSError as e:
        sys.exit(f"Sending the settings failed ({e.strerror}). They have probably not changed.\n"
                 "Check the cable and power, then run the tool without options to see the\n"
                 "node's settings before you try again. If the node is outside this computer's\n"
                 "range, add --broadcast.")
    print("settings sent to", target[0])
    restarted = wait_for_restart(tx, rx)  # firmware 2.2 restarts by itself
    if not restarted:  # observed once: the node didn't react, but did the second time
        try:
            rx.sendto(config, target)
            print("settings sent again to", target[0])
        except OSError as e:
            print(f"settings not sent again ({e.strerror})")
        restarted = wait_for_restart(tx, rx)
    if not restarted:
        try:
            rx.sendto(restart_packet(mac), target)
            print("restart sent to", target[0])
        except OSError as e:  # the settings are out, so still check them below
            print(f"restart not sent ({e.strerror})")
        wait_for_restart(tx, rx)
    tx.close()
    rx.close()
    now = search_again(mac, iface)
    if not now:  # observed after an address change: it answered ping there, but no search
        wake_up(mac, (BROADCAST if a.broadcast else new_ip, COMMAND_PORT), iface)
        now = search_again(mac, iface)
    if not now:
        sys.exit("No answer. Unplug the node's power, plug it in again and wait a moment. Then run\n"
                 "the tool without options.")
    ip, settings = now[0], read_settings(now[1])
    if ip != new_ip:
        sys.exit(f"node is {'still ' if ip == old_ip else ''}at {ip}, not at {new_ip} - NOT changed")
    if settings != new:
        shown = ", ".join(settings.describe().values()) if settings else "unknown values"
        sys.exit(f"node is at {ip}, but its settings are NOT as requested: {shown}")
    print("settings:", ", ".join(new.describe().values()))
    print("node is now at", ip, "- success")
    if ip != old_ip:
        print(f"Unplug the node's power once before another device uses {old_ip}. Until then,\n"
              "the node may keep answering there too.")


if __name__ == "__main__":
    main()
