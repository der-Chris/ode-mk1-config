"""Tests for the simulated node. Run with: python3 -m unittest discover tests"""
import argparse
import contextlib
import io
import ipaddress
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import artnet  # noqa: E402
import fake_node  # noqa: E402
import odeconf  # noqa: E402
from ode_model import SILENCE, Ode  # noqa: E402

CONFIG = odeconf.config_packet(b"\x00\x0b", "2.0.0.2", fake_node.MAC)


class Socket:
    def __init__(self, data):
        self.data, self.sent = data, []

    def recvfrom(self, size):
        return self.data, ("2.0.0.10", 50000)

    def sendto(self, data, addr):
        self.sent.append((data, addr))


def handle(data, port=3333):
    s, out = Socket(data), io.StringIO()
    with contextlib.redirect_stdout(out):
        fake_node.handle(s, port)
    return s.sent, out.getvalue()


def start(platform="darwin", found=None, args=()):
    opened = []
    with mock.patch.object(fake_node.sys, "platform", platform), \
            mock.patch.multiple(odeconf, open_socket=lambda *a: opened.append(a) or object(),
                                local_networks=lambda i: [ipaddress.IPv4Interface("2.0.0.3/8")],
                                discover=lambda *a: found or {}), \
            mock.patch.object(fake_node.select, "select", side_effect=KeyboardInterrupt), \
            contextlib.redirect_stdout(io.StringIO()) as out:
        try:
            fake_node.main(["--interface", "en11", *args])
        except SystemExit as e:
            return out.getvalue(), str(e.code)
    start.ports = [port for port, _ in opened]
    return out.getvalue(), None


class FakeNodeTest(unittest.TestCase):
    def test_reply_looks_like_the_known_setup(self):
        self.assertEqual(len(fake_node.REPLY), 83)
        self.assertTrue(odeconf.is_known_setup(fake_node.REPLY))

    def test_search_is_answered_on_port_3330(self):
        for port in (3333, 3330):
            sent, _ = handle(b"ESPP\x01", port)
            self.assertEqual(sent, [(fake_node.REPLY, ("2.0.0.10", 3330))])

    def test_nothing_else_is_answered(self):
        for data in (b"ESPP\x00", b"ESPP\x02", b"ESPP", b"", CONFIG, b"ESZZ" + fake_node.MAC,
                     fake_node.REPLY, b"\xff\x00\x01\x02\x03"):
            with self.subTest(data):
                self.assertEqual(handle(data)[0], [])

    def test_commands_are_shown_completely(self):
        _, out = handle(CONFIG, 3330)
        self.assertIn("from 2.0.0.10 to port 3330: ESCP, 42 bytes: " + CONFIG.hex(" "), out)
        self.assertIn("new address 2.0.0.2, last six bytes 00 00 01 01 01 00", out)
        self.assertIn("same settings as the known packet", out)

    def test_other_settings_are_pointed_out(self):
        for data in (CONFIG[:-1] + b"\x05", CONFIG + b"\x00", CONFIG[:20]):
            with self.subTest(data):
                self.assertIn("DIFFERENT", handle(data)[1])

    def test_refuses_to_run_beside_a_real_node(self):
        out, code = start(found={b"mac": ("2.0.0.2", b"")})
        self.assertIn("Unplug it", code)
        self.assertNotIn("ready", out)

    def test_starts_and_stops(self):
        out, code = start()
        self.assertIn("ready", out)
        self.assertIsNone(code)

    def test_changed_reply(self):
        reply = fake_node.changed_reply([fake_node.reply_byte("49=35"), fake_node.reply_byte("48=00")])
        self.assertEqual(reply[45:50].hex(" "), "00 00 01 00 35")
        self.assertEqual((reply[:45], reply[50:]), (fake_node.REPLY[:45], fake_node.REPLY[50:]))
        s = Socket(b"ESPP\x01")
        with contextlib.redirect_stdout(io.StringIO()):
            fake_node.handle(s, 3333, reply)
        self.assertEqual(s.sent, [(reply, ("2.0.0.10", 3330))])

    def test_reply_option(self):
        self.assertIn("45 to 49: 00 00 01 01 00", start()[0])
        self.assertIn("45 to 49: 00 00 02 01 35", start(args=["--reply", "47=02", "--reply", "49=35"])[0])

    def test_other_reply_bytes_are_refused(self):
        for text in ("44=00", "4=01", "83=00", "49", "49=5", "49=0x5", "49=123", "-49=00", ""):
            with self.subTest(text), self.assertRaises(argparse.ArgumentTypeError):
                fake_node.reply_byte(text)

    def test_only_obey_opens_the_artnet_port(self):
        self.assertIn("reply bytes", start()[0])
        self.assertEqual(start.ports, [3333, 3330])
        self.assertIn("output, Art-Net, subnet 0, universe 0", start(args=["--obey"])[0])
        self.assertEqual(start.ports, [3333, 3330, 6454])

    def test_obey_beside_a_real_node(self):
        self.assertIn("Unplug it", start(found={b"mac": ("2.0.0.2", b"")}, args=["--obey"])[1])

    def test_obey_and_reply_exclude_each_other(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(start(args=["--obey", "--reply", "49=35"])[1], "2")

    def test_needs_macos(self):
        self.assertIn("only works on macOS", start(platform="linux")[1])


class ObeyTest(unittest.TestCase):
    def setUp(self):
        self.ode, self.pollers, self.now = Ode("2.0.0.3", can_move=False), set(), 100.0

    def send(self, data, port):
        s, out = Socket(data), io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(fake_node.time, "monotonic", lambda: self.now):
            fake_node.handle_obeying(s, port, self.ode, self.pollers)
        return s.sent, out.getvalue()

    def test_save_like_nmu(self):
        # NMU 1.93 broadcasts ESCP to 3330 and twice to 3333
        data = CONFIG[:6] + bytes([2, 0, 0, 3]) + CONFIG[10:-1] + b"\x35"
        sent, out = self.send(data, 3330)
        self.assertEqual(sent, [])
        self.assertIn("subnet 3, universe 5", out)
        self.assertIn("ignored", self.send(data, 3333)[1])
        self.assertEqual(self.send(b"ESPP\x01", 3333)[0], [])  # restarting
        self.now += SILENCE
        (reply, addr), = self.send(b"ESPP\x01", 3333)[0]
        self.assertEqual((reply[47:50].hex(" "), addr), ("01 01 35", ("2.0.0.10", 3330)))

    def test_artpoll_is_answered_but_shown_once(self):
        sent, out = self.send(artnet.ARTPOLL, 6454)
        self.assertEqual(sent[0][1], ("2.0.0.10", 6454))
        self.assertIn("ArtPoll", out)
        sent, out = self.send(artnet.ARTPOLL, 6454)
        self.assertEqual((len(sent), out), (1, ""))


if __name__ == "__main__":
    unittest.main()
