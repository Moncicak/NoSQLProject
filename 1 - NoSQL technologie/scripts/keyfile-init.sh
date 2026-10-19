#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Vygeneruje sdílený keyfile pro interní autentizaci uzlů clusteru.
# Klíč NENÍ v repu – vzniká až při startu do pojmenovaného volume (mongo-keyfile).
# Idempotentní: pokud už existuje, znovu se negeneruje (aby přežil restart).
# Běží jako root kvůli chown na uid procesu mongod (999).
# -----------------------------------------------------------------------------
set -euo pipefail

KEYFILE="/keyfile/mongodb-keyfile"

if [ -s "$KEYFILE" ]; then
  echo "[keyfile-init] keyfile už existuje – přeskočeno (idempotence)."
else
  echo "[keyfile-init] generuji nový keyfile ..."
  # 756 náhodných bajtů -> base64 (~1008 znaků, v povoleném rozsahu 6–1024).
  head -c 756 /dev/urandom | base64 | tr -d '\n' > "$KEYFILE"
fi

# mongod vyžaduje práva max 600 a čitelnost svým uživatelem (uid 999 = mongodb).
chmod 400 "$KEYFILE"
chown 999:999 "$KEYFILE"
echo "[keyfile-init] hotovo (owner uid 999, perms 400)."
