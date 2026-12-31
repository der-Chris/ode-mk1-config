#!/usr/bin/env python3
"""Pretend to be an ODE Mk1, to see what NMU sends without a real node.

  python3 fake_node.py --interface en11
  python3 fake_node.py --interface en11 --reply 49=35   change byte 49 of the reply
  python3 fake_node.py --interface en11 --obey          also store settings and restart

Answers the search (ESPP) with the reply of the known setup and a made-up MAC
address. Everything else is only shown, unless --obey is given. Then it behaves
like the model in ode_model.py, which is partly assumed, and remembers its
settings in a file. --reset goes back to the known setup. It never sends a command.
Unplug the real node first. This won't start if a real node answers.
"""
import argparse
import ipaddress
import json
import os
import re
import select
import socket
import sys
import time

import artnet
import odeconf
from ode_model import MAC, Ode

STATE_FILE = "fake_node_state.json"
REPLY = Ode("0.0.0.0").search_reply()  # the known setup


def reply_byte(text):
    """Parse OFFSET=HEX. Only the settings after the device name can be changed."""
    m = re.fullmatch(r"(\d+)=([0-9a-fA-F]{2})", text)
    if not m or not 45 <= int(m.group(1)) < len(REPLY):
        raise argparse.ArgumentTypeError(f"{text!r} is not OFFSET=HEX with an offset from 45 to 82")
    return int(m.group(1)), int(m.group(2), 16)


def changed_reply(changes):
    reply = bytearray(REPLY)
    for offset, value in changes:
        reply[offset] = value
    return bytes(reply)


def answer(data, reply=REPLY):
    """The node answers only search type 1."""
    return reply if data[:5] == b"ESPP\x01" else None


def describe(data):
    head = data[:4]
    name = head.decode("ascii") if head.isalnum() and head.isascii() else "unknown"
    text = f"{name}, {len(data)} bytes: {data.hex(' ')}"
    if head == b"ESCP" and len(data) >= 16:
        ip = ipaddress.IPv4Address(data[6:10])
        same = data == odeconf.config_packet(odeconf.KNOWN_TYPE, ip, MAC)
        text += f"\n    new address {ip}, last six bytes {data[-6:].hex(' ')}"
        text += "\n    " + ("same settings as" if same else "DIFFERENT from") + " the known packet"
    return text


def is_own_reply(data):
    """The simulated node's own broadcast can come back to it."""
    return data[:10] == REPLY[:10]


def handle(sock, port, node_reply=REPLY):
    data, addr = sock.recvfrom(2048)
    if is_own_reply(data):
        return
    reply = answer(data, node_reply)
    print(f"{time.strftime('%H:%M:%S')} from {addr[0]} to port {port}: {describe(data)}", flush=True)
    if reply:
        # like the real node: to everyone on port 3330, whoever asked and on whichever port
        sock.sendto(reply, (odeconf.BROADCAST, odeconf.COMMAND_PORT))


def handle_obeying(sock, port, ode, pollers, address=None):
    """Like handle(), but the node obeys. pollers: who has sent an ArtPoll so far."""
    data, addr = sock.recvfrom(2048)
    if is_own_reply(data):
        return
    reply, reply_port, note = ode.receive(data, port, time.monotonic())
    if artnet.is_poll(data):  # lighting software repeats it every few seconds
        text = None if addr[0] in pollers else "ArtPoll, shown only once"
        pollers.add(addr[0])
    else:
        text = describe(data)
    if text:
        print(f"{time.strftime('%H:%M:%S')} from {addr[0]} to port {port}: {text}", flush=True)
        if note:
            print(f"    {note}", flush=True)
    if reply:
        if address:
            sock = address.socks.get(reply_port)
        if sock:
            # like the real node: search replies go to everyone
            to = odeconf.BROADCAST if reply_port == odeconf.COMMAND_PORT else addr[0]
            sock.sendto(reply, (to, reply_port))


class Address:
    """Answers from the node's own address, if this computer has it. Only on macOS."""

    def __init__(self, interface):
        self.interface, self.ip, self.socks = interface, None, {}

    def update(self, ip):
        """Follow the node to this address. Prints what to do if the computer lacks it."""
        if ip == self.ip and self.socks:
            return
        self.close()
        first, self.ip = ip != self.ip, ip
        try:
            if not usable(ip):
                raise OSError("not a usable address")
            for port in (odeconf.COMMAND_PORT, artnet.ARTNET_PORT):
                self.socks[port] = open_socket(port, self.interface, ip)
        except OSError:
            self.close()
            if first:
                print(f"The node is at {ip} now, but this Mac doesn't have that address, so the node\n"
                      "can't answer. If no other device uses it, add it in another window:\n"
                      f"    sudo ifconfig {self.interface} alias {ip} 255.255.255.255\n"
                      "and remove it when you're done:\n"
                      f"    sudo ifconfig {self.interface} -alias {ip}", flush=True)
            return
        print(f"The node answers from {ip}.", flush=True)

    def close(self):
        for s in self.socks.values():
            s.close()
        self.socks = {}


def usable(ip):
    ip = ipaddress.IPv4Address(ip)
    return not (ip.packed[0] == 0 or ip.is_loopback or ip.is_multicast or ip.is_reserved)


def load_state(path, ode):
    """Take over the saved settings. No file: the known setup."""
    try:
        with open(path, encoding="utf-8") as f:
            ode.load(json.load(f))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        sys.exit(f"Can't use the saved settings in {path}: {e}\nStart with --reset to replace them.")


def save_state(path, ode):
    try:
        with open(path + ".new", "w", encoding="utf-8") as f:
            json.dump(ode.settings(), f, indent=2)
        os.replace(path + ".new", path)  # never leaves half a file
    except OSError as e:
        print(f"can't save the settings: {e}", flush=True)


def check_interface(interface):
    """Refuse everything that could make it listen on all network ports."""
    if sys.platform not in ("darwin", "win32", "linux"):
        sys.exit("This works only on macOS, Windows and Linux.")
    if not interface:
        sys.exit("--interface is empty.")
    if sys.platform == "win32":
        try:
            if ipaddress.IPv4Address(interface).is_unspecified:
                raise ValueError
        except ValueError:
            sys.exit("On Windows, give the IP address of this computer's network port,\n"
                     "for example --interface 2.0.0.3")


def open_socket(port, interface, address=""):
    """Open a UDP port on one network port only. address: only macOS, see Address."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        if sys.platform == "darwin":
            # SO_REUSEADDR allows one socket for all addresses and one for a single address.
            # Another program still can't open the same port.
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.setsockopt(socket.IPPROTO_IP, 25, socket.if_nametoindex(interface))  # IP_BOUND_IF
            s.bind((address, port))
        elif sys.platform == "win32":  # also gets the broadcasts of that network port
            s.bind((interface, port))
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode())
            s.bind(("", port))
    except OSError:
        s.close()
        raise
    return s


def own_ip(interface):
    """This computer's address on the network port. Sends nothing."""
    if sys.platform == "win32":
        return interface
    s = open_socket(0, interface)
    try:
        s.connect((odeconf.BROADCAST, 9))  # only selects the address, UDP sends nothing yet
        return s.getsockname()[0]
    finally:
        s.close()


def main(argv=None):
    p = argparse.ArgumentParser(description="Simulated ODE Mk1 that shows what NMU sends")
    p.add_argument("--interface", metavar="NAME", required=True,
                   help="network port that leads to the computer with NMU, e.g. en11; "
                        "on Windows its IP address")
    p.add_argument("--reply", metavar="OFFSET=HEX", type=reply_byte, action="append", default=[],
                   help="change one byte of the reply, to see how NMU shows it; can be repeated")
    p.add_argument("--obey", action="store_true",
                   help="store settings and restart like a real node, and answer ArtPoll")
    p.add_argument("--state", metavar="FILE", default=STATE_FILE,
                   help="with --obey: where the settings are saved (default: %(default)s)")
    p.add_argument("--reset", action="store_true",
                   help="with --obey: forget the saved settings and start with the known setup")
    a = p.parse_args(argv)
    if a.obey and a.reply:
        p.error("use either --obey or --reply")
    if a.reset and not a.obey:
        p.error("--reset needs --obey")
    reply = changed_reply(a.reply)
    check_interface(a.interface)
    ports = [odeconf.POLL_PORT, odeconf.COMMAND_PORT] + [artnet.ARTNET_PORT] * a.obey
    try:
        socks = {open_socket(port, a.interface): port for port in ports}
    except OSError as e:
        sys.exit(f"Can't open UDP port {'/'.join(map(str, ports))} on {a.interface} ({e.strerror}).\n"
                 "Quit NMU and lighting software on this computer.")
    try:
        ode = Ode(own_ip(a.interface), can_move=sys.platform == "darwin") if a.obey else None
        found = odeconf.discover(*list(socks)[:2])
    except OSError as e:
        sys.exit(f"Can't use {a.interface} ({e.strerror}). Is the cable connected?")
    if found:
        sys.exit("A real node answered. Unplug it first, so that NMU can't change it.")
    print("No real node found. Simulated node is ready, stop it with Ctrl-C.")
    address = None
    if ode:
        if not a.reset:
            load_state(a.state, ode)
        save_state(a.state, ode)
        print(f"It obeys commands on port {odeconf.COMMAND_PORT}. Now: {ode.summary()}", flush=True)
        if ode.can_move:
            address = Address(a.interface)
            address.update(ode.ip)
    else:
        print("reply bytes 45 to 49:", reply[45:50].hex(" "), flush=True)
    pollers = set()
    try:
        while True:
            ports = dict(socks)
            if address:
                ports.update({s: port for port, s in address.socks.items()})
            # the time limit lets Ctrl-C through on Windows
            for s in select.select(list(ports), [], [], 0.5)[0]:
                try:
                    if ode:
                        restarts = ode.restarts
                        handle_obeying(s, ports[s], ode, pollers, address)
                        if ode.restarts != restarts:
                            save_state(a.state, ode)
                    else:
                        handle(s, ports[s], reply)
                except ConnectionResetError:
                    pass  # Windows: an earlier answer reached a closed port
                except OSError as e:
                    print(f"network error: {e.strerror}", flush=True)
            if address:
                address.update(ode.ip)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
