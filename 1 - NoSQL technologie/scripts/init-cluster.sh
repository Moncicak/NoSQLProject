#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Inicializace celého clusteru přes mongos (sdílí netns mongos1 -> localhost).
# Kroky (vše idempotentní):
#   1) root uživatel (localhost exception, jen pokud ještě neexistuje)
#   2) addShard pro 3 shardy
#   3) enableSharding + kolekce s $jsonSchema validací + shardCollection
#      + aplikační uživatel a uživatel jen pro čtení  (setup-collections.js)
#   4) import dat (jen do prázdné kolekce)
#   5) souhrn
#
# Hesla přicházejí z .env přes proměnné prostředí (nikde nejsou natvrdo).
# -----------------------------------------------------------------------------
set -euo pipefail

MONGOS="localhost:27017"
log() { echo "[init-cluster] $*"; }

# Připojovací flagy (mongoimport i mongosh je akceptují; --quiet přidáváme jen mongosh)
CONN=(--host "$MONGOS" -u "$MONGO_ROOT_USER" -p "$MONGO_ROOT_PASSWORD" --authenticationDatabase admin)

# 1) čekej na mongos (aktivní čekání na podmínku)
until mongosh --quiet --host "$MONGOS" --eval 'db.adminCommand("ping").ok' >/dev/null 2>&1; do
  log "čekám na mongos ..."
  sleep 2
done

# 2) root uživatel – idempotentně
if mongosh "${CONN[@]}" --quiet --eval 'quit(0)' >/dev/null 2>&1; then
  log "root uživatel už existuje."
else
  log "vytvářím root uživatele (localhost exception) ..."
  mongosh --quiet --host "$MONGOS" <<EOF
db.getSiblingDB("admin").createUser({
  user: "${MONGO_ROOT_USER}",
  pwd:  "${MONGO_ROOT_PASSWORD}",
  roles: [ { role: "root", db: "admin" } ]
});
print("root vytvořen.");
EOF
fi

# 3) přidání shardů – idempotentně
log "přidávám shardy ..."
mongosh "${CONN[@]}" --quiet <<'EOF'
const shards = [
  "shard1rs/mongo-sh1a:27017,mongo-sh1b:27017,mongo-sh1c:27017",
  "shard2rs/mongo-sh2a:27017,mongo-sh2b:27017,mongo-sh2c:27017",
  "shard3rs/mongo-sh3a:27017,mongo-sh3b:27017,mongo-sh3c:27017"
];
const have = db.adminCommand({ listShards: 1 }).shards.map(s => s._id);
for (const conn of shards) {
  const id = conn.split("/")[0];
  if (have.includes(id)) { print("[shard] " + id + " už je v clusteru."); continue; }
  db.adminCommand({ addShard: conn });
  print("[shard] " + id + " přidán.");
}
EOF

# 4) sharding + validace kolekcí + aplikační uživatel a uživatel jen pro čtení
log "nastavuji sharding, validaci a uživatele ..."
mongosh "${CONN[@]}" --quiet --file /scripts/setup-collections.js

# 5) import dat – jen do prázdné kolekce (idempotence)
import_coll() {
  local coll="$1" file="$2" fields="$3" n
  n=$(mongosh "${CONN[@]}" --quiet --eval \
      "db.getSiblingDB('${MONGO_APP_DB}').getCollection('${coll}').estimatedDocumentCount()")
  n=$(echo "$n" | tr -dc '0-9'); n=${n:-0}
  if [ "$n" -gt 0 ]; then
    log "kolekce ${coll} už obsahuje ${n} dok. – import přeskočen."
    return
  fi
  log "importuji ${coll} (typovaně dle ${fields##*/}) ..."
  # tail -n +2 přeskočí hlavičku; typy určuje --fieldFile (--columnsHaveTypes),
  # --ignoreBlanks vynechá prázdné hodnoty (např. nedoručené objednávky).
  tail -n +2 "$file" | mongoimport "${CONN[@]}" \
    --db "$MONGO_APP_DB" --collection "$coll" \
    --type csv --columnsHaveTypes --fieldFile "$fields" \
    --ignoreBlanks --numInsertionWorkers 4
}

import_coll customers   /import/customers.csv   /scripts/fields/customers.fields
import_coll orders      /import/orders.csv      /scripts/fields/orders.fields
import_coll order_items /import/order_items.csv /scripts/fields/order_items.fields

# 6) souhrn
mongosh "${CONN[@]}" --quiet --eval "
const d = db.getSiblingDB('${MONGO_APP_DB}');
print('--- Souhrn ---');
['customers','orders','order_items'].forEach(c =>
  print('  ' + c + ': ' + d.getCollection(c).estimatedDocumentCount() + ' dok.'));
"

log "cluster inicializován – hotovo."
