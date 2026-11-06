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
echo "========== UZLY: stav, replikační zpoždění a počty dokumentů =========="
# Připojení přímo na každý mongod (shard-lokální admin z init-replset.sh).
# Počty jsou přes count() s readPreference secondaryPreferred, tedy i ze SECONDARY:
# všechny 3 uzly shardu musí mít stejná čísla (= plná replika).
# lag = optime PRIMARY − optime uzlu; optime PRIMARY zná uzel z heartbeatu (á 2 s) a na
# nečinném clusteru se posouvá jen no-op zápisem á 10 s, proto se záporná hodnota ořezává na 0.
for RS in 1 2 3; do
  for M in a b c; do
    H="mongo-sh${RS}${M}:27017"
    mongosh --host "$H" -u "${MONGO_ROOT_USER}" -p "${MONGO_ROOT_PASSWORD}" \
      --authenticationDatabase admin --quiet --eval "
      db.getMongo().setReadPref('secondaryPreferred');
      const st = rs.status(), me = st.members.find(m => m.self),
            pr = st.members.find(m => m.stateStr === 'PRIMARY');
      const d = db.getSiblingDB('$APP_DB'), c = n => d.getCollection(n).countDocuments({});
      print('  ' + st.set + '  ' + '$H'.padEnd(18) + me.stateStr.padEnd(10) +
            ' lag ' + (pr ? Math.max(0, (pr.optimeDate - me.optimeDate) / 1000) : '?') + ' s' +
            '   customers ' + c('customers') + ', orders ' + c('orders') +
            ', order_items ' + c('order_items'));
    " 2>/dev/null || echo "  $H  NEDOSTUPNÝ"
  done
done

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
