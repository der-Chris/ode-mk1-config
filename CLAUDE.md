# Rules for working in this repo

Unofficial tool that finds an Enttec ODE Mk1 and changes its IP address. Read
README.md, PROTOCOL.md, odeconf.py and the tests before changing anything.
The maintainer's node is in live use and has to keep working.

## The real node

- Never send `ESCP`, `ESZZ` or any other command to it. That includes running
  `--write` or `--restart`. Give the maintainer the exact command, say what it
  does, and let them run it.
- Allowed: the search (`python3 odeconf.py`) and dry runs without `--write`.
- Never try unknown packet headers or guessed settings bytes.
- No factory reset, recovery or firmware commands at all.
- Don't loosen `is_known_setup()` without recorded evidence.

## Sources

- Use only public documents, network traffic from the maintainer's own device, and
  [NMUCompat](https://github.com/2bbb/NMUCompat) (MIT license).
- Mark what comes only from NMUCompat as "Reported" in the docs. It doesn't count as
  recorded evidence for `is_known_setup()`.
- Don't decompile or disassemble NMU or EMU.
- Don't copy code from Wireshark (GPL) or OLA.

## Private data

- Keep these out of Git: Enttec software, `.pcap` files, real MAC addresses, host
  names and private email addresses. Check the staged diff before every commit.
- Use a made-up MAC address in examples and tests: `00:50:c2:00:00:01`.
- Save network recordings outside this repo.

## Code and docs

- Standard library only, Python 3.8 or later.
- Every change needs tests. They use a simulated node, never the real one:
  `python3 -m unittest discover tests`
- In the docs, separate what was observed from what is assumed.

## Git

- Work on a branch and show the diff.
- Don't push or publish anything until the maintainer says so.
