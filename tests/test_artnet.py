"""Tests for the Art-Net packets. Run with: python3 -m unittest discover tests"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import artnet  # noqa: E402

MAC = bytes.fromhex("0050c2000001")  # made up


def reply(name=b"Open DMX Ethernet", subnet=0, universe=0, is_input=False):
    return artnet.poll_reply("2.0.0.2", MAC, name, subnet, universe, is_input)


class ArtNetTest(unittest.TestCase):
    def test_reply_matches_the_real_node(self):
        # Observed with check_node.py, except the input universe: the real node, set to
        # output, had 55 in that unused field.
        self.assertEqual(artnet.artnet_state(reply()), [
            "art-net firmware: 01 06",
            "art-net subnet bytes: 00 00",
            "art-net short name: 'Open DMX Ethernet'",
            "art-net long name: 'Open DMX Ethernet'",
            "art-net ports: 00 01",
            "art-net port types: 80 00 00 00",
            "art-net input universes: 00 00 00 00",
            "art-net output universes: 00 00 00 00",
        ])

    def test_settings_are_read_back(self):
        state = artnet.artnet_state(reply(b"ODE", 3, 5, True))
        for line in ("art-net subnet bytes: 00 03", "art-net short name: 'ODE'",
                     "art-net port types: 40 00 00 00", "art-net input universes: 05 00 00 00",
                     "art-net output universes: 00 00 00 00"):
            self.assertIn(line, state)

    def test_fixed_places(self):
        d = reply()
        self.assertEqual((len(d), d[10:14], d[14:16], d[201:207]),
                         (239, bytes([2, 0, 0, 2]), b"\x36\x19", MAC))

    def test_long_names_stay_in_their_fields(self):
        d = reply(b"x" * 100)
        self.assertEqual((len(d), d[43], d[107], d[173]), (239, 0, 0, 1))

    def test_poll_is_recognized(self):
        self.assertTrue(artnet.is_poll(artnet.ARTPOLL))
        self.assertTrue(artnet.is_poll(artnet.ARTPOLL + b"\0\0"))  # newer programs send more
        for d in (b"", artnet.ARTPOLL[:-1], reply(), b"ESPP\x01"):
            self.assertFalse(artnet.is_poll(d))


if __name__ == "__main__":
    unittest.main()
