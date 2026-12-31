"""Tests against the model of the node. Run with: python3 -m unittest discover tests"""
import contextlib
import ipaddress
import io
import pathlib
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import odeconf  # noqa: E402
from ode_model import Ode  # noqa: E402

MAC = bytes.fromhex("0050c2000001")  # made up
NETWORK = ipaddress.IPv4Interface("2.0.0.10/8")
REPLY = (b"ESPR" + MAC + b"\x00\x0b" + b"\x16" + b"\x00" + b"Open DMX \xa0"
         + b"\x01\x00\x00" + odeconf.KNOWN_REPLY)


class Clock:
    """Time only passes while the tool waits."""

    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Node:
    """The model of the node on a simulated network. reply replaces its search reply."""

    def __init__(self, reply=None, self_restart=True, unreachable=(), link_drops=False, hangs=False):
        self.ode = Ode("2.0.0.1", restarts_itself=self_restart, hangs_after_move=hangs)
        self.reply, self.unreachable, self.link_drops = reply, unreachable, link_drops
        self.clock, self.commands, self.queues = Clock(), [], {3333: [], 3330: []}

    @property
    def ip(self):
        return self.ode.ip

    def send(self, data, addr):
        now = self.clock.now
        if data[:4] in self.unreachable or self.link_drops and now < self.ode.silent_until:
            raise OSError(65, "No route to host")
        if data[:4] != b"ESPP":
            self.commands.append((data[:4], addr))
        if addr[0] not in (self.ip, odeconf.BROADCAST):
            return
        reply, port, _ = self.ode.receive(data, addr[1], now)
        if reply:
            self.queues[port].append((self.reply or reply, (self.ip, 3330)))


class Socket:
    def __init__(self, node, port):
        self.node, self.port = node, port

    def sendto(self, data, addr):
        self.node.send(data, addr)

    def recvfrom(self, size):
        return self.node.queues[self.port].pop(0)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def run(node, *args, networks=(NETWORK,)):
    def select(socks, _, __, seconds):
        ready = [s for s in socks if node.queues[s.port]]
        if not ready:
            node.clock.sleep(seconds)
        return ready, [], []

    out, code = io.StringIO(), None
    with mock.patch.multiple(odeconf, open_socket=lambda port, iface: Socket(node, port),
                             time=node.clock, find_interface=lambda ip: None,
                             local_networks=lambda iface: list(networks),
                             is_own_address=lambda ip: str(ip) == "2.0.0.10"), \
            mock.patch.object(odeconf.select, "select", select), \
            contextlib.redirect_stdout(out):
        try:
            odeconf.main(list(args))
        except SystemExit as e:
            code = e.code
    return out.getvalue(), code


class PacketTest(unittest.TestCase):
    def test_model_replies_like_the_recorded_node(self):
        self.assertEqual(Ode("2.0.0.1").search_reply(), REPLY)

    def test_config_packet_matches_recording(self):
        # Recorded from NMU 1.85, MAC address replaced
        recorded = bytes.fromhex(
            "45534350 000b 02000002 0050c2000001 0018"
            "01 4f70656e20444d582045746865726e6574 000001010100")
        self.assertEqual(odeconf.config_packet(b"\x00\x0b", "2.0.0.2", MAC), recorded)

    def test_default_packet_keeps_the_bytes_a_real_node_accepted(self):
        old = odeconf.read_settings(REPLY)
        self.assertEqual(old, odeconf.KNOWN_SETTINGS)
        self.assertEqual(odeconf.config_packet(b"\x00\x0b", "2.0.0.2", MAC, old),
                         odeconf.config_packet(b"\x00\x0b", "2.0.0.2", MAC))

    def test_changed_packets_match_recordings(self):
        # Last three bytes as recorded from NMU 1.93
        for last, change in {"01 01 01": {"universe": 1}, "01 01 05": {"universe": 5},
                             "01 01 30": {"subnet": 3}, "01 00 00": {"protocol": "esp"},
                             "02 01 00": {"direction": "input"}, "01 01 00": {"name": b"ODE"}}.items():
            with self.subTest(change):
                new = odeconf.changed_settings(odeconf.KNOWN_SETTINGS, **change)
                packet = odeconf.config_packet(b"\x00\x0b", "2.0.0.2", MAC, new)
                self.assertEqual((len(packet), packet[16:19].hex(" ")), (42, "00 18 01"))
                self.assertEqual(packet[39:].hex(" "), last)
                self.assertEqual(packet[19:39].split(b"\0")[0], change.get("name", odeconf.KNOWN_NAME))

    def test_every_name_length_ends_with_a_zero(self):
        for n in range(1, 20):
            packet = odeconf.config_packet(b"\x00\x0b", "2.0.0.2", MAC,
                                           odeconf.KNOWN_SETTINGS._replace(name=b"x" * n))
            self.assertEqual((len(packet), packet[19:20 + n]), (42, b"x" * n + b"\0"))

    def test_raw_output_hides_the_device(self):
        text = odeconf.masked(REPLY)
        self.assertIn("00 50 c2 xx xx xx 00 0b 16", text)
        self.assertNotIn(MAC.hex(" "), text)

    def test_mac_is_masked(self):
        self.assertEqual(odeconf.masked_mac(MAC), "00:50:c2:xx:xx:xx")


class LocalAddressTest(unittest.TestCase):
    IFCONFIG = ("en11: flags=8863<UP,BROADCAST> mtu 1500\n"
                "\tinet6 fe80::1%en11 prefixlen 64\n"
                "\tinet 2.0.0.10 netmask 0xff000000 broadcast 2.255.255.255\n"
                "\tinet 192.168.1.5 netmask 0xffffff00 broadcast 192.168.1.255\n")

    def networks(self, platform, iface, text=""):
        with mock.patch.object(odeconf.sys, "platform", platform), \
                mock.patch.object(odeconf.subprocess, "run") as r:
            r.return_value.stdout = text
            return [str(n) for n in odeconf.local_networks(iface)]

    def test_networks_from_ifconfig(self):
        self.assertEqual(self.networks("darwin", "en11", self.IFCONFIG),
                         ["2.0.0.10/8", "192.168.1.5/24"])

    def test_networks_unknown(self):
        self.assertEqual(self.networks("darwin", None), [])
        self.assertEqual(self.networks("darwin", "en11"), [])
        self.assertEqual(self.networks("linux", "eth0"), [])

    def test_own_address(self):
        self.assertTrue(odeconf.is_own_address("127.0.0.1"))
        self.assertFalse(odeconf.is_own_address("192.0.2.1"))  # reserved for documentation


class ToolTest(unittest.TestCase):
    def test_search_sends_no_commands(self):
        node = Node()
        out, code = run(node)
        self.assertIn("found: 2.0.0.1", out)
        self.assertEqual((node.commands, code), ([], None))

    def test_search_output_hides_the_device(self):
        for args in ([], ["--raw"]):
            with self.subTest(args):
                out, _ = run(Node(), *args)
                self.assertIn("mac 00:50:c2:xx:xx:xx", out)
                self.assertNotIn(MAC.hex(), "".join(c for c in out if c not in " :\n"))

    def test_dry_run_sends_no_commands(self):
        node = Node()
        out, _ = run(node, "--set-ip", "2.0.0.2")
        self.assertIn("Dry run", out)
        self.assertEqual(node.commands, [])

    def test_write_with_self_restart(self):
        node = Node()
        out, code = run(node, "--set-ip", "2.0.0.2", "--write")
        self.assertIn("2.0.0.2 - success", out)
        self.assertEqual((node.commands, code), ([(b"ESCP", ("2.0.0.1", 3330))], None))

    def test_write_sends_restart_if_needed(self):
        node = Node(self_restart=False)
        out, _ = run(node, "--set-ip", "2.0.0.2", "--write")
        self.assertIn("2.0.0.2 - success", out)
        self.assertEqual([c[0] for c in node.commands], [b"ESCP", b"ESCP", b"ESZZ"])

    def test_node_that_stays_silent_after_a_new_address(self):
        for extra, target in (([], "2.0.0.2"), (["--broadcast"], odeconf.BROADCAST)):
            with self.subTest(extra):
                node = Node(hangs=True)
                out, code = run(node, "--set-ip", "2.0.0.2", "--write", *extra)
                self.assertIn("may not be back yet", out)
                self.assertIn("2.0.0.2 - success", out)
                self.assertEqual((node.commands[1:], code), ([(b"ESZZ", (target, 3330))], None))

    def test_node_that_never_comes_back(self):
        node = Node(hangs=True, unreachable=(b"ESZZ",))
        out, code = run(node, "--set-ip", "2.0.0.2", "--write")
        self.assertIn("restart not sent", out)
        self.assertIn("Unplug the node's power", str(code))

    def test_lost_settings_are_sent_again(self):
        node = Node()
        receive, lost = node.ode.receive, []

        def lose_the_first(data, port, now):
            if data[:4] == b"ESCP" and not lost:
                lost.append(data)
                return None, None, None
            return receive(data, port, now)

        node.ode.receive = lose_the_first
        out, code = run(node, "--universe", "5", "--write")
        self.assertIn("settings sent again", out)
        self.assertIn("success", out)
        self.assertEqual(([c[0] for c in node.commands], code), ([b"ESCP", b"ESCP"], None))

    def test_write_while_the_link_drops(self):
        node = Node(link_drops=True)
        out, code = run(node, "--set-ip", "2.0.0.2", "--write")
        self.assertIn("2.0.0.2 - success", out)
        self.assertEqual((len(node.commands), code), (1, None))

    def test_silence_is_measured(self):
        out, _ = run(Node(), "--restart")
        seconds = float(re.search(r"longest silence: ([0-9.]+) s", out).group(1))
        self.assertTrue(5 <= seconds < 6, seconds)

    def test_no_node(self):
        node = Node()
        node.ode.silent_until = float("inf")
        self.assertEqual(run(node)[1], "No node found.")

    def test_node_that_ignores_commands(self):
        node = Node()
        node.ode.store = node.ode.restart_problem = lambda data: "for this test"
        out, code = run(node, "--set-ip", "2.0.0.2", "--write")
        self.assertEqual(out.count("no restart seen"), 3)
        self.assertIn("NOT changed", str(code))
        self.assertEqual([c[0] for c in node.commands], [b"ESCP", b"ESCP", b"ESZZ"])

    def test_restart_only(self):
        node = Node()
        out, _ = run(node, "--restart")
        self.assertIn("it restarted", out)
        self.assertEqual((node.commands, node.ip), ([(b"ESZZ", ("2.0.0.1", 3330))], "2.0.0.1"))

    def test_unusable_addresses_are_refused(self):
        for ip in ("0.0.0.0", "0.1.2.3", "127.0.0.1", "224.0.0.1", "240.0.0.1", "255.255.255.255",
                   "2.0.0.0", "2.255.255.255",  # network and broadcast address
                   "2.0.0.10"):  # the computer itself
            for extra in ([], ["--write"], ["--write", "--other-range"]):
                with self.subTest(ip=ip, extra=extra):
                    node = Node()
                    out, code = run(node, "--set-ip", ip, *extra)
                    self.assertIn("Nothing sent", str(code))
                    self.assertEqual((node.commands, node.ip), ([], "2.0.0.1"))

    def test_other_range_needs_the_extra_option(self):
        for networks in ((NETWORK,), ()):  # () = the computer's range is unknown
            with self.subTest(networks):
                node = Node()
                _, code = run(node, "--set-ip", "10.0.0.5", "--write", networks=networks)
                self.assertIn("--other-range", str(code))
                self.assertEqual(node.commands, [])
                run(node, "--set-ip", "10.0.0.5", "--write", "--other-range", networks=networks)
                self.assertEqual(node.ip, "10.0.0.5")

    def test_other_range_needs_set_ip(self):
        node = Node()
        with contextlib.redirect_stderr(io.StringIO()):
            _, code = run(node, "--restart", "--other-range")
        self.assertEqual((node.commands, code), ([], 2))

    def test_failed_settings_send_stops(self):
        node = Node(unreachable=(b"ESCP",))
        _, code = run(node, "--set-ip", "2.0.0.2", "--write")
        self.assertIn("No route to host", str(code))
        self.assertIn("before you try again", str(code))
        self.assertEqual((node.commands, node.ip), ([], "2.0.0.1"))

    def test_failed_restart_send_stops(self):
        _, code = run(Node(unreachable=(b"ESZZ",)), "--restart")
        self.assertIn("No route to host", str(code))

    def test_failed_restart_after_settings_still_checks_the_address(self):
        node = Node(self_restart=False, unreachable=(b"ESZZ",))
        out, code = run(node, "--set-ip", "2.0.0.2", "--write")
        self.assertIn("restart not sent (No route to host)", out)
        self.assertIn("NOT changed", str(code))

    def test_unknown_setups_are_refused(self):
        for name, reply in {
            "firmware": REPLY[:12] + b"\x15" + REPLY[13:],
            "type": REPLY[:10] + b"\x00\x11" + REPLY[12:],
            "newer firmware": REPLY[:12] + b"\x18" + REPLY[13:],
            "options": REPLY[:24] + b"\x00" + REPLY[25:],
            "direction disabled": REPLY[:47] + b"\x00" + REPLY[48:],
            "direction": REPLY[:47] + b"\x03" + REPLY[48:],
            "protocol": REPLY[:48] + b"\x02" + REPLY[49:],
            "unknown part": REPLY[:50] + b"\x01" + REPLY[51:],
            "last byte": REPLY[:-1] + b"\x01",
            "short reply": REPLY[:49],
            "longer reply": REPLY + b"\0",
            "endless name": REPLY[:27] + b"x" * 20 + REPLY[47:],
            "unreadable name": REPLY[:27] + b"\x07" + REPLY[28:],
        }.items():
            with self.subTest(name):
                node = Node(reply)
                for change in (["--set-ip", "2.0.0.2"], ["--universe", "5"]):
                    _, code = run(node, *change, "--write")
                    self.assertIn("Nothing sent", str(code))
                self.assertEqual(node.commands, [])

    def test_search_shows_the_settings(self):
        self.assertIn("settings: 'Open DMX Ethernet', output, Art-Net, subnet 0, universe 0", run(Node())[0])
        other = Node(REPLY[:10] + b"\x00\x11" + REPLY[12:])
        self.assertNotIn("settings:", run(other)[0])

    def test_each_setting_alone(self):
        for args, key, value in ((["--name", "Bar left"], "name", "Bar left"), (["--universe", "5"], "universe", 5),
                                 (["--subnet", "3"], "subnet", 3), (["--protocol", "esp"], "protocol", 0),
                                 (["--direction", "input"], "direction", 2)):
            with self.subTest(key):
                node = Node()
                expected = {**node.ode.settings(), key: value}
                out, _ = run(node, *args)
                self.assertIn("Dry run", out)
                self.assertEqual(node.commands, [])
                out, code = run(node, *args, "--write")
                self.assertIn("success", out)
                self.assertNotIn("change address", out)
                self.assertEqual((node.ode.settings(), code), (expected, None))
                self.assertEqual(node.commands, [(b"ESCP", ("2.0.0.1", 3330))])

    def test_all_settings_at_once_and_back(self):
        node = Node()
        out, code = run(node, "--set-ip", "2.0.0.2", "--name", "x" * 19, "--subnet", "3", "--universe", "5",
                        "--direction", "input", "--write")
        self.assertIn("change universe: subnet 0, universe 0 -> subnet 3, universe 5", out)
        self.assertIn("Unplug the node's power once before another device uses 2.0.0.1", out)
        self.assertEqual((node.ode.settings(), code),
                         ({"ip": "2.0.0.2", "name": "x" * 19, "direction": 2, "protocol": 1,
                           "subnet": 3, "universe": 5}, None))
        run(node, "--set-ip", "2.0.0.1", "--name", "Open DMX Ethernet", "--subnet", "0", "--universe", "0",
            "--direction", "output", "--write")
        self.assertEqual(node.ode.settings(), Ode("2.0.0.1").settings())

    def test_new_address_keeps_other_settings(self):
        node = Node()
        run(node, "--name", "Bar", "--universe", "5", "--write")
        run(node, "--set-ip", "2.0.0.2", "--write")
        self.assertEqual((node.ip, node.ode.name, node.ode.universe), ("2.0.0.2", b"Bar", 5))

    def test_subnet_and_universe_keep_each_other(self):
        node = Node()
        run(node, "--subnet", "3", "--write")
        run(node, "--universe", "5", "--write")
        self.assertEqual((node.ode.subnet, node.ode.universe), (3, 5))

    def test_esp_has_one_universe_number(self):
        node = Node()
        out, _ = run(node, "--protocol", "esp", "--universe", "200", "--write")
        self.assertIn("ESP, universe 200", out)
        self.assertEqual((node.ode.subnet, node.ode.universe), (12, 8))
        node.commands.clear()
        _, code = run(node, "--subnet", "1", "--write")
        self.assertIn("Nothing sent", str(code))
        self.assertEqual(node.commands, [])

    def test_artnet_universe_is_limited(self):
        node = Node()
        _, code = run(node, "--universe", "16", "--write")
        self.assertIn("Nothing sent", str(code))
        self.assertEqual(node.commands, [])

    def test_no_difference_sends_nothing(self):
        node = Node()
        out, _ = run(node, "--set-ip", "2.0.0.1", "--universe", "0", "--write")
        self.assertIn("already has", out)
        self.assertEqual(node.commands, [])

    def test_wrong_options_are_refused(self):
        for args in (["--name", ""], ["--name", "x" * 20], ["--name", "B\u00fchne"], ["--name", "a\nb"],
                     ["--universe", "256"], ["--universe", "-1"], ["--universe", "x"], ["--subnet", "16"],
                     ["--protocol", "sacn"], ["--direction", "disabled"], ["--write"], ["--broadcast"],
                     ["--restart", "--universe", "5"]):
            with self.subTest(args), contextlib.redirect_stderr(io.StringIO()):
                node = Node()
                self.assertEqual((run(node, *args)[1], node.commands), (2, []))

    def test_broadcast(self):
        node = Node()
        out, _ = run(node, "--universe", "5", "--broadcast", "--write")
        self.assertIn("success", out)
        self.assertEqual(node.commands, [(b"ESCP", (odeconf.BROADCAST, 3330))])
        node = Node(self_restart=False)
        run(node, "--universe", "5", "--broadcast", "--write")
        run(node, "--restart", "--broadcast")
        self.assertEqual([c[1][0] for c in node.commands], [odeconf.BROADCAST] * 4)

    def test_settings_that_did_not_arrive_are_reported(self):
        node = Node()
        store = node.ode.store

        def only_the_address(data):
            problem = store(data)
            node.ode.stored = node.ode.stored[:1] + (odeconf.KNOWN_NAME, 1, 1, 0, 0)
            return problem

        node.ode.store = only_the_address
        out, code = run(node, "--set-ip", "2.0.0.2", "--universe", "5", "--write")
        self.assertIn("at 2.0.0.2, but its settings are NOT as requested", str(code))
        self.assertNotIn("success", out)


if __name__ == "__main__":
    unittest.main()
