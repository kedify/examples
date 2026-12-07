#!/bin/sh
# Run in the fixture's redis container. Both triggers get the same finite input.
set -eu
toggle() {
    if [ "$1" = 1 ]; then
        redis-cli -e RPUSH pulse x >/dev/null
    else
        redis-cli -e DEL pulse >/dev/null
    fi
    printf '{"depth":%s}\n' "$1" > /signal/next
    mv /signal/next /signal/depth
    date -u "+%FT%TZ demand=$1"
}
trap 'toggle 0' EXIT
toggle 0
for quiet in 26 28 27 26 28; do
    toggle 1
    sleep 34
    toggle 0
    sleep "$quiet"
done
toggle 1
sleep 34
