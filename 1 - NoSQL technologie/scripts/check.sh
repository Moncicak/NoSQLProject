#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Kontrolní skript – stav clusteru a rozložení dat na shardech.
# Spouští se UVNITŘ kontejneru (nezávisle na OS hosta):
#     docker compose exec mongos1 bash /scripts/check.sh
# Přihlašovací údaje bere z proměnných prostředí kontejneru mongos1 (z .env).
# -----------------------------------------------------------------------------
set -euo pipefail

MONGOS="localhost:27017"
APP_DB="${MONGO_APP_DB:-eshop}"
CONN=(--host "$MONGOS" -u "${MONGO_ROOT_USER}" -p "${MONGO_ROOT_PASSWORD}" \
      --authenticationDatabase admin --quiet)

echo "=================== STAV CLUSTERU ==================="
mongosh "${CONN[@]}" --eval '
print("mongos verze: " + db.version());
const shards = db.adminCommand({ listShards: 1 }).shards;
print("\nShardy (" + shards.length + "):");
shards.forEach(s => print("  - " + s._id + "  ->  " + s.host));
const bal = sh.getBalancerState();
print("\nBalancer aktivní: " + bal);
'

echo
echo "============ POČTY ZÁZNAMŮ A ROZLOŽENÍ ============="
mongosh "${CONN[@]}" --eval "
const d = db.getSiblingDB('$APP_DB');
['customers','orders','order_items'].forEach(function(c){
  print('\n### ' + c + ' – celkem ' + d.getCollection(c).estimatedDocumentCount() + ' dok. ###');
  printjson(d.getCollection(c).getShardDistribution());
});
"

echo
echo "=========== \$shardedDataDistribution (per shard) ==========="
mongosh "${CONN[@]}" --eval "
db.getSiblingDB('admin').aggregate([{ \$shardedDataDistribution: {} }]).forEach(function(x){
  print('\nNamespace: ' + x.ns);
  x.shards.forEach(function(s){
    print('  ' + s.shardName + ': ' + s.numOwnedDocuments + ' dok., ' +
          'orphan ' + s.numOrphanedDocs + ', velikost ' + s.ownedSizeBytes + ' B');
  });
});
"

echo
echo "=================== sh.status() ===================="
mongosh "${CONN[@]}" --eval "sh.status()"
