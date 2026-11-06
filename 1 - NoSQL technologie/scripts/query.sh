#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Spuštění jednoho dotazu z queries.txt UVNITŘ kontejneru mongos1:
#     docker compose exec mongos1 bash /scripts/query.sh 3
# Dotaz N leží v scripts/queries/qNN.js; _fmt.js jen přidává helper row()
# pro kompaktní výpis (1 dokument = 1 řádek).
# Přihlašuje se jako root z .env (dotazy 11–15 potřebují clusterové role).
# -----------------------------------------------------------------------------
set -euo pipefail
: "${1:?Použití: query.sh <číslo dotazu 1-13 nebo 15> (dotaz 14 = scripts/failover-demo.sh na hostiteli)}"
N=$(printf "%02d" "$((10#$1))")
exec mongosh --host localhost:27017 --quiet \
  -u "$MONGO_ROOT_USER" -p "$MONGO_ROOT_PASSWORD" --authenticationDatabase admin \
  "${MONGO_APP_DB:-eshop}" --file /scripts/queries/_fmt.js --file "/scripts/queries/q${N}.js"
