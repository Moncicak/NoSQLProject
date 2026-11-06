#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Jednorázová služba kibana-setup – startuje po service_healthy služby kibana.
#   import uložených objektů (data views, vizualizace, dashboard) z results/*.ndjson
#   přes POST /api/saved_objects/_import?overwrite=true
#   (časové pásmo UTC je nastavené v kibana.yml přes uiSettings.overrides)
# Idempotentní: import s overwrite=true nahradí objekty
# se stejným ID (nic se neduplikuje).
# -----------------------------------------------------------------------------
set -euo pipefail

KB="http://kibana:5601"
AUTH=(-u "elastic:${ELASTIC_PASSWORD}" -H "kbn-xsrf: kibana-setup")
log() { echo "[kibana-setup] $*"; }

# import uložených objektů
shopt -s nullglob
files=(/results/*.ndjson)
if [ ${#files[@]} -eq 0 ]; then
  log "v results/ není žádný .ndjson – import přeskočen."
  exit 0
fi
for f in "${files[@]}"; do
  resp=$(curl -sS -f "${AUTH[@]}" -X POST "$KB/api/saved_objects/_import?overwrite=true" \
         -F "file=@${f}")
  if echo "$resp" | grep -q '"success":true'; then
    log "import ${f##*/}: OK ($(echo "$resp" | grep -o '"successCount":[0-9]*'))"
  else
    log "import ${f##*/} SELHAL: $resp"
    exit 1
  fi
done
log "hotovo."
