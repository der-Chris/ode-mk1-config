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
| 27 | 17 | Device name | `Open DMX Ethernet` |
| 44 | 39 | Settings, meaning unknown | `00 00 00 01 01`, 14x `00`, 16x `ff`, 4x `00` |

The reply doesn't contain the IP address. Take it from the sender address.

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
| 19 | 17 | Device name | `Open DMX Ethernet` |
| 36 | 6 | Settings, see below | `00 00 01 01 01 00` |

There was no reply. The node appears to load the settings and restart by itself:
its network link dropped within three seconds.

The six settings bytes were recorded with Art-Net, subnet 0, universe 0 and
output mode. They probably hold those values, but only this combination is known.

## Restart: `ESZZ`, 10 bytes

`ESZZ` + MAC address, sent to the node's IP address on port **3330**. The node was
silent for about six seconds. The same packet had no effect on port 3333, neither
as a broadcast nor sent directly to the node.

## NMU 1.85 for macOS

- It found the node, once broadcasts to 255.255.255.255 were routed to the right
  network port.
- It could not change the address. It broadcast `ESCP` and, 0.4 seconds later,
  `ESZZ` to port 3333, where firmware 2.2 ignores them.
- It also opens port 3330. Whether other versions send commands there is unknown.

## Art-Net

- The node answers `ArtPoll`. It shows the firmware as `01 06`, the two hex digits
  of `0x16`, which is easily misread as version 1.6.
- It does not answer `ArtIpProg`, the standard Art-Net command for changing an IP.
- Unused bytes in its `ArtPollReply` contain leftover memory. Remove them before
  you publish a recording.

## Open questions

1. What do the six settings bytes mean? Recording NMU while it saves different
   universes, protocols and directions should show this.
2. How are shorter device names stored?
3. What do bytes 44 to 82 of the reply mean?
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
