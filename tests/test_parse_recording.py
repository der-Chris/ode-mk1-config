"""Tests with made-up recordings. Run with: python3 -m unittest discover tests"""
import contextlib
import io
import os
import pathlib
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import odeconf  # noqa: E402
import parse_recording as pr  # noqa: E402

MAC = bytes.fromhex("0050c2000001")  # made up


def config(name=b"Open DMX Ethernet\0", last=b"\x3f\x00\x01\x01\x00", ip=(2, 0, 0, 3)):
    return b"ESCP\x00\x0b" + bytes(ip) + MAC + b"\x00\x18\x01" + name + last


def frame(payload, port=3330, proto=17, fragment=0):
    udp = struct.pack(">HHHH", 3330, port, 8 + len(payload), 0) + payload
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 1, fragment, 64, proto, 0,
                     bytes([2, 0, 0, 10]), b"\xff" * 4)
    return b"\xff" * 6 + b"\x02\0\0\0\0\x01" + b"\x08\x00" + ip + udp


def pcap(*frames, order="<", magic=0xa1b2c3d4, link=1, cut=0):
    out = struct.pack(order + "IHHiIII", magic, 2, 4, 0, 0, 65535, link)
    for f in frames:
        out += struct.pack(order + "IIII", 1, 0, len(f), len(f) + cut) + f
    return out


class ParseTest(unittest.TestCase):
    def test_settings(self):
        cases = {
            b"\x3f\x00\x01\x01\x00": ("output", "Art-Net", "0", "0"),
            b"\x3f\x00\x01\x01\x05": ("output", "Art-Net", "0", "5"),
            b"\x3f\x00\x01\x01\x30": ("output", "Art-Net", "3", "0"),
            b"\x3f\x00\x01\x00\x00": ("output", "ESP", "0", "0"),
            b"\x3f\x00\x02\x01\x00": ("input", "Art-Net", "0", "0"),
            b"\x3f\x00\x07\x09\x00": ("unknown (07)", "unknown (09)", "0", "0"),
        }
        for last, expected in cases.items():
            with self.subTest(last.hex(" ")):
                f = pr.parse_config(config(last=last))
                self.assertEqual((f["direction"], f["protocol"], f["subnet"], f["universe"]), expected)
                self.assertEqual(f["unknown bytes"], "3f 00")

    def test_packet_of_the_tool_itself(self):
        f = pr.parse_config(odeconf.config_packet(b"\x00\x0b", "2.0.0.2", MAC))
        self.assertEqual((f["ip"], f["name"], f["unknown bytes"], f["direction"], f["protocol"]),
                         ("2.0.0.2", "'Open DMX Ethernet'", "00 01", "output", "Art-Net"))

    def test_longest_name(self):
        settings = odeconf.KNOWN_SETTINGS._replace(name=b"x" * 19)
        f = pr.parse_config(odeconf.config_packet(b"\x00\x0b", "2.0.0.2", MAC, settings))
        self.assertEqual((f["name"], f["direction"]), (repr("x" * 19), "output"))

    def test_short_name_hides_leftover_memory(self):
        f = pr.parse_config(config(name=b"ODE\0secret-memory!"))
        self.assertEqual((f["name"], f["after the name"]), ("'ODE'", "leftover memory"))
        self.assertNotIn("secret", str(f))
        self.assertEqual(pr.parse_config(config())["after the name"], "zeros")

    def test_other_forms_are_not_guessed(self):
        for d in (b"", b"ESCP", config()[:-1], config() + b"\0", b"ESNC" + config()[4:],
                  config().replace(b"\x00\x18", b"\x00\x19")):
            self.assertIsNone(pr.parse_config(d))

    def test_file_formats(self):
        for order in "<>":
            for magic in (0xa1b2c3d4, 0xa1b23c4d):
                data = pcap(frame(b"ESPP\1", 3333), order=order, magic=magic)
                self.assertEqual(list(pr.udp_packets(data)), [(3333, b"ESPP\1")])

    def test_other_traffic_is_skipped(self):
        data = pcap(frame(config(), port=5353), frame(config(), proto=6), frame(config(), fragment=1),
                    b"\xff" * 20, frame(config()))
        self.assertEqual(list(pr.udp_packets(data)), [(3330, config())])

    def test_damaged_files(self):
        good = pcap(frame(config()))
        for data in (b"", b"\x0a\x0d\x0d\x0a" + bytes(40), good[:-5], good + b"\0" * 5,
                     pcap(frame(config()), cut=10), pcap(frame(config()), link=113)):
            with self.assertRaises(ValueError):
                list(pr.udp_packets(data))


class ToolTest(unittest.TestCase):
    def run_tool(self, *recordings):
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i, data in enumerate(recordings):
                paths.append(os.path.join(d, f"{i}.pcap"))
                with open(paths[-1], "wb") as f:
                    f.write(data)
            out, code = io.StringIO(), None
            with contextlib.redirect_stdout(out):
                try:
                    pr.main(paths)
                except SystemExit as e:
                    code = e.code
        return out.getvalue(), code

    def test_only_differences_are_shown(self):
        base = pcap(frame(config()), frame(config(), 3333), frame(b"ESZZ" + MAC))
        out, code = self.run_tool(base, pcap(frame(config(last=b"\x3f\0\1\1\x05"))), base)
        self.assertIsNone(code)
        self.assertIn("1x ESCP to port 3330, 1x ESCP to port 3333, 1x ESZZ to port 3330", out)
        second, third = out.split("== ")[2:]
        self.assertIn("universe: 0 -> 5", second)
        self.assertNotIn("subnet", second)
        self.assertIn("same as the baseline", third)

    def test_mac_is_masked(self):
        out, _ = self.run_tool(pcap(frame(config())))
        self.assertIn("00:50:c2:xx:xx:xx", out)
        self.assertNotIn(MAC.hex(":"), out)

    def test_unusable_recordings(self):
        good, two = pcap(frame(config())), pcap(frame(config()), frame(config(last=b"\x3f\0\1\1\1")))
        for bad in (pcap(), pcap(frame(b"ESPP\1")), two, pcap(frame(config() + b"\0"))):
            out, code = self.run_tool(good, bad)
            self.assertIn("can't use it", out)
            self.assertIn("Not all", str(code))
            self.assertIn("baseline can't be used", str(self.run_tool(bad, good)[1]))


if __name__ == "__main__":
    unittest.main()
