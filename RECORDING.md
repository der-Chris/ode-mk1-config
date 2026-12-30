# Recording what NMU sends

Goal: find out what the six settings bytes at the end of `ESCP` mean. Change one
setting at a time in NMU 1.85 for macOS, press save, and record the packet.

**Why this should be safe (observed on one node, firmware 2.2):** NMU 1.85 sent its
commands to port 3333, and the node ignored them there.

**What isn't certain (assumed):** only saving a new IP address was seen to be
ignored. Other settings might be sent differently, or be stored and only take
effect after a power cycle. That's why every save is followed by a power cycle
and a check.

Don't do this shortly before a show. Use only NMU 1.85 for macOS. The port other
versions use is unknown, so with them the settings could really change.

**Safer, if you have a network switch:** connect the computer and node through it.
Once NMU has found the node, unplug the node from the switch and only then save.
The node can't receive anything, while the computer can still record. It's
unknown whether NMU still sends without a node. If it doesn't, use the normal way.

## Stop rules

Stop, save nothing else and keep the recording if:

- the check says `CHANGED`
- NMU sends a command to port 3330 (step 8 prints a line)
- NMU offers a firmware update, factory reset or recovery: always decline
- anything else is unexpected

Don't try to repair the node by saving again in NMU.

## Prepare once

- [ ] Quit NMU, EMU, Lightkey and other lighting software.
- [ ] Write down everything NMU shows for the node now, or take a screenshot. Keep
      it outside this repo.
- [ ] Create a folder outside this repo. The recordings contain the MAC address, so
      don't share or upload them.

```bash
mkdir -p ~/ode-recordings
```

- [ ] Find the node. It must be the only one.

```bash
python3 odeconf.py --interface en11
```

- [ ] Save its current state. This sends only questions: the search and a standard
      `ArtPoll`. It never overwrites an existing baseline.

```bash
python3 check_node.py --interface en11 --save ~/ode-recordings/node-before.txt
```

- [ ] Check that the universe, subnet and direction it prints match what you expect.
- [ ] Power the node off and on, wait 15 seconds, and compare. It must say `SAME`
      before you start.

```bash
python3 check_node.py --interface en11 --compare ~/ode-recordings/node-before.txt
```

## For each recording

Example for `00-baseline`. Use the file name from the table below each time.

- [ ] **1. Check the route.** It must say `en11`. macOS drops it sometimes, for
      example when the node restarts.

```bash
route -n get 255.255.255.255 | grep interface
```

If it doesn't, add it and check again:

```bash
sudo route add -host 255.255.255.255 -interface en11
```

If that says `File exists`, delete the old route first, then add it again:

```bash
sudo route delete -host 255.255.255.255
```

- [ ] **2. Start the recording** in a second terminal window and leave it running.
      Check the file name first: an existing file is overwritten.

```bash
sudo tcpdump -i en11 -s 0 -U -w ~/ode-recordings/00-baseline.pcap 'udp port 3333 or udp port 3330'
```

- [ ] **3. Open NMU** and let it find the node. All settings must be the original
      ones. The IP address must be the node's current one.
- [ ] **4. Change only the one setting** from the table. Write down its exact name
      and value in NMU.
- [ ] **5. Save once.** Write down the time and any message. Wait 10 seconds.
- [ ] **6. Quit NMU**, then stop the recording with Ctrl-C.
- [ ] **7. Is the command in it?** This should print at least one line.

```bash
tcpdump -nn -r ~/ode-recordings/00-baseline.pcap 'udp[8:4] = 0x45534350'
```

- [ ] **8. Did it go to the wrong port?** This must print **no** packet lines. A line
      starting with `reading from file` is fine.

```bash
tcpdump -nn -r ~/ode-recordings/00-baseline.pcap 'dst port 3330 and (udp[8:4] = 0x45534350 or udp[8:4] = 0x45535a5a)'
```

- [ ] **9. Power the node off and on**, and wait 15 seconds.
- [ ] **10. Compare.** Continue only if it says `SAME`. If it says `Nothing checked`,
      wait and repeat it; that is not a pass.

```bash
python3 check_node.py --interface en11 --compare ~/ode-recordings/node-before.txt
```

## Recordings

Always start from the original settings and change one thing. Skip what NMU
doesn't offer, and note that.

| Done | File name | Change in NMU | NMU's name and value | Step 8 empty | Check |
|---|---|---|---|---|---|
| [ ] | `00-baseline` | Nothing, only save | | | |
| [ ] | `01-universe-1` | Universe 1 | | | |
| [ ] | `02-universe-5` | Universe 5 | | | |
| [ ] | `03-subnet-3` | Subnet 3 | | | |
| [ ] | `04-protocol` | Another protocol; one file per protocol | | | |
| [ ] | `05-direction-input` | Input instead of output | | | |
| [ ] | `06-name-short` | Name `ODE` | | | |
| [ ] | `07-baseline-again` | Nothing, only save | | | |

- `00-baseline` comes first because it should contain only the settings the node
  already has. If step 8 prints a line there, stop before changing anything.
- If NMU won't save without a change, note that and don't record a changed setting
  instead. Decide first how to continue.
- Universe 1 and 5 together show whether the number is stored directly. The
  different value for the subnet makes the two easy to tell apart.
- `07-baseline-again` shows whether the packet is the same every time.

## Afterwards

- [ ] Remove the route.

```bash
sudo route delete -host 255.255.255.255
```

- [ ] Compare the node once more after a final power cycle. It must say `SAME`.
- [ ] Test DMX output with a real lamp before the next show.
- [ ] Make sure that no recording is in this repo.
