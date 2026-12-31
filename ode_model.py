"""How an ODE Mk1 with firmware 2.2 behaves, without network or clock.

Used by fake_node.py --obey and by the tests. "Observed" was seen on one real
node. "Assumed" was not, so nothing here proves how a real node behaves.
"""
import ipaddress

import artnet
import odeconf
from odeconf import ARTNET, ESP, INPUT, NAME_FIELD, OUTPUT

MAC = bytes.fromhex("0050c2000001")  # made up
SILENCE = 5  # seconds. Observed after ESZZ and ESCP: 4.8 to 5.4


class Ode:
    def __init__(self, ip, can_move=True, restarts_itself=True, hangs_after_move=False):
        self.ip = ip
        self.can_move = can_move  # False: keep the address, for a program on a computer
        self.restarts_itself = restarts_itself  # observed: True. False is for tests
        # observed once: after an address change, no answer to searches until ESZZ
        self.hangs_after_move, self.hangs = hangs_after_move, False
        self.name = odeconf.KNOWN_NAME
        self.direction, self.protocol, self.subnet, self.universe = OUTPUT, ARTNET, 0, 0
        self.stored = None  # settings that take effect with the next restart
        self.silent_until = 0
        self.restarts = 0

    def settings(self):
        """What a real node remembers without power."""
        return {"ip": self.ip, "name": self.name.decode("latin-1"), "direction": self.direction,
                "protocol": self.protocol, "subnet": self.subnet, "universe": self.universe}

    def load(self, settings):
        """Take over saved settings. Raises ValueError if they aren't complete and valid."""
        try:
            name = settings["name"].encode("latin-1")
            ip = str(ipaddress.IPv4Address(settings["ip"]))
            numbers = [settings[k] for k in ("direction", "protocol", "subnet", "universe")]
        except (KeyError, TypeError, AttributeError, ValueError) as e:
            raise ValueError(f"wrong or missing value ({e})") from None
        allowed = (OUTPUT, INPUT), (ESP, ARTNET), range(16), range(16)
        if (len(name) >= NAME_FIELD or b"\0" in name
                or not all(type(n) is int and n in a for n, a in zip(numbers, allowed))):
            raise ValueError("a value isn't allowed")
        self.name = name
        self.direction, self.protocol, self.subnet, self.universe = numbers
        if self.can_move:
            self.ip = ip

    def search_reply(self):
        return (b"ESPR" + MAC + odeconf.KNOWN_TYPE + bytes([odeconf.KNOWN_FIRMWARE, 0])
                + self.name[:9].ljust(9, b"\0") + b"\xa0"  # observed with two names
                + b"\x01\x00\x00" + self.name.ljust(NAME_FIELD, b"\0")
                + bytes([self.direction, self.protocol, self.subnet << 4 | self.universe])
                + bytes(13) + b"\xff" * 16 + bytes(4))

    def receive(self, data, port, now):
        """Handle a packet. Returns (reply, port to send it to, note); each can be None."""
        if now < self.silent_until:
            return None, None, "ignored, the node is restarting"
        if port == artnet.ARTNET_PORT:
            if not artnet.is_poll(data):
                return None, None, None
            reply = artnet.poll_reply(self.ip, MAC, self.name, self.subnet, self.universe,
                                      self.direction == INPUT)
            return reply, artnet.ARTNET_PORT, None
        if self.hangs and data[:4] != b"ESZZ":
            return None, None, "ignored, the node needs a restart"
        if data[:5] == b"ESPP\x01":  # observed: other search types get no reply
            return self.search_reply(), odeconf.COMMAND_PORT, None
        if data[:4] not in (b"ESCP", b"ESZZ"):
            return None, None, None
        if port != odeconf.COMMAND_PORT:  # observed
            return None, None, f"ignored, the node obeys only on port {odeconf.COMMAND_PORT}"
        problem = self.store(data) if data[:4] == b"ESCP" else self.restart_problem(data)
        if problem:
            return None, None, "ignored, " + problem
        if data[:4] == b"ESCP" and not self.restarts_itself:
            return None, None, "stored, waiting for a restart"
        old_ip = self.ip
        note = self.restart(now)
        self.hangs = self.hangs_after_move and self.ip != old_ip
        return None, None, note

    def store(self, d):
        """Store the settings of an ESCP packet, or say why not. All refusals are assumed."""
        if len(d) != 42 or d[4:6] != odeconf.KNOWN_TYPE or d[16:18] != b"\x00\x18":
            return "unknown form"
        if d[10:16] != MAC:
            return "it's for another MAC address"
        name, end, _ = d[19:19 + NAME_FIELD].partition(b"\0")  # what follows the zero is ignored
        if d[18] != 1 or not end or d[39] not in (OUTPUT, INPUT) or d[40] not in (ESP, ARTNET):
            return "unknown settings"
        self.stored = (str(ipaddress.IPv4Address(d[6:10])), name, d[39], d[40], d[41] >> 4, d[41] & 15)
        return None

    @staticmethod
    def restart_problem(d):
        return None if d == b"ESZZ" + MAC else "unknown form or another MAC address"

    def restart(self, now):
        note = "restarting"
        if self.stored:
            ip, self.name, self.direction, self.protocol, self.subnet, self.universe = self.stored
            if self.can_move:
                self.ip = ip
            elif ip != self.ip:
                note += f". It can't move to {ip} and stays at {self.ip}"
            self.stored = None
        self.silent_until = now + SILENCE
        self.restarts += 1
        return f"{note}. Now: {self.summary()}"

    def summary(self):
        return (f"{ascii(self.name.decode('latin-1'))}, "
                f"{'input' if self.direction == INPUT else 'output'}, "
                f"{'Art-Net' if self.protocol == ARTNET else 'ESP'}, "
                f"subnet {self.subnet}, universe {self.universe}")
