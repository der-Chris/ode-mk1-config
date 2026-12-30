# Recording what NMU sends

Goal: find out what the six settings bytes at the end of `ESCP` mean. Change one
setting at a time in NMU, save, and record the packet.

NMU runs on a Windows PC and talks to `fake_node.py`, a simulated node on a Mac.
**The real node stays unplugged the whole time**, so nothing NMU sends can reach
it, whichever port NMU uses.

This has worked: NMU 1.93 for Windows listed the simulated node, and all recordings in
the table were made. The results are in [PROTOCOL.md](PROTOCOL.md). NMU for
Windows also sends its commands to port 3330, which a real node obeys, so don't
connect one to that PC while NMU is open.

NMU 1.85 for macOS hasn't been recorded this way yet. On macOS 26.7.3 it sent nothing at
first, but its search works when it is started with `startNMU.command`; see
[PROTOCOL.md](PROTOCOL.md#nmu-185-for-macos). NMU and `fake_node.py` need the same
ports, so the simulated node would have to run on the other computer. This setup is
untested, and the steps below are for NMU on Windows. The real node has to stay
unplugged here too.

## Prepare once

- [ ] **Unplug the real node** from the network and leave it unplugged.
- [ ] Connect the Windows PC to the Mac's network adapter with a network cable.
- [ ] On the PC, give the wired connection the address 2.0.0.10 with subnet mask
      255.0.0.0, no gateway. Turn off Wi-Fi and other network connections.
- [ ] Mac: 2.0.0.3 with 255.0.0.0 on en11. Quit NMU, Lightkey and other lighting
      software.
- [ ] Write down the exact NMU version. Use the same one for all recordings.
- [ ] Create a folder outside this repo for the recordings.

```bash
mkdir -p ~/ode-recordings
```

- [ ] Go to the folder with this repo, then start the simulated node. Leave it
      running for all recordings. It stops at once if a real node answers.

```bash
python3 fake_node.py --interface en11
```

- [ ] Open NMU on the PC and allow it in the Windows firewall if asked. Start its
      search. It should list a node at 2.0.0.3 with the MAC address
      00:50:c2:00:00:01, and `ESPP` should appear on the Mac.

If NMU finds nothing, stop here. No `ESPP` on the Mac means NMU's search didn't
arrive: check the cable, address and firewall. If `ESPP` is there, NMU didn't get
or accept the answer.

## For each recording

- [ ] **1. Start the recording** on the Mac in a second terminal window. Use the
      file name from the table. An existing file is overwritten.

```bash
sudo tcpdump -i en11 -s 0 -U -w ~/ode-recordings/00-baseline.pcap 'udp port 3333 or udp port 3330'
```

- [ ] **2. Search again in NMU** and open the node's settings. All of them should be
      the original ones, because the simulated node never changes.
- [ ] **3. Change only the one setting** from the table. Leave the IP
      address at 2.0.0.3: the simulated node can't move, so NMU would report an
      error. Write down the setting's exact name and value.
- [ ] **4. Save once** and wait 10 seconds. An error message is fine: the simulated
      node doesn't obey. Write it down.
- [ ] **5. Look at the Mac.** A line with `ESCP` must have appeared. Copy it to your
      notes.
- [ ] **6. Stop the recording** with Ctrl-C in the second window.

Decline any firmware update, factory reset or recovery.

## Recordings

| Done | File name | Change in NMU | NMU's name and value |
|---|---|---|---|
| [ ] | `00-baseline` | Nothing, only save | |
| [ ] | `01-universe-1` | Universe 1 | |
| [ ] | `02-universe-5` | Universe 5 | |
| [ ] | `03-subnet-3` | Subnet 3 | |
| [ ] | `04-protocol` | Another protocol; one file per protocol | |
| [ ] | `05-direction-input` | Input instead of output | |
| [ ] | `06-name-short` | Name `ODE` | |
| [ ] | `07-baseline-again` | Same as `00-baseline` | |

- `DIFFERENT from the known packet` is normal with NMU for Windows, even without a
  change: it sends `3f 00` in bytes 37 and 38 instead of `00 01`.
- NMU reports an error after saving a change, because the simulated node still has
  its old settings.
- Universe 1 and 5 together show whether the number is stored directly. The
  different value for the subnet makes the two easy to tell apart.
- Skip what NMU doesn't offer, and note that.

## Compare the recordings

The first file is the baseline. For the others, only the differences are shown.

```bash
python3 parse_recording.py ~/ode-recordings/00-baseline.pcap ~/ode-recordings/01-universe-1.pcap
```

Short names are followed by leftover memory of the PC. The parser doesn't show it,
but it is in the recordings, which is another reason not to share them.

## Afterwards

- [ ] Stop the simulated node with Ctrl-C and **disconnect the Windows PC**.
- [ ] Quit NMU before the real node is connected again.
- [ ] Make sure that no recording is in this repo.
