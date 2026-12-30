# ODE Mk1 configuration protocol

Observed on one ODE Mk1 (Rev. B, firmware 2.2). It is a variant of Enttec's
public ESP protocol (Enttec Show Protocol). Numbers are big-endian. MAC addresses
below are made up.

## Ports

| UDP port | Use |
|---|---|
| 3333 | Documented ESP port. The node answers searches here, but **ignores commands** |
| 3330 | Not in the public document. The node answers searches **and accepts commands** |

The node sends all its replies to port **3330**, whichever port the question came
from. A program that listens only on 3333 never sees them.

The node also answered while in Art-Net mode; it didn't have to be in ESP mode.

## Search: `ESPP`

`45 53 50 50 01`, sent as a broadcast.

Only type `01` was answered. Types `00` and `02` got no reply.

## Reply: `ESPR`, 83 bytes

| Offset | Size | Content | Example |
|---|---|---|---|
| 0 | 4 | `ESPR` | |
| 4 | 6 | MAC address | `00 50 c2 00 00 01` |
| 10 | 2 | Device type | `00 0b` |
| 12 | 1 | Firmware version x 10 | `16` = 22 = 2.2 |
| 13 | 1 | Switch settings | `00` |
| 14 | 10 | Short name. The last byte was `80`, `a0` or `c0`, reason unknown | `Open DMX ` + `a0` |
| 24 | 1 | Options; bit 0 means "configured" in the older document | `01` |
| 25 | 2 | TOS and TTL according to the public document | `00 00` |
| 27 | 18 | Device name, probably ended with a zero byte as in `ESCP` | `Open DMX Ethernet` + `00` |
| 45 | 2 | Unknown | `00 00` |
| 47 | 1 | Direction: `01` output, `02` input | `01` |
| 48 | 1 | Protocol: `00` ESP, `01` Art-Net | `01` |
| 49 | 1 | Subnet (first hex digit) and universe (second hex digit) | `00` |
| 50 | 33 | Unknown | 13x `00`, 16x `ff`, 4x `00` |

The reply doesn't contain the IP address. Take it from the sender address.

Observed: bytes 47 to 49 are how NMU for Windows reads this reply. A simulated node
(`fake_node.py --reply`) sent changed bytes, and NMU's settings window showed:

| Changed byte | NMU showed |
|---|---|
| 49 = `35` | Subnet 3, universe 5 |
| 48 = `00` | ESP |
| 47 = `02` | Input |
| 45 = `3f` and 46 = `01` | No visible change |
| 45 = `01` and 46 = `3f` | No visible change, refresh rate still "Max." |

The real node's reply fits this: it was set to Art-Net, output, subnet 0 and
universe 0. Assumed, not tested: a real node reports other settings the same way.

## Write settings: `ESCP`, 42 bytes

Sent to the node's IP address on port **3330**.

| Offset | Size | Content | Example |
|---|---|---|---|
| 0 | 4 | `ESCP` | |
| 4 | 2 | Device type | `00 0b` |
| 6 | 4 | **New IP address** | `02 00 00 02` |
| 10 | 6 | MAC address of the node | `00 50 c2 00 00 01` |
| 16 | 2 | Length of the rest | `00 18` = 24 |
| 18 | 1 | Probably the option field | `01` |
| 19 | 18 | Device name, ended with a zero byte | `Open DMX Ethernet` + `00` |
| 37 | 2 | Unknown, see below | `00 01` |
| 39 | 1 | Direction: `01` output, `02` input | `01` |
| 40 | 1 | Protocol: `00` ESP, `01` Art-Net | `01` |
| 41 | 1 | Subnet (first hex digit) and universe (second hex digit) | `00` |

The example is the packet from NMU 1.85 for macOS. It is the only one that a real
node is known to have accepted (sent to port 3330 by an earlier version of this
tool).

There was no reply. The node appears to load the settings and restart by itself:
its network link dropped within three seconds.

### How the settings were decoded

Observed: NMU for Windows was recorded while it talked to a simulated node
(`fake_node.py`), with one setting changed at a time. Bytes 36 to 41:

| Setting in NMU | Bytes 36 to 41 |
|---|---|
| Art-Net, subnet 0, universe 0, output (recorded three times) | `00 3f 00 01 01 00` |
| Universe 1 | `00 3f 00 01 01 01` |
| Universe 5 | `00 3f 00 01 01 05` |
| Subnet 3 | `00 3f 00 01 01 30` |
| Protocol ESP | `00 3f 00 01 00 00` |
| Input | `00 3f 00 02 01 00` |
| Name `ODE` | `ef 3f 00 01 01 00` |

With the name `ODE`, a zero byte followed it, and the rest up to byte 36 was
leftover memory from NMU. The packet stayed 42 bytes long.

Assumed, not tested:

- A real node accepts these values. None of the changed settings was sent to one.
- Subnet and universe can be combined, so subnet 3 with universe 5 is `35`. NMU
  reads the reply that way, but such a save wasn't recorded.
- The node ignores what follows the zero byte of a short name.

Unknown: bytes 37 and 38. NMU 1.85 for macOS sent `00 01`, NMU for Windows `3f 00`,
for the same settings. They might belong to the refresh rate, which NMU for
Windows showed as "Max." but didn't let us change. That is only a guess: changing bytes 45
and 46 of the reply, which come before the direction there too, had no effect on it.

## Restart: `ESZZ`, 10 bytes

`ESZZ` + MAC address, sent to the node's IP address on port **3330**. The node was
silent for about six seconds. The same packet had no effect on port 3333, neither
as a broadcast nor sent directly to the node.

## NMU 1.85 for macOS

- It found the node, once broadcasts to 255.255.255.255 were routed to the right
  network port.
- It could not change the address. It broadcast `ESCP` and, 0.4 seconds later,
  `ESZZ` to port 3333, where firmware 2.2 ignores them.
- It also opens port 3330 and tries to send there, but nothing gets out; see below.
- Its search on port 3333 is `ESPP` with type `01`, sent four times about one second
  apart. The node answered each one.

On macOS 26.7.3 it stopped finding the node, on the same Mac where it had worked the
day before. Two separate problems were observed:

| Problem | What was observed | What helped |
|---|---|---|
| "No Valid Ethernet Connection detected", nothing sent | NMU looks up the Mac's own name. The first answer was 127.0.0.1 | A line in `/etc/hosts` that points the name to the network adapter's address |
| "No Device Found" | NMU tried to send, but macOS stopped it with error 65, "No route to host". A Python search over the same route was answered | Starting NMU from Terminal instead of Finder |

The broadcast route was set in both cases. With all three in place, NMU found the real
node when set up by hand. Started with `startNMU.command`, it sent the same search and
received the same amount of data.

Assumed, not tested: error 65 comes from macOS' Local Network permission together with
a content filter (Little Snitch 7 was active). A test meant to switch the permission off
and on didn't help, but the logs don't confirm the switch. Unknown: why it worked the
day before without these steps.

### Why it can't send commands on port 3330

Observed on macOS 26.7.3:

- NMU allows broadcasts (`SO_BROADCAST`) on its port 3333 socket, but not on its port
  3330 socket. `netstat -anv` shows this in the socket options.
- Its broadcasts from port 3330 fail with error 13, "Permission denied". This affects
  the search and an attempt to change the address.
- That attempt failed. The real node kept its address and its network link didn't drop.

Assumed from the number of bytes sent, not recorded: NMU tried to send `ESCP` from port
3333 to 3333, and from port 3330 to both 3330 and 3333, then `ESZZ` from both ports. Only
the packets from port 3333 got out, and firmware 2.2 ignores commands on that port.

The missing option is in NMU itself, so no macOS setting is known to fix it. `odeconf.py`
isn't affected: it sends commands straight to the node's address on port 3330.

## NMU 1.93 for Windows

Observed with a simulated node only. "NMU for Windows" means this version everywhere
in this document. Other versions may behave differently.

- It broadcasts its search to ports 3333 **and** 3330.
- It broadcasts `ESCP` once to port 3330 and twice to port 3333.
- When the IP address was changed, `ESZZ` followed 0.46 seconds later on both
  ports. When it wasn't changed, no `ESZZ` was seen.

Firmware 2.2 obeys commands sent directly to it on port 3330. Whether it also
obeys broadcast ones there hasn't been tested, but this version of NMU can probably
change a real node. With only a new IP address entered, its packet still differed from the
known one in bytes 37 and 38. What that does to a real node is unknown.

## Art-Net

- The node answers `ArtPoll`. It shows the firmware as `01 06`, the two hex digits
  of `0x16`, which is easily misread as version 1.6.
- It does not answer `ArtIpProg`, the standard Art-Net command for changing an IP.
- Unused bytes in its `ArtPollReply` contain leftover memory. Remove them before
  you publish a recording.

## Open questions

1. What do bytes 37 and 38 of `ESCP` mean?
2. Does a real node accept the other settings and shorter names?
3. What do bytes 45, 46 and 50 to 82 of the reply mean?
4. Do other firmware versions behave the same way?
5. Is the factory address 10.a.b.c made from the last three MAC bytes? The manual
   only says that it relates to the serial number.

## Sources

- Network traffic of the author's own device
- [ESP Protocol v1.4](https://dol2kh495zr52.cloudfront.net/wp-content/uploads/2017/04/05024227/ESP_protocol.pdf),
  Enttec's public document: `ESPP`, `ESPR` and `ESZZ`, but not `ESCP` or port 3330
- [DMX on Ethernet Protocol](https://silo.tips/download/dmx-on-ethernet-protocol),
  older DMXEtherGate document: a similar config packet named `ESNC`, over TCP

NMU was not decompiled, and this repository contains no Enttec code.
