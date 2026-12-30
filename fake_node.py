#!/usr/bin/env python3
"""Pretend to be an ODE Mk1, to see what NMU sends without a real node.

  python3 fake_node.py --interface en11
  python3 fake_node.py --interface en11 --reply 49=35   change byte 49 of the reply
  python3 fake_node.py --interface en11 --obey          also store settings and restart

Answers the search (ESPP) with the reply of the known setup and a made-up MAC
address. Everything else is only shown, unless --obey is given. Then it behaves
like the model in ode_model.py, which is partly assumed. The settings are lost
when it stops. It never sends a command.
Unplug the real node first. This won't start if a real node answers.
"""
import argparse
import ipaddress
import re
import select
import socket
import sys
import time

import artnet
import odeconf
from ode_model import MAC, Ode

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


def handle(sock, port, node_reply=REPLY):
    data, addr = sock.recvfrom(2048)
    reply = answer(data, node_reply)
    print(f"{time.strftime('%H:%M:%S')} from {addr[0]} to port {port}: {describe(data)}", flush=True)
    if reply:
        # like the real node: always to port 3330, whichever port was asked
        sock.sendto(reply, (addr[0], odeconf.COMMAND_PORT))


def handle_obeying(sock, port, ode, pollers):
    """Like handle(), but the node obeys. pollers: who has sent an ArtPoll so far."""
    data, addr = sock.recvfrom(2048)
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
        sock.sendto(reply, (addr[0], reply_port))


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


def open_socket(port, interface):
    """Open a UDP port on one network port only."""
    if sys.platform == "darwin":
        return odeconf.open_socket(port, interface)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        if sys.platform == "win32":  # also gets the broadcasts of that network port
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
    a = p.parse_args(argv)
    if a.obey and a.reply:
        p.error("use either --obey or --reply")
    reply = changed_reply(a.reply)
    check_interface(a.interface)
    ports = [odeconf.POLL_PORT, odeconf.COMMAND_PORT] + [artnet.ARTNET_PORT] * a.obey
    try:
        socks = {open_socket(port, a.interface): port for port in ports}
    except OSError as e:
        sys.exit(f"Can't open UDP port {'/'.join(map(str, ports))} on {a.interface} ({e.strerror}).\n"
                 "Quit NMU and lighting software on this computer.")
    try:
        ode = Ode(own_ip(a.interface), can_move=False) if a.obey else None
        found = odeconf.discover(*list(socks)[:2])
    except OSError as e:
        sys.exit(f"Can't use {a.interface} ({e.strerror}). Is the cable connected?")
    if found:
        sys.exit("A real node answered. Unplug it first, so that NMU can't change it.")
    print("No real node found. Simulated node is ready, stop it with Ctrl-C.")
    if ode:
        print(f"It obeys commands on port {odeconf.COMMAND_PORT}. Now: {ode.summary()}", flush=True)
    else:
        print("reply bytes 45 to 49:", reply[45:50].hex(" "), flush=True)
    pollers = set()
    try:
        while True:
            # the time limit lets Ctrl-C through on Windows
            for s in select.select(list(socks), [], [], 0.5)[0]:
                try:
                    if ode:
                        handle_obeying(s, socks[s], ode, pollers)
                    else:
                        handle(s, socks[s], reply)
                except ConnectionResetError:
                    pass  # Windows: an earlier answer reached a closed port
                except OSError as e:
                    print(f"network error: {e.strerror}", flush=True)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
