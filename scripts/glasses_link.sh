#!/usr/bin/env bash
# Keep the phone (glasses bridge app) linked to the Helix server on this Mac over WIRELESS debugging.
# Every 5 s: if the phone is not connected, find it via mDNS (_adb-tls-connect) and reconnect; then make sure
# the app's http://localhost:8000 on the phone maps to the server on the Mac (default port 8001).
# Needs: phone and Mac on the same Wi-Fi, Wireless debugging ON on the phone (paired once in Developer options).
# Usage: scripts/glasses_link.sh [mac_port]      (Ctrl-C to stop)
ADB="${ADB:-$HOME/Library/Android/sdk/platform-tools/adb}"
PORT="${1:-8001}"
last=""
while true; do
  dev=$("$ADB" devices | awk 'NR>1 && $2=="device" {print $1; exit}')
  if [ -z "$dev" ]; then
    svc=$("$ADB" mdns services 2>/dev/null | awk '/_adb-tls-connect/ {print $NF; exit}')
    if [ -n "$svc" ]; then "$ADB" connect "$svc" >/dev/null 2>&1; fi
    state="phone not connected (wireless debugging on? same Wi-Fi?)"
  else
    if ! "$ADB" -s "$dev" reverse --list 2>/dev/null | grep -q "tcp:8000 tcp:$PORT"; then
      "$ADB" -s "$dev" reverse tcp:8000 "tcp:$PORT" >/dev/null 2>&1
    fi
    state="linked: phone localhost:8000 -> Mac :$PORT ($dev)"
  fi
  if [ "$state" != "$last" ]; then echo "$(date +%H:%M:%S) $state"; last="$state"; fi
  sleep 5
done
