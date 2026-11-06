#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Jednorázová služba es-setup – nastavení zabezpečení Elasticsearch.
# Startuje po service_healthy služby elasticsearch. Vše je idempotentní
# (PUT/POST na stejné hodnoty lze opakovat bez vedlejších efektů).
#
#   1) heslo uživatele elastic   = ELASTIC_PASSWORD (z .env)
#   2) heslo uživatele kibana_system = KIBANA_SYSTEM_PASSWORD
#   3) role logstash_writer: zápis JEN do indexů flights, airports, airlines
#      + správa index šablon (Logstash je instaluje: manage_template => true)
#   4) uživatel LOGSTASH_WRITER_USER s touto rolí
#
# Přihlašuje se jako elastic heslem ELASTIC_PASSWORD: Elasticsearch ho při prvním
# startu nastaví jako bootstrap heslo (proměnná ELASTIC_PASSWORD v kontejneru ES).
# -----------------------------------------------------------------------------
set -euo pipefail

ES="http://elasticsearch:9200"
log() { echo "[es-setup] $*"; }

# curl s autentizací; selže při HTTP >= 400 a vypíše odpověď serveru
api() {
  local method="$1" path="$2" body="${3:-}" resp code
  resp=$(curl -sS -w '\n%{http_code}' -u "elastic:${ELASTIC_PASSWORD}" -X "$method" "$ES$path" \
         -H 'Content-Type: application/json' ${body:+-d "$body"})
  code="${resp##*$'\n'}"
  if [ "$code" -ge 400 ]; then
    log "CHYBA $method $path -> HTTP $code: ${resp%$'\n'*}"
    exit 1
  fi
  log "$method $path -> HTTP $code"
}

# 0) čekání na podmínku: cluster odpovídá a je alespoň yellow (ne pevný sleep)
until curl -s -u "elastic:${ELASTIC_PASSWORD}" \
      "$ES/_cluster/health?wait_for_status=yellow&timeout=5s" | grep -Eq '"status":"(green|yellow)"'; do
  log "čekám na Elasticsearch ..."
  sleep 2
done

# 1) + 2) hesla vestavěných uživatelů
api POST /_security/user/elastic/_password "{\"password\":\"${ELASTIC_PASSWORD}\"}"
api POST /_security/user/kibana_system/_password "{\"password\":\"${KIBANA_SYSTEM_PASSWORD}\"}"

# 3) role pro Logstash – princip nejmenších oprávnění
api PUT /_security/role/logstash_writer '{
  "cluster": ["monitor", "manage_index_templates"],
  "indices": [
    {
      "names": ["flights", "airports", "airlines"],
      "privileges": ["create_index", "index", "view_index_metadata"]
    }
  ]
}'

# 4) uživatel Logstashe (PUT na existujícího uživatele jen aktualizuje heslo a role)
api PUT "/_security/user/${LOGSTASH_WRITER_USER}" "{
  \"password\": \"${LOGSTASH_WRITER_PASSWORD}\",
  \"roles\": [\"logstash_writer\"],
  \"full_name\": \"Logstash – import dat\"
}"

log "zabezpečení nastaveno – hotovo."
