# ode-mk1-config

Change the IP address, name, universe, protocol and direction of an **Enttec Open DMX
Ethernet (ODE) Mk1** without NMU.

Enttec has discontinued NMU, the only official tool that could configure this
device, and EMU can't do it. This is a small Python script with no dependencies
that finds the node and changes its settings.

> Unofficial. Not affiliated with or endorsed by Enttec. Writing settings to old
> hardware always carries some risk. Don't try it right before a show.

## Status

| What | State |
|---|---|
| Find the node | Works |
| Restart the node | Works |
| Change the IP address | Works. The new address survived a power cycle with an earlier version |
| Change name, subnet, universe, protocol or direction | Works: the node stored and reported each change. DMX itself wasn't checked |

Tested on **two devices**: ODE Mk1 with firmware 2.2, set to Art-Net output, with the
default device name. The tool refuses to change a node
with another type or firmware, or with settings it can't read, but `--restart` doesn't
check this. After the address change the node reported the same output and universe as
before; a test with a real lamp is still to come.

Not tried on a real node yet: names with 18 or 19 characters.

Two problems happened once each on the first node, never on the second, and the tool now handles them. If the
node doesn't react to new settings, it sends them again. If the node doesn't answer after
an address change, it restarts it. Both have only been tested with the simulated node. If
the node still can't be found afterwards, unplug its power for a moment.

Not supported on purpose: factory reset, the direction "disabled", and the refresh rate,
which only newer firmware has. None of them has been recorded or tried here.

Used with the real node on macOS with Python 3.14. It needs Python 3.8 or later.
On Linux and Windows only the simulated tests have been run, not a real node.

## Usage

1. Connect the node directly to the computer.
2. Give the computer an address in the node's range. For a node at 2.0.0.1, that
   could be 2.0.0.10 with subnet mask 255.0.0.0.
3. Quit NMU, EMU, Lightkey and other lighting software. They use the same ports.

```bash
python3 odeconf.py                            # find the node
python3 odeconf.py --set-ip 2.0.0.2           # dry run, sends no change
python3 odeconf.py --set-ip 2.0.0.2 --write   # change the address
python3 odeconf.py --subnet 0 --universe 5    # dry run with other settings
python3 odeconf.py --restart                  # only restart the node
```

| Option | New value |
|---|---|
| `--set-ip` | IP address |
| `--name` | Device name, 1 to 19 characters without accents |
| `--subnet` | Art-Net subnet, 0 to 15 |
| `--universe` | Universe, 0 to 15; with ESP 0 to 255 |
| `--protocol` | `artnet` or `esp` |
| `--direction` | `output` (network to DMX) or `input` (DMX to network) |

You can combine them. What you leave out stays as it is. Nothing is changed without
`--write`. Note the settings that the search shows first, so that you can go back. Your
lighting software has to use the same universe and protocol as the node.

If the node is outside the computer's range, add `--broadcast`. The command then goes to
all devices, and only the node with the right MAC address should obey. The real node
accepted a broadcast change, but it was inside the computer's range at the time.

On macOS the tool uses the network port that leads to 2.0.0.1. If your node is in
another range, add `--near <node IP>` or `--interface en11`.

The tool refuses addresses a device can't use, and the computer's own address. If
the new address is outside the computer's range, add `--other-range`; you may then
have to change the computer's address to reach the node again. On Linux and
Windows the tool can't check the range, so it always asks for that option. It
doesn't check whether another device already uses the address.

Leave power and network connected until it's finished, then write the new address
on the device. There is no display to read it from. Unplug the node's power once before
another device gets the old address: NMUCompat's author reports that the node keeps
answering there until then. That wasn't seen with this project's nodes.

## NMU 1.85 on macOS

You don't need NMU to change the IP address. If you want to use it anyway,
`startNMU.command` can help when it reports "No Valid Ethernet Connection detected"
or finds no device.

**NMU isn't included.** It is Enttec's software, so install version 1.85 yourself, in
`/Applications`. Connect the node, give the network adapter a fixed 2.x address, then
double-click `startNMU.command`, or run it in the Terminal app:

```bash
./startNMU.command
```

It asks for your password, because it adds a line to `/etc/hosts` and a broadcast
route while NMU is open. Both are removed when NMU quits, so keep its window open
until then.

Observed on one Mac with macOS 26.7.3: started with this script, NMU's search was
answered by the real node. The details are in
[PROTOCOL.md](PROTOCOL.md#nmu-185-for-macos).

**Don't use Configure or Save with a real node.** NMU 1.85 couldn't change the address,
and what its other settings do to the node hasn't been tested. To change the address, use
`odeconf.py`. With a simulated node, saving is harmless.

## Help wanted

If you own an ODE Mk1, please open an issue with the output of
`python3 odeconf.py --raw`, plus the settings shown in NMU if you still have it.
The device-specific half of the MAC address is masked in that output. It is
**not** masked in the `packet:` line that `--set-ip` prints, so don't post that.

Please don't upload Enttec software or raw network recordings here.

## Tests

```bash
python3 -m unittest discover tests
```

The tests use a simulated node and don't touch the network. GitHub Actions runs
them on Linux, macOS and Windows after every push.

## Thanks

Thanks to [2bbb](https://github.com/2bbb), the author of
[NMUCompat](https://github.com/2bbb/NMUCompat), an open-source replacement for NMU on
macOS. Its protocol notes and hardware tests helped to explain the name field, broadcast
commands and the old address that stays active. If you'd like a Mac app, have a look at it.

## More

- [PROTOCOL.md](PROTOCOL.md): packet formats, open questions and sources
- [RECORDING.md](RECORDING.md): checklist for recording what NMU sends
- [LICENSE](LICENSE): MIT
