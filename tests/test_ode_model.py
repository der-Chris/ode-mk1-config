"""Tests for the model of the node. Run with: python3 -m unittest discover tests"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import artnet  # noqa: E402
import odeconf  # noqa: E402
from ode_model import MAC, SILENCE, Ode  # noqa: E402

NAME = b"Open DMX Ethernet\0"


def config(last="3f 00 01 01 00", name=NAME, ip=(2, 0, 0, 3), mac=MAC):
    """ESCP as recorded from NMU 1.93, with a made-up MAC address."""
    return b"ESCP\x00\x0b" + bytes(ip) + mac + b"\x00\x18\x01" + name + bytes.fromhex(last)


class ModelTest(unittest.TestCase):
    def setUp(self):
        self.ode = Ode("2.0.0.3")

    def search(self, now, port=3333):
        return self.ode.receive(b"ESPP\x01", port, now)[0]

    def test_starts_as_the_known_setup(self):
        self.assertTrue(odeconf.is_known_setup(self.search(0)))

    def test_search(self):
        for port in (3333, 3330):
            self.assertEqual(self.ode.receive(b"ESPP\x01", port, 0)[1], 3330)
        for data in (b"ESPP\x00", b"ESPP\x02", b"ESPP", b"", b"other"):
            self.assertEqual(self.ode.receive(data, 3330, 0), (None, None, None))

    def test_recorded_settings_show_up_in_the_reply(self):
        for last, reply in {"3f 00 01 01 00": "01 01 00", "3f 00 01 01 01": "01 01 01",
                            "3f 00 01 01 05": "01 01 05", "3f 00 01 01 30": "01 01 30",
                            "3f 00 01 00 00": "01 00 00", "3f 00 02 01 00": "02 01 00",
                            "00 01 01 01 00": "01 01 00"}.items():
            with self.subTest(last):
                ode = self.ode = Ode("2.0.0.3")
                self.assertIsNone(ode.receive(config(last), 3330, 0)[0])
                self.assertEqual(self.search(SILENCE)[47:50].hex(" "), reply)

    def test_short_name_drops_leftover_memory(self):
        self.ode.receive(config(name=b"ODE\0leftover-memor"), 3330, 0)
        self.assertEqual(self.search(SILENCE)[27:45], b"ODE".ljust(18, b"\0"))
        self.assertEqual(len(self.search(SILENCE)), 83)

    def test_short_name_follows_the_name(self):
        # as observed on the real node, except for the last byte, which varies
        self.assertEqual(self.search(0)[14:23], b"Open DMX ")
        self.ode.receive(config(name=b"ODE Test".ljust(18, b"\0")), 3330, 0)
        self.assertEqual(self.search(SILENCE)[14:23], b"ODE Test\0")

    def test_longest_name(self):
        self.ode.receive(config("78 00 01 01 00", name=b"x" * 18), 3330, 0)
        self.assertEqual(self.search(SILENCE)[27:47], b"x" * 19 + b"\0")
        self.ode.load(self.ode.settings())

    def test_new_address(self):
        self.ode.receive(config(ip=(2, 0, 0, 9)), 3330, 0)
        self.assertEqual(self.ode.ip, "2.0.0.9")
        fixed = Ode("2.0.0.3", can_move=False)
        note = fixed.receive(config("3f 00 01 01 05", ip=(2, 0, 0, 9)), 3330, 0)[2]
        self.assertIn("can't move to 2.0.0.9", note)
        self.assertEqual((fixed.ip, fixed.universe), ("2.0.0.3", 5))

    def test_silent_while_restarting(self):
        self.ode.receive(b"ESZZ" + MAC, 3330, 100)
        self.assertIsNone(self.search(100 + SILENCE - 0.1))
        self.assertIsNone(self.ode.receive(artnet.ARTPOLL, 6454, 101)[0])
        self.ode.receive(config("3f 00 01 01 05"), 3330, 101)
        self.assertTrue(odeconf.is_known_setup(self.search(100 + SILENCE)))

    def test_wrong_port_changes_nothing(self):
        for data in (config("3f 00 01 01 05"), b"ESZZ" + MAC):
            self.assertIn("only on port 3330", self.ode.receive(data, 3333, 0)[2])
        self.assertEqual(self.ode.restarts, 0)
        self.assertTrue(odeconf.is_known_setup(self.search(0)))

    def test_unknown_commands_change_nothing(self):
        other = bytes.fromhex("0050c2000001")[:5] + b"\x02"
        good = config("3f 00 01 01 05")
        for data in (good[:-1], good + b"\0", good[:5] + b"\x11" + good[6:], good[:18] + b"\0" + good[19:],
                     config(mac=other), config("3f 00 03 01 00"), config("3f 00 01 02 00"),
                     config("78 78 01 01 00", name=b"x" * 18), b"ESZZ", b"ESZZ" + other, b"ESZZ" + MAC + b"\0"):
            with self.subTest(data.hex(" ")):
                self.assertIn("ignored", self.ode.receive(data, 3330, 0)[2])
        self.assertEqual((self.ode.restarts, self.ode.stored), (0, None))

    def test_without_restarting_itself(self):
        ode = self.ode = Ode("2.0.0.3", restarts_itself=False)
        ode.receive(config("3f 00 01 01 05"), 3330, 0)
        self.assertEqual(self.search(0)[49], 0)
        ode.receive(b"ESZZ" + MAC, 3330, 0)
        self.assertEqual(self.search(SILENCE)[49], 5)

    def test_settings_survive_without_power(self):
        self.ode.receive(config("3f 00 02 00 35", name=b"ODE" + bytes(15), ip=(2, 0, 0, 5)), 3330, 0)
        new = Ode("2.0.0.3")
        new.load(self.ode.settings())
        self.assertEqual((new.ip, new.search_reply()), ("2.0.0.5", self.ode.search_reply()))
        fixed = Ode("2.0.0.3", can_move=False)
        fixed.load(self.ode.settings())
        self.assertEqual((fixed.ip, fixed.universe), ("2.0.0.3", 5))

    def test_damaged_settings_are_refused(self):
        good = self.ode.settings()
        for change in ({"universe": 16}, {"subnet": -1}, {"direction": 3}, {"protocol": "1"},
                       {"universe": True}, {"ip": "2.0.0"}, {"name": "x" * 20}, {"name": "a\0b"},
                       {"name": "\u20ac"}, {"name": None}):
            with self.subTest(change), self.assertRaises(ValueError):
                self.ode.load({**good, **change})
        for other in ({}, [], None, "text"):
            with self.subTest(other), self.assertRaises(ValueError):
                self.ode.load(other)
        self.assertEqual(self.ode.settings(), good)

    def test_artpoll_shows_the_settings(self):
        self.ode.receive(config("3f 00 02 01 35", name=b"ODE" + bytes(15)), 3330, 0)
        reply, port, _ = self.ode.receive(artnet.ARTPOLL, 6454, SILENCE)
        self.assertEqual(port, 6454)
        self.assertEqual(reply, artnet.poll_reply("2.0.0.3", MAC, b"ODE", 3, 5, True))
        self.assertEqual(self.ode.receive(b"Art-Net\0\x00\x50", 6454, SILENCE), (None, None, None))


if __name__ == "__main__":
    unittest.main()
