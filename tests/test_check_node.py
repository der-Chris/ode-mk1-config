"""Tests against made-up replies. Run with: python3 -m unittest discover tests"""
import contextlib
import io
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import check_node  # noqa: E402
import odeconf  # noqa: E402

MAC = bytes.fromhex("0050c2000001")  # made up
IP = "2.0.0.2"


def search_reply(last=0x80, settings=odeconf.KNOWN_REPLY):
    return (b"ESPR" + MAC + b"\x00\x0b\x16\x00" + b"Open DMX " + bytes([last])
            + b"\x01\x00\x00" + settings)


def art_reply(universe=0, subnet=0, port_type=0x80, name=b"Open DMX"):
    d = bytearray(239)
    d[:10] = b"Art-Net\0\x00\x21"
    d[16:18] = b"\x01\x06"
    d[19] = subnet
    d[26:44] = name.ljust(18, b"\0")
    d[44:61] = b"Open DMX Ethernet"
    d[70:76] = MAC  # leftover memory after the long name
    d[173], d[174], d[190] = 1, port_type, universe
    return bytes(d)


class Socket:
    """Answers ArtPoll with the given (packet, sender) pairs."""

    def __init__(self, answers, sent):
        self.answers, self.sent, self.queue = answers, sent, []

    def sendto(self, data, addr):
        self.sent.append((data, addr))
        if data == check_node.ARTPOLL:
            self.queue = list(self.answers)

    def settimeout(self, seconds):
        pass

    def recvfrom(self, size):
        if not self.queue:
            raise OSError("timed out")
        return self.queue.pop(0)

    def close(self):
        pass


def run(*args, reply=None, art=None, nodes=1, ip=IP, answers=None):
    sent = []
    answers = [(art or art_reply(), (ip, 6454))] if answers is None else answers
    found = {bytes([i]): (ip, reply or search_reply()) for i in range(nodes)}
    out, code = io.StringIO(), None
    with mock.patch.multiple(odeconf, open_socket=lambda *a: Socket(answers, sent),
                             discover=lambda tx, rx: found, find_interface=lambda ip: None), \
            contextlib.redirect_stdout(out):
        try:
            check_node.main(list(args))
        except SystemExit as e:
            code = e.code
    return out.getvalue(), code, sent


class CheckTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.file = os.path.join(d.name, "baseline.txt")
        self.saved = run("--save", self.file)

    def test_same(self):
        out, code, _ = run("--compare", self.file)
        self.assertIn("SAME", out)
        self.assertIsNone(code)

    def test_varying_name_byte_is_ignored(self):
        self.assertIsNone(run("--compare", self.file, reply=search_reply(last=0xc0))[1])

    def test_changes_are_reported(self):
        for name, change in {
            "ip": {"ip": "2.0.0.9"},
            "universe": {"art": art_reply(universe=1)},
            "subnet": {"art": art_reply(subnet=1)},
            "direction": {"art": art_reply(port_type=0x40)},
            "name": {"art": art_reply(name=b"Other")},
            "search reply": {"reply": search_reply(settings=odeconf.KNOWN_REPLY[:-1] + b"\1")},
        }.items():
            with self.subTest(name):
                out, code, _ = run("--compare", self.file, **change)
                self.assertIn("CHANGED", str(code))
                self.assertIn("before:", out)

    def test_only_questions_are_sent(self):
        self.assertEqual(self.saved[2], [(check_node.ARTPOLL, (IP, 6454))])

    def test_mac_is_hidden(self):
        with open(self.file, encoding="ascii") as f:
            for content in (self.saved[0], f.read()):
                self.assertNotIn(MAC.hex(" "), content)
                self.assertNotIn(MAC.hex(), content)
                self.assertNotIn(ascii(MAC.decode("latin-1"))[1:-1], content)
                self.assertIn("00 50 c2 xx xx xx", content)

    def test_baseline_is_never_overwritten(self):
        _, code, _ = run("--save", self.file, art=art_reply(universe=1))
        self.assertIn("Can't save", str(code))
        self.assertIsNone(run("--compare", self.file)[1])

    def test_missing_baseline(self):
        self.assertIn("Can't read", str(run("--compare", self.file + "x")[1]))

    def test_incomplete_check_is_not_a_pass(self):
        for name, setup in {
            "no node": {"nodes": 0},
            "two nodes": {"nodes": 2},
            "no art-net reply": {"answers": []},
            "reply from elsewhere": {"answers": [(art_reply(), ("2.0.0.7", 6454))]},
            "short reply": {"answers": [(art_reply()[:100], (IP, 6454))]},
        }.items():
            with self.subTest(name):
                out, code, _ = run("--compare", self.file, **setup)
                self.assertIn("Nothing checked", str(code))
                self.assertNotIn("SAME", out)


if __name__ == "__main__":
    unittest.main()
