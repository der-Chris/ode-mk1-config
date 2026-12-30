"""Art-Net packets, as far as the tools here need them.

Based on the public Art-Net specification and on the replies of one ODE Mk1.
"""
import ipaddress

ARTNET_PORT = 6454
ARTPOLL = b"Art-Net\0" + bytes([0x00, 0x20, 0, 14, 0, 0])
REPLY_HEAD = b"Art-Net\0\x00\x21"


def text(raw):
    """Text up to the first zero byte. What follows can be leftover memory."""
    return ascii(raw.split(b"\0")[0].decode("latin-1"))


def artnet_state(data):
    """The settings in an ArtPollReply, or None if it's another packet."""
    if data[:10] != REPLY_HEAD or len(data) < 194:
        return None
    return [
        "art-net firmware: " + data[16:18].hex(" "),
        "art-net subnet bytes: " + data[18:20].hex(" "),
        "art-net short name: " + text(data[26:44]),
        "art-net long name: " + text(data[44:108]),
        "art-net ports: " + data[172:174].hex(" "),
        "art-net port types: " + data[174:178].hex(" "),
        "art-net input universes: " + data[186:190].hex(" "),
        "art-net output universes: " + data[190:194].hex(" "),
    ]


def is_poll(data):
    return data[:10] == ARTPOLL[:10] and len(data) >= len(ARTPOLL)


def poll_reply(ip, mac, name, subnet, universe, is_input):
    """An ArtPollReply like the one from an ODE Mk1 with firmware 2.2."""
    d = bytearray(239)
    d[0:10] = REPLY_HEAD
    d[10:14] = ipaddress.IPv4Address(ip).packed
    d[14:16] = ARTNET_PORT.to_bytes(2, "little")
    d[16:18] = b"\x01\x06"  # observed: the two hex digits of 0x16, firmware 2.2
    d[19] = subnet
    d[26:26 + len(name[:17])] = name[:17]
    d[44:44 + len(name[:63])] = name[:63]
    d[173] = 1  # one port
    d[174] = 0x40 if is_input else 0x80  # 40 is from the specification, not observed
    d[186 if is_input else 190] = universe
    d[201:207] = mac
    return bytes(d)
