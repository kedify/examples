set -eu
produce() {
    keys="$1"
    shift
    for wait in "$@"; do
        sleep "$wait"
        for key in $keys; do
            redis-cli rpush "$key" $(seq 1 36) >/dev/null
            printf '%s %s burst\n' "$(date -u +%T)" "$key"
        done
    done
}
produce 'warm always' 10 140 205 138 201 &
irregular=$!
produce 'regular' 10 146 146 146 146 &
regular=$!
wait "$irregular"
wait "$regular"
