#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Jednorázová služba kibana-setup – startuje po service_healthy služby kibana.
#   1) časové pásmo zobrazení v Kibaně = UTC (časy letů jsou místní časy letišť
#      uložené bez pásma, viz pipeline flights-*.conf)
#   2) import uložených objektů (data views, vizualizace, dashboard) z results/*.ndjson
#      přes POST /api/saved_objects/_import?overwrite=true
# Idempotentní: nastavení se jen přepíše, import s overwrite=true nahradí objekty
# se stejným ID (nic se neduplikuje).
# -----------------------------------------------------------------------------
set -euo pipefail

KB="http://kibana:5601"
AUTH=(-u "elastic:${ELASTIC_PASSWORD}" -H "kbn-xsrf: kibana-setup")
log() { echo "[kibana-setup] $*"; }

# 1) nastavení Kibany
curl -sS -f "${AUTH[@]}" -H 'Content-Type: application/json' \
  -X POST "$KB/api/kibana/settings" \
  -d '{"changes":{"dateFormat:tz":"UTC"}}' >/dev/null
log "nastaveno dateFormat:tz = UTC"

# 2) import uložených objektů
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
