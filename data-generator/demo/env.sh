# Short commands used in the demo video.  source demo/env.sh
fanin() { python demo/fanin.py data/demo "$@"; }
send() {
  fraudgen replay data/demo --limit "${1:-1000}" --post "${API:-http://localhost:8000}/v1/decisions" 2>/dev/null \
    | jq -r .decision.decision | sort | uniq -c | awk -v n="${1:-1000}" 'BEGIN{printf "%s payments sent\n", n} {printf "  %-8s %s\n", ($2=="allow"?"approved":$2), $1}'
}
