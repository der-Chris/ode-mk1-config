#!/bin/bash
# startNMU - makes Enttec NMU 1.85 for macOS find the node again, and cleans up.
#
# Double-click it, or run it in the Terminal app:  ./startNMU.command [interface]
# NMU itself is not included. It has to be installed in /Applications.
#
# Observed on one Mac with macOS 26.7.3: NMU's search only reached the network with
# both changes below, and with NMU started from Terminal. Why is not fully known.
#
# While NMU is open, two things are changed (both need your password):
#   1. /etc/hosts: this Mac's own name points to the USB adapter's address
#   2. a route that sends broadcasts to 255.255.255.255 through that adapter
# Both are undone when NMU quits. If this window is closed too early, undo them with:
#   sudo sed -i '' '/# nmu-test$/d' /etc/hosts
#   sudo route delete -host 255.255.255.255

NMU=/Applications/NMU.app/Contents/MacOS/NMU
HOSTS=/etc/hosts
BROADCAST=255.255.255.255
NODES='2.0.0.1 2.0.0.2'   # where to look for a real node
CHANGED=

stop() { echo "STOP: $*" >&2; exit 1; }

address_of() { ifconfig "$1" 2>/dev/null | awk '$1 == "inet" && $2 ~ /^2\./ {print $2; exit}'; }
is_active() { ifconfig "$1" 2>/dev/null | grep -q 'status: active'; }
broadcast_port() { route -n get $BROADCAST 2>/dev/null | awk '/interface:/ {print $2}'; }
first_address() {
    python3 -c 'import socket; print(socket.gethostbyname_ex(socket.gethostname())[2][0])' 2>/dev/null
}

cleanup() {
    trap '' INT
    [ -n "$CHANGED" ] || return
    CHANGED=
    echo
    echo "Undoing the changes (may ask for your password) ..."
    sudo sed -i '' '/# nmu-test$/d' "$HOSTS"
    sudo route -n delete -host $BROADCAST >/dev/null 2>&1
    if grep -q '# nmu-test$' "$HOSTS"; then
        echo "NOT undone: the '# nmu-test' line is still in $HOSTS."
    else
        echo "$HOSTS is clean."
    fi
    if [ "$(broadcast_port)" = "$IFACE" ]; then
        echo "NOT undone: broadcasts still go to $IFACE."
    else
        echo "The broadcast route is removed."
    fi
}
trap cleanup EXIT
trap 'exit 130' INT

# --- Checks. Nothing is changed yet. ---
[ "$(id -u)" -ne 0 ] || stop "Don't use sudo. The script asks for your password itself."
[ "$TERM_PROGRAM" = Apple_Terminal ] || stop "Run this in the Terminal app. Elsewhere macOS may block NMU's search."
[ -x "$NMU" ] || stop "NMU not found at $NMU. It isn't included here: install NMU 1.85 in /Applications."
! pgrep -x NMU >/dev/null || stop "NMU is already open. Quit it first."
[ -z "$(lsof -nP -t -iUDP:3330 -iUDP:3333 2>/dev/null)" ] ||
    stop "Another program uses UDP port 3330 or 3333 (fake_node.py, EMU?). Quit it first."

IFACE=$1
if [ -z "$IFACE" ]; then
    for i in $(ifconfig -l); do
        if [ -n "$(address_of "$i")" ] && is_active "$i"; then
            [ -z "$IFACE" ] || stop "Both $IFACE and $i have a 2.x address. Name one: startNMU.command $i"
            IFACE=$i
        fi
    done
fi
[ -n "$IFACE" ] || stop "No connected adapter with a 2.x address. Check the cable and the fixed address."
ADDRESS=$(address_of "$IFACE")
[ -n "$ADDRESS" ] || stop "$IFACE has no 2.x address."
is_active "$IFACE" || stop "$IFACE has no link. Check the cable."

NAME=$(hostname)
case $NAME in '' | *[!A-Za-z0-9.-]*) stop "Unexpected computer name: $NAME" ;; esac
echo "Adapter: $IFACE, address $ADDRESS"

# --- The two changes ---
sudo -v || stop "No administrator rights. Nothing was changed."
CHANGED=yes
sudo sed -i '' '/# nmu-test$/d' "$HOSTS" || stop "Can't edit $HOSTS."
[ -z "$(tail -c 1 "$HOSTS")" ] || echo | sudo tee -a "$HOSTS" >/dev/null
echo "$ADDRESS $NAME # nmu-test" | sudo tee -a "$HOSTS" >/dev/null || stop "Can't edit $HOSTS."

sudo route -n delete -host $BROADCAST >/dev/null 2>&1
sudo route -n add -host $BROADCAST -interface "$IFACE" >/dev/null

for _ in 1 2 3 4 5; do
    [ "$(first_address)" = "$ADDRESS" ] && break
    sleep 1
done
[ "$(first_address)" = "$ADDRESS" ] || stop "This Mac's name doesn't lead to $ADDRESS."
[ "$(broadcast_port)" = "$IFACE" ] || stop "Broadcasts don't go to $IFACE."
echo "Name and route are set."

# --- Is a real node on the cable? Its MAC address starts with 00:50:c2. ---
# A node at an address that isn't in NODES can be missed.
for ip in $NODES; do ping -c 1 -t 1 "$ip" >/dev/null 2>&1; done
if arp -an -i "$IFACE" | grep -qiE 'at 0?0:50:c2:'; then
    echo
    echo "WARNING: a real ODE is on this cable. Only use Discovery, never Configure or Save."
    read -r -p "Press Return to start NMU, or type n to cancel: " answer || exit 1
    case $answer in [nN]*) exit 0 ;; esac
fi

echo "Starting NMU. Keep this window open until NMU has quit."
trap : INT      # Ctrl-C now ends NMU, and the cleanup still runs
"$NMU"
