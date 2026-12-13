# Short commands used in the demo video.  source demo/env.sh
API=${API:-http://localhost:8000}
_post() {
  if [ -n "$2" ]; then curl -s -X POST "$API$1" -H 'content-type: application/json' -d "$2"
  else curl -s -X POST "$API$1"; fi
}

pay() {
  _post /v1/decisions "@demo/payloads/$1.json" | tee demo/out/last.json | python demo/show.py decision
}
chargeback() {
  _post "/v1/decisions/$(jq -r .decision_id demo/out/last.json)/outcome" '{"status": "charged_back"}' >/dev/null && echo "recorded"
}
label() {
  _post /v1/feedback "{\"decision_id\": \"$(jq -r .decision_id demo/out/last.json)\", \"label\": \"$1\", \"source\": \"analyst\"}" >/dev/null && echo "recorded"
}
history() {
  sleep 0.2; grep "$(jq -r .decision_id demo/out/last.json)" demo/out/decisions.jsonl | jq -s . | python demo/show.py history
}
rules() {
  if [ "$1" = load ]; then
    cp "$2"/* demo/out/rules/ && _post /v1/rules/reload | python demo/show.py reload
  else
    curl -s "$API/v1/rules" | python demo/show.py rules
  fi
}
valkey() { _post "/demo/valkey/$1" | jq -r '"feature store: " + .valkey'; }
