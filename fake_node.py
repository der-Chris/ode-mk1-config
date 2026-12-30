#!/usr/bin/env python3
"""Pretend to be an ODE Mk1, to see what NMU sends without a real node.

  python3 fake_node.py --interface en11

Answers the search (ESPP) with the reply of the known setup and a made-up MAC
address. Everything else is only shown: it never obeys or sends a command.
Unplug the real node first. This won't start if a real node answers.
"""
import argparse
import ipaddress
import select
import sys
import time

import odeconf

MAC = bytes.fromhex("0050c2000001")  # made up
REPLY = (b"ESPR" + MAC + odeconf.KNOWN_TYPE + bytes([odeconf.KNOWN_FIRMWARE, 0])
         + b"Open DMX \xa0" + b"\x01\x00\x00" + odeconf.KNOWN_REPLY)


def answer(data):
    """The node answers only search type 1."""
    return REPLY if data[:5] == b"ESPP\x01" else None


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


def handle(sock, port):
    data, addr = sock.recvfrom(2048)
    reply = answer(data)
    print(f"{time.strftime('%H:%M:%S')} from {addr[0]} to port {port}: {describe(data)}", flush=True)
    if reply:
        # like the real node: always to port 3330, whichever port was asked
        sock.sendto(reply, (addr[0], odeconf.COMMAND_PORT))


def main(argv=None):
    p = argparse.ArgumentParser(description="Simulated ODE Mk1 that shows what NMU sends")
    p.add_argument("--interface", metavar="NAME", required=True,
                   help="network port that leads to the computer with NMU, e.g. en11")
    a = p.parse_args(argv)
    if sys.platform != "darwin":
        sys.exit("This only works on macOS: elsewhere it can't be limited to one network port.")
    ports = (odeconf.POLL_PORT, odeconf.COMMAND_PORT)
    try:
        socks = {odeconf.open_socket(port, a.interface): port for port in ports}
    except OSError as e:
        sys.exit(f"Can't open UDP port 3330/3333 on {a.interface} ({e.strerror}).")
    try:
        found = odeconf.discover(*socks)
    except OSError as e:
        sys.exit(f"Can't use {a.interface} ({e.strerror}). Is the cable connected?")
    if found:
        sys.exit("A real node answered. Unplug it first, so that NMU can't change it.")
    print("No real node found. Simulated node is ready, stop it with Ctrl-C.", flush=True)
    try:
        while True:
            for s in select.select(list(socks), [], [])[0]:
                try:
                    handle(s, socks[s])
                except OSError as e:
                    print(f"network error: {e.strerror}", flush=True)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
