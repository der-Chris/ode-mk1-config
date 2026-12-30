#!/usr/bin/env python3
"""Compare the node with a saved baseline, to notice unwanted changes.

  python3 check_node.py --save FILE     save the node's current state
  python3 check_node.py --compare FILE  compare the node with that state

Sends only questions: the search (ESPP) and a standard ArtPoll. It never sends
settings or a restart. MAC addresses are masked in the output and in the file.
"""
import argparse
import sys
import time

import odeconf
from artnet import ARTNET_PORT, ARTPOLL, artnet_state


def search_state(ip, reply):
    parts = odeconf.masked(reply).split(" ")
    parts[23] = "??"  # varies on its own, reason unknown (see PROTOCOL.md)
    return ["ip: " + ip, "search reply: " + " ".join(parts)]


def ask_artnet(sock, ip, tries=3):
    for _ in range(tries):
        sock.sendto(ARTPOLL, (ip, ARTNET_PORT))
        end = time.time() + 1
        while (left := end - time.time()) > 0:
            sock.settimeout(left)
            try:
                data, addr = sock.recvfrom(2048)
            except OSError:  # includes the timeout
                break
            state = artnet_state(data)
            if addr[0] == ip and state:
                return state
    return None


def read_state(iface):
    socks = []
    try:
        try:
            for port in (odeconf.POLL_PORT, odeconf.COMMAND_PORT, ARTNET_PORT):
                socks.append(odeconf.open_socket(port, iface))
        except OSError as e:
            sys.exit(f"Can't open the network ports ({e.strerror}). Quit NMU and lighting software.")
        try:
            nodes = odeconf.discover(socks[0], socks[1])
            if len(nodes) != 1:
                sys.exit(f"Found {len(nodes)} nodes instead of one. Nothing checked.")
            (ip, reply), = nodes.values()
            artnet = ask_artnet(socks[2], ip)
        except OSError as e:
            sys.exit(f"Can't reach the node ({e.strerror}). Nothing checked.")
    finally:
        for s in socks:
            s.close()
    if not artnet:
        sys.exit("The node didn't answer ArtPoll. Nothing checked.")
    return search_state(ip, reply) + artnet


def main(argv=None):
    p = argparse.ArgumentParser(description="Notice changes in the node (sends no settings)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--save", metavar="FILE", help="save the current state; never overwrites")
    g.add_argument("--compare", metavar="FILE", help="compare with a saved state")
    p.add_argument("--near", metavar="IP", default="2.0.0.1", help="as in odeconf.py")
    p.add_argument("--interface", metavar="NAME", help="as in odeconf.py")
    a = p.parse_args(argv)
    saved = None
    if a.compare:
        try:
            with open(a.compare, encoding="ascii") as f:
                saved = f.read().splitlines()
        except (OSError, UnicodeDecodeError) as e:
            sys.exit(f"Can't read the baseline: {e}")

    state = read_state(a.interface or odeconf.find_interface(a.near))
    if a.save:
        try:
            with open(a.save, "x", encoding="ascii") as f:
                f.write("\n".join(state) + "\n")
        except OSError as e:
            sys.exit(f"Can't save the baseline: {e}")
        print("\n".join(state))
        print("Baseline saved.")
        return
    if state != saved:
        for line in saved:
            if line not in state:
                print("before:", line)
        for line in state:
            if line not in saved:
                print("now:   ", line)
        sys.exit("CHANGED - stop here and don't save anything else.")
    print("SAME - the node matches the baseline.")


if __name__ == "__main__":
    main()
