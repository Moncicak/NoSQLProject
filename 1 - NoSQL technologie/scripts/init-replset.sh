#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Inicializace jednoho replica setu (config RS i datové shardy sdílí tento skript).
# Spouští se v kontejneru, který SDÍLÍ síťový namespace prvního člena RS
# (network_mode: service:<uzel>), takže se připojuje přes localhost a platí
# "localhost exception" – rs.initiate lze spustit i bez existujících uživatelů.
#
# Vstup (env):
#   RS_NAME      – jméno replica setu (cfgrs / shard1rs / ...)
#   RS_MEMBERS   – čárkou oddělený seznam host:port členů
#   RS_CONFIGSVR – "true" pro config server RS (jinak nenastaveno)
#   MONGO_ROOT_USER / MONGO_ROOT_PASSWORD – jen u datových shardů: shard-lokální
#                  admin (viz krok 4)
#
# Idempotentní: pokud je RS už inicializován (nebo cluster už zabezpečen),
# skript to detekuje a nic nedělá.
# -----------------------------------------------------------------------------
set -euo pipefail

: "${RS_NAME:?RS_NAME musí být nastaveno}"
: "${RS_MEMBERS:?RS_MEMBERS musí být nastaveno}"
CONFIGSVR="${RS_CONFIGSVR:-false}"

log() { echo "[init-${RS_NAME}] $*"; }

# 1) aktivní čekání na lokální mongod (ne pevný sleep – čeká se na PODMÍNKU)
until mongosh --quiet --host localhost:27017 --eval 'db.adminCommand("ping").ok' >/dev/null 2>&1; do
  log "čekám na lokální mongod ..."
  sleep 2
done

# 2) sestav pole members: [{_id:0,host:"..."},{_id:1,host:"..."},...]
MEMBERS_JSON=$(awk -F, '{for(i=1;i<=NF;i++){printf "%s{_id:%d,host:\"%s\"}",(i>1?",":""),i-1,$i}}' <<< "$RS_MEMBERS")

# 3) idempotentní rs.initiate + počkání na PRIMARY (pouze při čerstvé inicializaci)
mongosh --quiet --host localhost:27017 <<EOF
try {
  rs.status();
  print("[init-${RS_NAME}] replica set už inicializován – přeskočeno.");
} catch (e) {
  if (e.codeName === "NotYetInitialized") {
    var cfg = { _id: "${RS_NAME}", members: [ ${MEMBERS_JSON} ] };
    if ("${CONFIGSVR}" === "true") { cfg.configsvr = true; }
    rs.initiate(cfg);
    print("[init-${RS_NAME}] rs.initiate proveden, čekám na volbu PRIMARY ...");
    while (!db.hello().isWritablePrimary) { sleep(500); }
    print("[init-${RS_NAME}] PRIMARY připraven.");
  } else if (e.code === 13 || e.codeName === "Unauthorized") {
    // localhost exception uzavřena => uživatelé už existují => cluster běží
    print("[init-${RS_NAME}] cluster už zabezpečen – přeskočeno.");
  } else {
    throw e;
  }
}
EOF

# 4) shard-lokální administrátor (jen datové shardy).
#    Uživatelé vytvoření přes mongos se ukládají na config servery – shard sám žádného
#    uživatele nemá, takže by na něm zůstala otevřená localhost exception. Vytvořením
#    lokálního uživatele se uzavře; zároveň slouží k údržbě/diagnostice přímo na shardu
#    (rs.status(), simulace výpadku). Config RS ho nepotřebuje – root tam vzniká přes mongos.
if [ "$CONFIGSVR" != "true" ] && [ -n "${MONGO_ROOT_USER:-}" ]; then
  mongosh --quiet --host localhost:27017 <<'JS'
const rsName = process.env.RS_NAME;
try {
  db.getSiblingDB("admin").createUser({
    user: process.env.MONGO_ROOT_USER,
    pwd:  process.env.MONGO_ROOT_PASSWORD,
    roles: [ { role: "root", db: "admin" } ]
  });
  print("[init-" + rsName + "] shard-lokální admin vytvořen.");
} catch (e) {
  if (e.code === 13 || e.codeName === "Unauthorized") {
    // localhost exception už uzavřena => uživatel existuje
    print("[init-" + rsName + "] shard-lokální admin už existuje – přeskočeno.");
  } else {
    throw e;
  }
}
JS
fi

log "hotovo."
