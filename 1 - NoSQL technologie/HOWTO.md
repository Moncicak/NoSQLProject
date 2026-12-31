# HOWTO – nasazení 1. části (MongoDB sharded cluster)

Popis řešení je v [README.md](README.md), dotazy v [queries.txt](queries.txt).

## Požadavky

| | Minimum | Otestováno |
|---|---|---|
| Platforma | x86_64 (Linux, Windows/macOS s Docker Desktop) | Fedora 43, jádro Linux 7.0.10, x86_64, 16 CPU |
| RAM | **16 GB** (součet limitů kontejnerů 13 GB, skutečná spotřeba ~3,5 GB) | 60 GB |
| Docker | Docker Engine 24+ s Compose v2 (podpora `depends_on.condition`, `deploy.resources`) | Docker 29.5.2, Compose 5.0.2 |
| Disk | ~3 GB (obrazy `mongo` 1,3 GB + `compass-web` 0,6 GB, data ~200 MB) | |
| Volné porty | 27017 (mongos), 8081 (Compass Web) – lze změnit v `.env` | |

ARM64 nebyl testován; obraz `mongo:8.2.12` existuje i pro arm64, `haohanyang/compass-web` jen pro amd64.

> **Pozn. k verzi:** MongoDB 8.3.x a 8.0.x na jádře Linux 6.19+ nenastartují
> (SERVER-121912), proto se používá 8.2.12 (povolený rozsah 8.0–8.3).

## Spuštění

```bash
git clone git@github.com:Moncicak/NoSQLProject.git
cd "NoSQLProject/1 - NoSQL technologie"
cp .env.example .env          # jediná příprava; hesla lze v .env změnit
docker compose up -d
```

To je vše – cluster se inicializuje sám (keyfile, replica sety, uživatelé, shardy,
kolekce s validací, indexy, import dat). Na dokončení lze počkat:

```bash
docker compose up -d --wait   # vrátí se, až jsou služby healthy a init služby doběhnou
```

### Orientační doba startu

| Situace | Doba |
|---|---|
| První spuštění – stažení obrazů | podle připojení (~2 GB) |
| První spuštění – inicializace a import (obrazy už stažené) | **~65 s** |
| Opakované `docker compose up -d` (data ve volumes) | **~7–10 s** |

## Jak poznám, že běží správně

### 1. Stav kontejnerů

```bash
docker compose ps -a --format '{{.Name}}\t{{.Status}}'
```

Očekávaný výstup: 13 Mongo služeb a `compass-web` jsou `Up … (healthy)`, 6 init služeb
skončilo s kódem 0:

```
compass-web         Up … (healthy)
init-cfg-rs         Exited (0) …
init-cluster        Exited (0) …
init-sh1-rs         Exited (0) …
init-sh2-rs         Exited (0) …
init-sh3-rs         Exited (0) …
mongo-cfg1          Up … (healthy)
…
mongo-keyfile-init  Exited (0) …
mongo-sh1a          Up … (healthy)
…
mongos1             Up … (healthy)
```

### 2. Log inicializace

```bash
docker compose logs init-cluster | tail -5
```

Očekávaný výstup:

```
init-cluster  | --- Souhrn ---
init-cluster  |   customers: 15000 dok.
init-cluster  |   orders: 50000 dok.
init-cluster  |   order_items: 87489 dok.
init-cluster  | [init-cluster] cluster inicializován – hotovo.
```

### 3. Kontrolní skript (stav clusteru, rozložení, počty na uzlech)

Běží **uvnitř kontejneru** `mongos1`, takže nezávisí na OS hostitele:

```bash
docker compose exec mongos1 bash /scripts/check.sh
```

Očekávaný výstup (zkráceno):

```
=================== STAV CLUSTERU ===================
mongos verze: 8.2.12

Shardy (3):
  - shard1rs  ->  shard1rs/mongo-sh1a:27017,mongo-sh1b:27017,mongo-sh1c:27017
  - shard2rs  ->  shard2rs/mongo-sh2a:27017,mongo-sh2b:27017,mongo-sh2c:27017
  - shard3rs  ->  shard3rs/mongo-sh3a:27017,mongo-sh3b:27017,mongo-sh3c:27017

Balancer aktivní: true

============ POČTY ZÁZNAMŮ A ROZLOŽENÍ =============
### orders – celkem 50000 dok. ###
  … getShardDistribution(): 3 shardy po ~33 % …

========== UZLY: stav, replikační zpoždění a počty dokumentů ==========
  shard1rs  mongo-sh1a:27017  PRIMARY    lag 0 s   customers 5043, orders 16797, order_items 29512
  shard1rs  mongo-sh1b:27017  SECONDARY  lag 0 s   customers 5043, orders 16797, order_items 29512
  shard1rs  mongo-sh1c:27017  SECONDARY  lag 0 s   customers 5043, orders 16797, order_items 29512
  shard2rs  mongo-sh2a:27017  PRIMARY    lag 0 s   customers 5088, orders 16506, order_items 28777
  …
  shard3rs  mongo-sh3c:27017  SECONDARY  lag 0 s   customers 4869, orders 16697, order_items 29200

=========== $shardedDataDistribution (per shard) ===========
Namespace: eshop.orders
  shard1rs: 16797 dok., orphan 0, velikost 5610198 B
  …
=================== sh.status() ====================
  … 3 chunky na kolekci, 1 na každém shardu …
```

Na co se dívat:

- 3 shardy, balancer aktivní,
- v každém replica setu právě 1 PRIMARY a 2 SECONDARY s `lag 0 s`,
- všechny 3 uzly jednoho shardu mají **stejné počty** (plné repliky),
- součty přes shardy: customers 15 000, orders 50 000, order_items 87 489; každý shard ~1/3.

Který uzel je PRIMARY se může lišit (po restartu nebo simulaci výpadku); přesné
počty na shardech jsou díky pevnému seedu a deterministickému hashi vždy stejné.

### 4. Zabezpečení

Bez přihlášení nejde číst:

```bash
docker compose exec mongos1 mongosh --quiet eshop --eval 'db.orders.countDocuments()'
```

Očekávaný výstup: `MongoServerError: Command aggregate requires authentication`
(nebo jiná chyba `requires authentication`).

S aplikačním uživatelem z `.env` to jde (`source .env` načte hodnoty do shellu na
hostiteli, příkaz je pak předá do kontejneru):

```bash
source .env
docker compose exec mongos1 mongosh --quiet -u "$MONGO_APP_USER" -p "$MONGO_APP_PASSWORD" \
  --authenticationDatabase eshop eshop --eval 'db.orders.countDocuments()'
```

Očekávaný výstup: `50000`.

Aplikační uživatel má ale jen `readWrite` na `eshop`, metadata clusteru číst nesmí:

```bash
docker compose exec mongos1 mongosh --quiet -u "$MONGO_APP_USER" -p "$MONGO_APP_PASSWORD" \
  --authenticationDatabase eshop eshop --eval 'db.getSiblingDB("config").shards.find().toArray()'
```

Očekávaný výstup: `MongoServerError: not authorized on config to execute command …`.

Uživatel jen pro čtení (role `read` na `eshop`) data přečte, ale měnit je nesmí. Pokus
o mazání míří na neexistující objednávku, takže data neohrozí ani při chybném nastavení:

```bash
docker compose exec mongos1 mongosh --quiet -u "$MONGO_READONLY_USER" -p "$MONGO_READONLY_PASSWORD" \
  --authenticationDatabase eshop eshop --eval 'db.orders.countDocuments()'
docker compose exec mongos1 mongosh --quiet -u "$MONGO_READONLY_USER" -p "$MONGO_READONLY_PASSWORD" \
  --authenticationDatabase eshop eshop --eval 'db.orders.deleteOne({order_id: "neexistuje"})'
```

Očekávaný výstup: `50000` a `MongoServerError: not authorized on eshop to execute command { delete: "orders", …`.
Stejné mazání pod aplikačním uživatelem projde (`{ acknowledged: true, deletedCount: 0 }`).

### 5. Dotazy

```bash
docker compose exec mongos1 bash /scripts/query.sh 13    # libovolný dotaz 1–13, 15
```

Očekávaný výstup Q13: 9 řádků (3 kolekce × 3 shardy), `docs_pct` kolem 33 %, `orphans 0`,
`chunks 1`. Výstupy všech dotazů jsou v `queries.txt`.

Simulace výpadku (dotaz 14) – spouští se **na hostiteli**, protože zastavuje kontejnery;
trvá ~1 minutu a na konci vrátí cluster do původního stavu:

```bash
bash scripts/failover-demo.sh       # shard2rs; "bash scripts/failover-demo.sh 3" = shard3rs
```

Očekávaný průběh: zvolení nového PRIMARY za ~10 s, zápis během výpadku 1 uzlu
`"success":1`, po výpadku 2. uzlu `"primary":"ŽÁDNÝ"` a zápis `"success":0`, po obnovení
`all_healthy: true` a testovací dokument na všech 3 uzlech.

### 6. Webové GUI (Compass Web)

Otevřít http://localhost:8081 (port `COMPASS_PORT`), **New connection** a zadat
connection string (hodnoty z `.env`):

```
mongodb://<MONGO_ROOT_USER>:<MONGO_ROOT_PASSWORD>@mongos1:27017/?authSource=admin
```

Hostitel je `mongos1` (ne `localhost`), protože se připojuje server Compass Web uvnitř
sítě `mongonet`. Pro omezený přístup lze použít aplikačního uživatele nebo uživatele jen pro čtení
(`…@mongos1:27017/eshop?authSource=eshop`). Po připojení je vidět databáze `eshop`
se 3 kolekcemi.

### 7. Připojení z hostitele

Pokud je na hostiteli nainstalovaný `mongosh` nebo jiný klient:

```
mongodb://<MONGO_ROOT_USER>:<MONGO_ROOT_PASSWORD>@localhost:27017/?authSource=admin
```

## Opakované spuštění a idempotence

```bash
docker compose up -d
docker compose logs init-cluster | grep přeskočen
```

Očekávaný výstup: `kolekce customers už obsahuje 15000 dok. – import přeskočen.` (a totéž
pro `orders` a `order_items`); počty v `check.sh` se nezmění.

## Zastavení a úklid

```bash
docker compose stop            # zastaví, data i keyfile zůstanou
docker compose down            # odstraní kontejnery a síť, volumes (data) zůstanou
docker compose down -v         # odstraní i volumes – další start proběhne od nuly
```

Ověření čistého startu: `docker compose down -v && docker compose up -d --wait`.

## Řešení problémů

| Příznak | Příčina / řešení |
|---|---|
| Uzly `mongo-*` se restartují, v logu chyba při startu | Na jádře Linux 6.19+ nefunguje MongoDB 8.3/8.0 – v `.env` musí být `MONGO_VERSION=8.2.12`. |
| `Permission denied` u `/etc/mongo/*.conf` nebo `/scripts` (Fedora, RHEL) | SELinux – bind mounty mají `:z`, který kontext nastaví; nefunguje-li to, ověřit, že Docker běží s podporou SELinux. |
| `bind: address already in use` | Port 27017 nebo 8081 je obsazený (např. lokální MongoDB) – změnit `MONGOS_PORT` / `COMPASS_PORT` v `.env`. |
| Po změně hesel v `.env` nejde přihlášení | Uživatelé se vytvářejí jen při prvním startu – je potřeba `docker compose down -v` a start znovu. |
| `init-cluster` skončí s chybou | `docker compose logs init-cluster`; po opravě stačí `docker compose up -d` (init je idempotentní). |
