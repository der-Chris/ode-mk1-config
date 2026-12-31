# Plan: virtual ODE and DMX viewer

Part A is built, but its tests by hand are still to come. Part B isn't built yet.
This file stays until part B is finished.

## Next steps

- [ ] Check that the GitHub Actions tests pass for `other-settings`.
- [ ] Try the simulated node over a real network, see "Tests by hand". Its replies are
      broadcast now, which has only been tested without a network.
- [ ] Change the name of the real node and change it back. The maintainer runs this, not
      during a show. Start with a search and note the settings it shows.
- [ ] Then the universe, in the same way. Protocol and direction come last, because
      nobody has reported trying them on a real node.
- [ ] Update the status table in README.md with the results.
- [ ] Merge `other-settings` into `main`. It includes `virtual-ode`.
- [ ] Build part B on its own branch.

**Part A, virtual ODE:** a simulated node that obeys commands, so that new settings
can be tried from start to finish without the real node.
**Part B, DMX viewer:** the virtual ODE also receives Art-Net and shows the DMX
values, so that Lightkey can be checked without a node or lamp.

Neither proves how a real node behaves. A simulated node only does what we already
believe, so the first write of any new setting to a real node stays a separate step.

## Rules

- `fake_node.py` keeps ignoring commands unless `--obey` is given. The recordings
  depend on that.
- It doesn't start if a real node answers, in every mode.
- It never sends settings, restarts or DMX. It only answers questions.
- Standard library only, Python 3.8 or later, tests for every step.
- Each behavior is marked in the code as observed or assumed.

## What it copies from the real node

| Behavior | Basis |
|---|---|
| Answers `ESPP` type `01` on ports 3333 and 3330, always broadcast to port 3330 | Observed |
| Obeys commands on 3330, ignores them on 3333 | Observed |
| No reply to `ESCP`; loads the settings and restarts by itself | Observed |
| Silent for about 6 seconds after `ESZZ` | Observed |
| Silent for about 6 seconds after `ESCP` too | Assumed, the length wasn't measured |
| `ArtPollReply`: firmware `01 06`, names, one port, port type `80` for output | Observed |
| Stores universe, subnet, protocol, direction and short names | Assumed from NMU 1.93 |
| Port type `40` for input | Art-Net specification, not observed |
| Obeys broadcast commands on 3330 | Reported by NMUCompat's author |
| Ignores commands with another MAC address or an unknown length | Assumed |

Bytes 37 and 38 of `ESCP` are treated as the end of the name field, see PROTOCOL.md.

## Files

| File | Content |
|---|---|
| `artnet.py` (new) | Read and build `ArtPoll`, `ArtPollReply` and `ArtDmx`. The parts now in `check_node.py` move here |
| `ode_model.py` (new) | The node's state and behavior, without network or clock: packet, port and time in, replies out |
| `dmx_view.py` (new) | Turns DMX values into text for the terminal |
| `fake_node.py` | Network and options: `--obey` (part A), `--dmx` (part B, includes `--obey`) |

## Steps

One commit each. All tests pass after every step.

### Part A

1. **`artnet.py`.** Move the ArtPoll code out of `check_node.py` without changing
   what it does. Add building an `ArtPollReply`.
   *Done when:* a built reply is read back with the same values, and the existing
   `check_node.py` tests pass unchanged.
2. **`ode_model.py`.** State, `ESPP`, `ESCP`, `ESZZ`, `ArtPoll` and the silent time.
   *Done when:* every packet recorded from NMU 1.93, with a made-up MAC address,
   leads to the expected settings in the next reply, and commands on port 3333
   change nothing.
3. **Use it in the `odeconf.py` tests** in place of the small `Node` class there.
   *Done when:* the existing tests pass against the more realistic node.
4. **`fake_node.py --obey`.**
   *Done when:* the default mode behaves as before, and a try-out on this computer
   only (loopback, other port numbers) shows a complete change.
5. **Windows and Linux.** So far it runs only on macOS, because it must be limited
   to one network port. Windows: bind to that port's IP address. Linux:
   `SO_BINDTODEVICE`. If it can't be limited, it refuses to start.
   *Done when:* the tests pass on all three systems, and it was tried once by hand
   on Windows. Linux stays marked as untried.

### Part B

6. **Read `ArtDmx`** in `artnet.py`, following the public Art-Net specification.
   *Done when:* wrong lengths, other universes and damaged packets are handled in
   tests.
7. **`dmx_view.py` and `--dmx`.** Shows all 512 channels, the sender, packets per
   second and the time since the last packet. Redraws at most 10 times a second.
   `--channels 1-32` limits the view. Shows a warning when two programs send to the
   same universe, or when data arrives only for another universe.
   *Done when:* the text is tested without a terminal, and changing the universe
   changes which data is shown.
8. **Docs.** README, PROTOCOL.md and RECORDING.md. Remove this file when part B is done.

## Tests by hand

The real node stays unplugged in both.

1. **NMU 1.93 on Windows, virtual ODE on the Mac.** Save each setting once. NMU
   should report success and show the new value after a new search.
2. **Lightkey on the Mac, virtual ODE on the Windows PC.** Move a fader and compare
   the channel and value. Then change the universe on one side only: the data must
   stop.

## Limits

- **IP address:** a program can't move its computer to another address. On macOS the
  virtual ODE answers from the new address once the computer has it as an extra
  address, and says how to add it. On Windows and Linux it keeps the computer's
  address, so NMU reports an error there.
- **Same computer:** the virtual ODE, `odeconf.py` and NMU need the same ports, and
  so probably do the virtual ODE and Lightkey. They have to run on two computers.
- **Not included:** DMX over ESP (`--dmx` says so if the node is set to ESP), DMX
  input, merging two senders, and what a real node outputs when the signal stops.
- **Settings are kept in a file**, `fake_node_state.json`, which stays out of Git.
  `--reset` goes back to the known setup.

## Decisions needed

1. Settings, including the address, survive when the program ends. *Decided.*
2. Should DMX values be shown as 0 to 255 or as percent? *Suggested: 0 to 255, as
   the node receives them.*
3. Part A is tried with NMU before part B is built, because NMU may show that an
   assumption is wrong. *Decided.*

Task 6 (other settings in `odeconf.py`) is done on its own branch, `other-settings`.
