"""Tests for the simulated node. Run with: python3 -m unittest discover tests"""
import argparse
import contextlib
import io
import os
import pathlib
import socket
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import artnet  # noqa: E402
import fake_node  # noqa: E402
import odeconf  # noqa: E402
from ode_model import SILENCE, Ode  # noqa: E402

CONFIG = odeconf.config_packet(b"\x00\x0b", "2.0.0.2", fake_node.MAC)


OWN_IP = "2.0.0.3"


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


def start(platform="darwin", found=None, args=(), interface="en11"):
    opened = []
    if "--obey" in args and "--state" not in args:
        with tempfile.TemporaryDirectory() as d:
            return start(platform, found, [*args, "--state", os.path.join(d, "state.json")], interface)
    with mock.patch.object(fake_node.sys, "platform", platform), \
            mock.patch.multiple(fake_node, own_ip=mock.Mock(side_effect=[OWN_IP]),
                                open_socket=lambda *a: opened.append(a) or mock.Mock()), \
            mock.patch.object(odeconf, "discover", lambda *a: found or {}), \
            mock.patch.object(fake_node.select, "select", side_effect=KeyboardInterrupt), \
            contextlib.redirect_stdout(io.StringIO()) as out:
        try:
            fake_node.main(["--interface", interface, *args])
        except SystemExit as e:
            return out.getvalue(), str(e.code)
    start.ports = [a[0] for a in opened if len(a) == 2]
    start.answers = [(a[0], a[2]) for a in opened if len(a) == 3]
    return out.getvalue(), None


class FakeNodeTest(unittest.TestCase):
    def test_reply_looks_like_the_known_setup(self):
        self.assertEqual(len(fake_node.REPLY), 83)
        self.assertTrue(odeconf.is_known_setup(fake_node.REPLY))

    def test_search_is_answered_on_port_3330(self):
        for port in (3333, 3330):
            sent, _ = handle(b"ESPP\x01", port)
            self.assertEqual(sent, [(fake_node.REPLY, (odeconf.BROADCAST, 3330))])

    def test_nothing_else_is_answered(self):
        for data in (b"ESPP\x00", b"ESPP\x02", b"ESPP", b"", CONFIG, b"ESZZ" + fake_node.MAC,
                     fake_node.REPLY, b"\xff\x00\x01\x02\x03"):
            with self.subTest(data):
                self.assertEqual(handle(data)[0], [])

    def test_own_broadcast_is_not_shown(self):
        self.assertEqual(handle(fake_node.REPLY, 3330), ([], ""))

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
        self.assertEqual(s.sent, [(reply, (odeconf.BROADCAST, 3330))])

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

    def test_obey_without_a_cable(self):
        with mock.patch.object(sys.modules[__name__], "OWN_IP", OSError(51, "Network is unreachable")):
            self.assertIn("Is the cable connected?", start(args=["--obey"])[1])

    def test_obey_and_reply_exclude_each_other(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(start(args=["--obey", "--reply", "49=35"])[1], "2")

    def test_settings_are_remembered(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "state.json")
            args = ["--obey", "--state", path]
            start(args=args)
            ode = Ode("2.0.0.5")
            ode.universe = 5
            fake_node.save_state(path, ode)
            self.assertIn("universe 5", start(args=args)[0])
            self.assertEqual(start.answers, [(3330, "2.0.0.5"), (6454, "2.0.0.5")])
            self.assertIn("universe 0", start(args=[*args, "--reset"])[0])
            self.assertEqual(start.answers, [(3330, "2.0.0.3"), (6454, "2.0.0.3")])
            self.assertIn("universe 0", start(args=args)[0])
            self.assertEqual(os.listdir(d), ["state.json"])

    def test_damaged_file_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "state.json")
            for text in ("", "{", "{}", "[1]", "\x00"):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                self.assertIn("--reset", start(args=["--obey", "--state", path])[1])
                with open(path, encoding="utf-8") as f:
                    self.assertEqual(f.read(), text)

    def test_other_systems(self):
        self.assertIn("ready", start("linux", interface="eth0")[0])
        self.assertIn("ready", start("win32", interface="2.0.0.3")[0])
        self.assertIn("works only on", start("freebsd14")[1])

    def test_never_listens_on_all_network_ports(self):
        for platform, interface in (("darwin", ""), ("linux", ""), ("win32", ""), ("win32", "0.0.0.0"),
                                    ("win32", "Ethernet")):
            with self.subTest(platform=platform, interface=interface):
                out, code = start(platform, interface=interface)
                self.assertNotIn("ready", out)
                self.assertTrue(code)


class OpenSocketTest(unittest.TestCase):
    def calls(self, platform, interface, error=None):
        with mock.patch.object(fake_node.sys, "platform", platform), \
                mock.patch.object(fake_node.socket, "SO_BINDTODEVICE", 25, create=True), \
                mock.patch.object(fake_node.socket, "socket") as s:
            s.return_value.setsockopt.side_effect = error
            try:
                fake_node.open_socket(3333, interface)
            except OSError:
                return s.return_value, True
            return s.return_value, False

    def test_macos_binds_to_the_interface_first(self):
        with mock.patch.object(fake_node.socket, "if_nametoindex", lambda name: 7, create=True):
            s, _ = self.calls("darwin", "en11")
        self.assertEqual(s.setsockopt.call_args[0], (socket.IPPROTO_IP, 25, 7))
        self.assertEqual([c[0] for c in s.method_calls], ["setsockopt"] * 3 + ["bind"])

    def test_windows_binds_to_the_address(self):
        s, _ = self.calls("win32", "2.0.0.3")
        s.bind.assert_called_once_with(("2.0.0.3", 3333))

    def test_linux_binds_to_the_device_first(self):
        s, _ = self.calls("linux", "eth0")
        names = [c[0] for c in s.method_calls]
        self.assertEqual(s.setsockopt.call_args[0], (socket.SOL_SOCKET, 25, b"eth0"))
        self.assertEqual(names, ["setsockopt", "setsockopt", "bind"])

    def test_not_bound_if_it_cannot_be_limited(self):
        s, failed = self.calls("linux", "eth0", PermissionError(1, "Operation not permitted"))
        self.assertTrue(failed)
        s.bind.assert_not_called()
        s.close.assert_called_once_with()


class AddressTest(unittest.TestCase):
    def setUp(self):
        self.mine, self.address = {"2.0.0.3"}, fake_node.Address("en11")

    def update(self, ip):
        def open_socket(port, interface, address):
            if address not in self.mine:
                raise OSError(49, "Can't assign requested address")
            return mock.Mock()

        out = io.StringIO()
        with mock.patch.object(fake_node, "open_socket", open_socket), contextlib.redirect_stdout(out):
            self.address.update(ip)
        return out.getvalue()

    def test_moves_once_the_computer_has_the_address(self):
        self.assertIn("answers from 2.0.0.3", self.update("2.0.0.3"))
        old = list(self.address.socks.values())
        self.assertEqual(self.update("2.0.0.3"), "")
        self.assertIn("sudo ifconfig en11 alias 2.0.0.5 255.255.255.255", self.update("2.0.0.5"))
        for s in old:
            s.close.assert_called_once_with()
        self.assertEqual((self.update("2.0.0.5"), self.address.socks), ("", {}))
        self.mine.add("2.0.0.5")
        self.assertIn("answers from 2.0.0.5", self.update("2.0.0.5"))
        self.assertEqual(sorted(self.address.socks), [3330, 6454])

    def test_never_answers_from_an_unusable_address(self):
        for ip in ("0.0.0.0", "127.0.0.1", "224.0.0.1", "255.255.255.255"):
            self.mine.add(ip)
            self.assertNotIn("answers from", self.update(ip))
            self.assertEqual(self.address.socks, {})

    def test_replies_come_from_the_nodes_address(self):
        for socks in ({}, {3330: mock.Mock()}):
            self.address.socks, s = socks, Socket(b"ESPP\x01")
            with contextlib.redirect_stdout(io.StringIO()):
                fake_node.handle_obeying(s, 3333, Ode("2.0.0.5"), set(), self.address)
            self.assertEqual(s.sent, [])
        socks[3330].sendto.assert_called_once_with(Ode("2.0.0.5").search_reply(), (odeconf.BROADCAST, 3330))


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
        self.assertEqual((reply[47:50].hex(" "), addr), ("01 01 35", (odeconf.BROADCAST, 3330)))

    def test_own_broadcast_is_not_shown(self):
        self.ode.universe = 5
        self.assertEqual(self.send(self.ode.search_reply(), 3330), ([], ""))

    def test_artpoll_is_answered_but_shown_once(self):
        sent, out = self.send(artnet.ARTPOLL, 6454)
        self.assertEqual(sent[0][1], ("2.0.0.10", 6454))
        self.assertIn("ArtPoll", out)
        sent, out = self.send(artnet.ARTPOLL, 6454)
        self.assertEqual((len(sent), out), (1, ""))


if __name__ == "__main__":
    unittest.main()
