#!/usr/bin/env bash
# Builds the container, boots it, and checks the unit. Each check is named after what it shows.
# Usage: deploy/systemd/test/run.sh [docker|podman]
set -uo pipefail
cd "$(dirname "$0")/../../.."
engine=${1:-podman} name=hearth-systemd-test failed=0
check() { if [ "$2" = "$3" ]; then echo "PASS  $1"; else echo "FAIL  $1: got '$2', not '$3'"; failed=1; fi; }
root() { "$engine" exec "$name" "$@"; }
as() { local user=$1; shift; "$engine" exec -u "$user" -e HOME="/home/$user" -w "/home/$user" "$name" "$@"; }
main() { as "$1" /opt/hearth/bin/hearth status --json | python3 -c '
import json, sys
main = json.load(sys.stdin)["agents"][0]["main"]
print(main["session"] if main["running"] else "down")'; }
settle() { for _ in $(seq 60); do got=$(main "$1"); [ "$got" != down ] && break; sleep 0.5; done; echo "$got"; }

"$engine" build -q -f deploy/systemd/test/Containerfile -t "$name" . >/dev/null || exit 1
trap '"$engine" rm -f "$name" >/dev/null; "$engine" rmi "$name" >/dev/null' EXIT
"$engine" run -d --privileged --name "$name" "$name" >/dev/null || exit 1
sleep 3
for user in ash wren; do
  as "$user" /opt/hearth/bin/hearth agent add "$user" >/dev/null
  root systemctl start "hearth@$user"
done
ash=$(settle ash) wren=$(settle wren)

check "the session runs as the agent's own user" \
  "$(root sh -c "ps -o user= -p \$(pgrep -u ash -f __session)")" ash
check "another agent can't read an agent's home" "$(as wren ls /home/ash 2>/dev/null; echo $?)" 2

pid=$(root pgrep -u ash -f __session)
root systemctl restart hearth@ash
sleep 3
check "restarting the unit leaves the main conversation running" "$(main ash) $(root pgrep -u ash -f __session)" "$ash $pid"

as ash sh -c "mkdir -p fake/typed && echo hello > fake/typed/$ash"
sleep 2
root pkill -9 -u ash -f __session
root pkill -9 -u ash -f 'hearth keep'
sleep 8
check "both killed, the unit brings the keeper back and the keeper the same conversation" "$(settle ash)" "$ash"
check "and another agent's conversation was left alone" "$(main wren)" "$wren"
exit $failed
