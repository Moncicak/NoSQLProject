#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Q14 – Simulace výpadku uzlů jednoho shardu (spouští se na HOSTITELI z adresáře
# "1 - NoSQL technologie", protože zastavuje/spouští kontejnery):
#     bash scripts/failover-demo.sh            # výchozí shard2rs
#     bash scripts/failover-demo.sh 3          # shard3rs
#
# Výpadek = `docker compose kill` (SIGKILL, tvrdý pád bez předání role PRIMARY),
# tj. realistická havárie; po startu se uzel obnoví z WiredTiger žurnálu.
#
# Průběh:  PŘED → výpadek PRIMARY (volba nového, zápis/čtení fungují)
#          → výpadek 2. uzlu (bez většiny: zápis selže; čtení ze SECONDARY projde
#            jen s readConcern "available")
#          → obnovení (uzly se vrátí jako SECONDARY a dorovnají replikaci) → úklid
# Mongo příkazy běží uvnitř kontejneru mongos1 (mongosh), skript jen orchestruje.
# -----------------------------------------------------------------------------
set -euo pipefail
cd "$(dirname "$0")/.."

S="${1:-2}"
RS="shard${S}rs"
MEMBERS=("mongo-sh${S}a" "mongo-sh${S}b" "mongo-sh${S}c")

h() { printf '\n========== %s ==========\n' "$*"; }

# mongosh v kontejneru mongos1; $1 = cíl (mongos | host:port uzlu), $2 = krok, další = env
q() {
  local target="$1" step="$2"; shift 2
  local envs=() e
  for e in "$@"; do envs+=(-e "$e"); done
  docker compose exec -T "${envs[@]}" -e TARGET="$target" mongos1 bash -c '
    if [ "$TARGET" = mongos ]; then H=localhost:27017; DB="$MONGO_APP_DB"; else H="$TARGET"; DB=admin; fi
    mongosh --quiet --host "$H" -u "$MONGO_ROOT_USER" -p "$MONGO_ROOT_PASSWORD" \
      --authenticationDatabase admin "$DB" \
      --file /scripts/queries/_fmt.js --file "/scripts/queries/q14/'"$step"'.js"'
}

primary_of_rs() {
  local m
  for m in "${MEMBERS[@]}"; do
    docker compose exec -T -e M="$m" mongos1 bash -c 'mongosh --quiet --host "$M:27017" \
      -u "$MONGO_ROOT_USER" -p "$MONGO_ROOT_PASSWORD" --authenticationDatabase admin \
      --eval "print((db.hello().primary || \"\").split(\":\")[0])"' 2>/dev/null && return
  done
}

h "0) PŘED výpadkem – stav $RS"
q mongos cleanup >/dev/null          # zbytky případného přerušeného běhu
q "${MEMBERS[0]}:27017" rs-status
PRIMARY=$(primary_of_rs | tr -d '\r')
mapfile -t OTHERS < <(printf '%s\n' "${MEMBERS[@]}" | grep -vx "$PRIMARY")
read -r ORDER_ID ORDER_ID2 < <(q mongos pick-id SHARD="$RS" | tr -d '\r')
echo "PRIMARY = $PRIMARY, testovací objednávky $ORDER_ID a $ORDER_ID2 se směrují na $RS"

h "1) VÝPADEK PRIMARY: docker compose kill $PRIMARY"
docker compose kill "$PRIMARY"
q "${OTHERS[0]}:27017" wait-primary
q "${OTHERS[0]}:27017" rs-status
echo "--- zápis (w:majority) a čtení během výpadku 1 uzlu:"
q mongos write ORDER_ID="$ORDER_ID"
q mongos read  ORDER_ID="$ORDER_ID" RP=primary

h "2) VÝPADEK DRUHÉHO UZLU – zbývá 1 z 3 (bez většiny)"
NEWPRIM=$(docker compose exec -T -e M="${OTHERS[0]}" mongos1 bash -c 'mongosh --quiet --host "$M:27017" \
  -u "$MONGO_ROOT_USER" -p "$MONGO_ROOT_PASSWORD" --authenticationDatabase admin \
  --eval "print(db.hello().isWritablePrimary)"' | tr -d '\r')
# vypneme toho, kdo je aktuálně PRIMARY, ať je efekt jednoznačný
if [ "$NEWPRIM" = "true" ]; then STOP2="${OTHERS[0]}"; LEFT="${OTHERS[1]}"; else STOP2="${OTHERS[1]}"; LEFT="${OTHERS[0]}"; fi
echo "docker compose kill $STOP2"
docker compose kill "$STOP2"
q "$LEFT:27017" wait-no-primary
q "$LEFT:27017" rs-status
echo "--- zápis bez většiny (očekávané selhání) a čtení:"
q mongos write ORDER_ID="$ORDER_ID2"
q mongos read  ORDER_ID="$ORDER_ID" RP=primary
q mongos read  ORDER_ID="$ORDER_ID" RP=secondaryPreferred
q mongos read  ORDER_ID="$ORDER_ID" RP=secondaryPreferred RC=available

h "3) OBNOVENÍ: docker compose start $PRIMARY $STOP2"
docker compose start "$PRIMARY" "$STOP2"
q "$LEFT:27017" wait-healthy
q "$LEFT:27017" rs-status
echo "--- dorovnání replikace (vrácené uzly dotahují oplog od PRIMARY):"
q "$LEFT:27017" wait-synced
echo "--- je zápis z kroku 1 na všech uzlech (dorovnání replikace)?"
for m in "${MEMBERS[@]}"; do q "$m:27017" member-has ORDER_ID="$ORDER_ID"; done

h "4) ÚKLID"
q mongos cleanup ORDER_ID="$ORDER_ID"
