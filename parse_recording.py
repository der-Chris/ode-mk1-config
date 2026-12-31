#!/usr/bin/env python3
"""Show the settings NMU sent in tcpdump recordings, and compare them.

  python3 parse_recording.py BASELINE.pcap [OTHER.pcap ...]

The first recording is the baseline. For the others, only the differences are
shown. MAC addresses are masked. Leftover memory after a short name is only
mentioned, not shown. Reads files only, never uses the network.
"""
import argparse
import struct
import sys

import odeconf

PORTS = (odeconf.POLL_PORT, odeconf.COMMAND_PORT)
MAGIC = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">",  # microseconds
         b"\x4d\x3c\xb2\xa1": "<", b"\xa1\xb2\x3c\x4d": ">"}  # nanoseconds
DIRECTIONS = {1: "output", 2: "input"}
PROTOCOLS = {0: "ESP", 1: "Art-Net"}


def udp_packets(data):
    """Yield (destination port, payload) for the ESP ports in a pcap file."""
    order = MAGIC.get(data[:4])
    if not order or len(data) < 24:
        raise ValueError("not a pcap file from tcpdump")
    if struct.unpack(order + "I", data[20:24])[0] & 0xffff != 1:
        raise ValueError("not recorded on an Ethernet port")
    pos = 24
    while pos < len(data):
        if pos + 16 > len(data):
            raise ValueError("the file is cut off")
        size, original = struct.unpack(order + "II", data[pos + 8:pos + 16])
        frame = data[pos + 16:pos + 16 + size]
        pos += 16 + size
        if len(frame) < size:
            raise ValueError("the file is cut off")
        if size < original:
            raise ValueError("a packet is cut off, record with tcpdump -s 0")
        # IPv4, not a fragment, UDP
        if (frame[12:14] != b"\x08\x00" or len(frame) < 34 or frame[23] != 17
                or struct.unpack(">H", frame[20:22])[0] & 0x3fff):
            continue
        udp = frame[14 + (frame[14] & 15) * 4:]
        if len(udp) < 8:
            continue
        _, port, length = struct.unpack(">HHH", udp[:6])
        if port in PORTS:
            yield port, udp[8:length]


def label(names, value):
    return names.get(value, f"unknown ({value:02x})")


def parse_config(d):
    """The fields of an ESCP packet, or None if it doesn't have the known form."""
    if len(d) != 42 or d[:4] != b"ESCP" or d[16:18] != b"\x00\x18":
        return None
    name = d[19:39].partition(b"\0")[0]
    rest = d[19:37].partition(b"\0")[2]  # bytes 37 and 38 are shown separately
    return {
        "device type": d[4:6].hex(),
        "ip": ".".join(map(str, d[6:10])),
        "mac": odeconf.masked_mac(d[10:16]),
        "options": f"{d[18]:02x}",
        "name": ascii(name.decode("latin-1")),
        "after the name": "leftover memory" if any(rest) else "zeros",
        "unknown bytes": d[37:39].hex(" "),
        "direction": label(DIRECTIONS, d[39]),
        "protocol": label(PROTOCOLS, d[40]),
        "subnet": str(d[41] >> 4),
        "universe": str(d[41] & 15),
    }


def read_recording(path):
    """Return (settings, list of (command, port, count)) for one recording."""
    with open(path, "rb") as f:
        data = f.read()
    configs, commands = [], {}
    for port, d in udp_packets(data):
        kind = d[:4]
        if kind in (b"ESCP", b"ESZZ"):
            key = kind.decode("ascii"), port
            commands[key] = commands.get(key, 0) + 1
        if kind == b"ESCP" and d not in configs:
            configs.append(d)
    if not configs:
        raise ValueError("no settings (ESCP) in it")
    if len(configs) > 1:
        raise ValueError("more than one set of settings in it, record each save separately")
    fields = parse_config(configs[0])
    if not fields:
        raise ValueError(f"unknown form of ESCP, {len(configs[0])} bytes")
    return fields, [(kind, port, n) for (kind, port), n in sorted(commands.items())]


def main(argv=None):
    p = argparse.ArgumentParser(description="Show and compare the settings NMU sent")
    p.add_argument("files", nargs="+", metavar="FILE", help="recordings; the first is the baseline")
    a = p.parse_args(argv)
    baseline, failed = None, False
    for path in a.files:
        print(f"== {path}")
        try:
            fields, commands = read_recording(path)
        except (OSError, ValueError) as e:
            print(f"   can't use it: {e}")
            if baseline is None:
                sys.exit("The baseline can't be used, so there's nothing to compare with.")
            failed = True
            continue
        print("   sent:", ", ".join(f"{n}x {kind} to port {port}" for kind, port, n in commands))
        if baseline is None:
            baseline = fields
            for name, value in fields.items():
                print(f"   {name}: {value}")
            continue
        changes = [n for n in fields if fields[n] != baseline[n]]
        for name in changes:
            print(f"   {name}: {baseline[name]} -> {fields[name]}")
        if not changes:
            print("   same as the baseline")
    if failed:
        sys.exit("Not all recordings could be used.")


if __name__ == "__main__":
    main()
