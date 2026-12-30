"""Tests against a simulated node. Run with: python3 -m unittest discover tests"""
import contextlib
import ipaddress
import io
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import odeconf  # noqa: E402

MAC = bytes.fromhex("0050c2000001")  # made up
NETWORK = ipaddress.IPv4Interface("2.0.0.10/8")
REPLY = (b"ESPR" + MAC + b"\x00\x0b" + b"\x16" + b"\x00" + b"Open DMX \xa0"
         + b"\x01\x00\x00" + odeconf.KNOWN_REPLY)


class Node:
    """Obeys commands on the command port only, like firmware 2.2."""

    def __init__(self, reply=REPLY, self_restart=True, unreachable=()):
        self.unreachable = unreachable  # sending these commands fails
        self.ip, self.reply, self.self_restart = "2.0.0.1", reply, self_restart
        self.pending, self.commands, self.restarts, self.queue = None, [], 0, []

    def restart(self):
        self.ip, self.pending = self.pending or self.ip, None
        self.restarts += 1

    def receive(self, data, addr):
        head = data[:4]
        if head == b"ESPP":
            if data[4] == 1:
                self.queue.append((self.reply, self.ip))
            return
        if head in self.unreachable:
            raise OSError(65, "No route to host")
        self.commands.append((head, addr))
        if addr != (self.ip, odeconf.COMMAND_PORT):
            return
        if head == b"ESCP":
            self.pending = ".".join(map(str, data[6:10]))
            if self.self_restart:
                self.restart()
        elif head == b"ESZZ":
            self.restart()


class Socket:
    def __init__(self, node):
        self.node = node

    def sendto(self, data, addr):
        self.node.receive(data, addr)

    def close(self):
        pass


def run(node, *args, networks=(NETWORK,)):
    seen = [0]

    def listen(socks, seconds):
        queued, node.queue = node.queue, []
        yield from queued

    def silence(tx, rx, seconds):
        restarted, seen[0] = node.restarts > seen[0], node.restarts
        return 5.0 if restarted else 0.3

    out, code = io.StringIO(), None
    with mock.patch.multiple(odeconf, open_socket=lambda *a: Socket(node), listen=listen,
                             longest_silence=silence, find_interface=lambda ip: None,
                             local_networks=lambda iface: list(networks),
                             is_own_address=lambda ip: str(ip) == "2.0.0.10"), \
            contextlib.redirect_stdout(out):
        try:
            odeconf.main(list(args))
        except SystemExit as e:
            code = e.code
    return out.getvalue(), code


class PacketTest(unittest.TestCase):
    def test_config_packet_matches_recording(self):
        # Recorded from NMU 1.85, MAC address replaced
        recorded = bytes.fromhex(
            "45534350 000b 02000002 0050c2000001 0018"
            "01 4f70656e20444d582045746865726e6574 000001010100")
        self.assertEqual(odeconf.config_packet(b"\x00\x0b", "2.0.0.2", MAC), recorded)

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
        self.assertEqual([c[0] for c in node.commands], [b"ESCP", b"ESZZ"])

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
            "settings": REPLY.replace(b"\0\0\0\1\1", b"\0\0\1\1\1"),
            "direction": REPLY[:47] + b"\x02" + REPLY[48:],
            "protocol": REPLY[:48] + b"\x00" + REPLY[49:],
            "universe": REPLY[:49] + b"\x05" + REPLY[50:],
            "subnet": REPLY[:49] + b"\x30" + REPLY[50:],
            "device name": REPLY.replace(b"Open DMX Ethernet", b"Other DMX Etherne"),
        }.items():
            with self.subTest(name):
                node = Node(reply)
                _, code = run(node, "--set-ip", "2.0.0.2", "--write")
                self.assertIn("Nothing sent", str(code))
                self.assertEqual(node.commands, [])


if __name__ == "__main__":
    unittest.main()
