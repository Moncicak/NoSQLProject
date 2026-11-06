# 1. část – MongoDB sharded cluster pro e-shop

Postup spuštění a ověření je v [HOWTO.md](HOWTO.md), dotazy s výstupy v [queries.txt](queries.txt).

## Obsah

1. [Úvod](#1-úvod)
2. [Architektura](#2-architektura)
3. [Specifika konfigurace](#3-specifika-konfigurace)
4. [Popis docker-compose.yml](#4-popis-docker-composeyml)
5. [Případ užití](#5-případ-užití)
6. [Výhody a nevýhody řešení](#6-výhody-a-nevýhody-řešení)
7. [Garance: CAP a PACELC](#7-garance-cap-a-pacelc)
8. [Další specifika](#8-další-specifika)
9. [Dataset](#9-dataset)
10. [Dotazy](#10-dotazy)
11. [Závěr](#11-závěr)
12. [Prohlášení o použití AI](#12-prohlášení-o-použití-ai)
13. [Zdroje a nástroje](#13-zdroje-a-nástroje)

---

## 1. Úvod

Práce nasazuje **MongoDB 8.2.12** jako shardovaný cluster pro datový model
internetového obchodu (tržiště) se třemi kolekcemi: **customers** (zákazníci),
**orders** (objednávky) a **order_items** (položky objednávek).

Čtenář se dozví:

- jak je cluster postaven (3 shardy × replica set po 3 uzlech, config server replica set,
  router `mongos`) a proč,
- jak je nastaven sharding, replikace, perzistence, validace schématu a zabezpečení,
- jak jsou data rozdělena mezi shardy a jak se to dá ověřit,
- jaké garance konzistence cluster poskytuje (CAP, PACELC), včetně měření latence a
  simulace výpadku uzlů,
- 15 navazujících dotazů od obchodních analýz po práci s clusterem.

Technologie: MongoDB 8.2.12 (oficiální obraz `mongo`), Docker Compose, mongosh,
mongoimport, webové GUI Compass Web; pro přípravu a analýzu dat Python
(Faker, pandas, NumPy, Matplotlib, Seaborn) v Jupyter notebooku.

Datové sady jsou tři propojené CSV soubory (15 000 zákazníků, 50 000 objednávek,
87 489 položek), vygenerované skriptem s pevným seedem (kapitola 9).

**Co součástí není, ale mohlo by být:**

| Oblast | Proč není součástí |
|---|---|
| Více datacenter / geograficky rozložené repliky | Celé řešení běží na jednom Docker hostiteli; rozložení uzlů do více lokalit by v tomto prostředí nemělo reálný význam (žádná síťová latence ani oddělené výpadky). |
| TLS mezi uzly a ke klientům | Zadání vyžaduje autentizaci a autorizaci; TLS by vyžadovalo vlastní CA a certifikáty pro 13 procesů. Komunikace probíhá jen v interní Docker síti, ven jsou publikované jen 2 porty. V produkci by TLS bylo nutné. |
| Monitoring (Prometheus exporter, MongoDB Ops Manager / Atlas) | Mimo rozsah předmětu; stav clusteru ukazuje `scripts/check.sh`. |
| Zálohování (mongodump, snapshoty) | Data jsou v repozitáři a init je umí kdykoli znovu nahrát. |
| Více routerů `mongos` | Pro demonstraci stačí jeden; v produkci by jich bylo víc (např. jeden na aplikační server), protože `mongos` je jediný vstupní bod. |

## 2. Architektura

![Schéma architektury](docs/architektura.png)

Zdroj schématu: [docs/architektura.drawio](docs/architektura.drawio) (otevře se v
draw.io / app.diagrams.net), vektorově [docs/architektura.svg](docs/architektura.svg).

Cluster tvoří **13 procesů MongoDB** v samostatných kontejnerech a jedno GUI:

| Komponenta | Kontejnery | Role |
|---|---|---|
| Router | `mongos1` | Jediný vstupní bod pro klienty. Nemá vlastní data; podle metadat z config serverů posílá dotazy na správné shardy a slučuje výsledky. |
| Config server RS `cfgrs` | `mongo-cfg1..3` | Metadata clusteru: seznam shardů, mapa chunk → shard, uživatelé, nastavení balanceru. |
| Shard 1 `shard1rs` | `mongo-sh1a..c` | Replica set: 1 PRIMARY + 2 SECONDARY, ~1/3 dat. |
| Shard 2 `shard2rs` | `mongo-sh2a..c` | dtto |
| Shard 3 `shard3rs` | `mongo-sh3a..c` | dtto |
| GUI | `compass-web` | Webové rozhraní Compass, připojuje se k `mongos1`. |
| Init služby | `mongo-keyfile-init`, `init-cfg-rs`, `init-sh1-rs`, `init-sh2-rs`, `init-sh3-rs`, `init-cluster` | Jednorázová inicializace (keyfile, replica sety, uživatelé, shardy, kolekce, import). |

**Proč takto:** jde o minimální topologii doporučenou pro produkční sharded cluster
MongoDB a požadovanou zadáním: config servery i každý shard jsou replica set o 3 členech,
protože 3 je nejmenší počet, při kterém přežije výpadek 1 uzlu a zbylí 2 stále tvoří
většinu (volba nového PRIMARY, potvrzení zápisu `w: "majority"`).

**Čím se liší od doporučeného nasazení a proč:**

- Všechny uzly běží na **jednom hostiteli**. Doporučení MongoDB je mít každého člena
  replica setu na samostatném stroji (ideálně v jiné zóně dostupnosti); tady by
  výpadek hostitele vyřadil celý cluster. Pro účel práce (reprodukovatelnost přes
  `docker compose up -d`) je to nutný kompromis.
- **Jediný `mongos`.** Doporučuje se více routerů kvůli dostupnosti a rozložení zátěže.
- **Bez TLS** (viz Úvod).
- **Malé paměťové limity a WiredTiger cache** (0,25 a 0,5 GB místo výchozích 50 % RAM − 1 GB),
  aby se 13 procesů vešlo na stroj s 16 GB RAM (kapitola 3.3).
- **chunkSize 1 MB místo 128 MB** – kvůli malému objemu dat (kapitola 8).

## 3. Specifika konfigurace

### 3.1 Cluster

**1 sharded cluster.** Data jednoho e-shopu nepotřebují víc clusterů; jeden cluster
s více shardy pokrývá horizontální škálování i vysokou dostupnost. Druhý cluster by
dával smysl jen pro oddělení prostředí (test/produkce) nebo geografickou izolaci dat.

### 3.2 Uzly

| Typ | Počet | Proč |
|---|---|---|
| Datové uzly (`mongod --shardsvr`) | 9 = 3 shardy × 3 | Každý shard je replica set o 3 členech (minimum pro toleranci výpadku 1 uzlu). |
| Config servery (`mongod --configsvr`) | 3 | Od MongoDB 3.4 musí být config servery replica set; 3 členové ze stejného důvodu jako u shardů. |
| Router (`mongos`) | 1 | Bezstavový, lze ho kdykoli přidat; jeden stačí pro demonstraci. |

Všichni členové replica setu mají stejnou prioritu (1) a hlasují. Arbitry nepoužíváme:
arbitr nenese data, takže při výpadku datového uzlu by `w: "majority"` nemohlo být
potvrzeno a replikace by klesla na 2 kopie.

### 3.3 Omezení paměti

Limity jsou v `docker-compose.yml` (`deploy.resources.limits.memory`), velikost
WiredTiger cache v `config/*.conf` (`storage.wiredTiger.engineConfig.cacheSizeGB`).
MongoDB nepoužívá JVM, haldu tedy nastavovat nelze; jejím ekvivalentem je právě
velikost WiredTiger cache.

| Služba | Limit | WiredTiger cache | Naměřeno (po importu a dotazech) | Zdůvodnění |
|---|---|---|---|---|
| `mongo-cfg1..3` | 1 GB | 0,25 GB (minimum) | ~150–280 MB | Config servery drží jen metadata (jednotky MB). |
| `mongo-sh*` (9×) | 1 GB | 0,5 GB | ~220–400 MB | Data na shardu ~13 MB včetně indexů – vejdou se do cache celá; zbytek limitu je režie procesu (spojení, agregace, build indexů při importu). |
| `mongos1` | 512 MB | – | ~80 MB | Router nemá úložiště, paměť potřebuje jen na spojení a slučování výsledků. |
| `compass-web` | 512 MB | – | ~50–150 MB | Node.js server GUI. |

Bez explicitní `cacheSizeGB` by si každý `mongod` vzal 50 % z (limit − 1 GB), minimálně
0,25 GB – výchozí hodnota se odvozuje z limitu kontejneru, ale explicitní nastavení
je předvídatelné. Součet limitů je **13 GB** (3 × 1 + 9 × 1 + 0,5 + 0,5), skutečná spotřeba celého clusteru je
kolem 3,5 GB; řešení tedy běží na stroji s 16 GB RAM.

### 3.4 Sharding

**3 shardy** (zadání vyžaduje minimum 3). Každá kolekce je shardovaná:

| Kolekce | Shard key | Zdůvodnění |
|---|---|---|
| `orders` | `{ order_id: "hashed" }` | Vysoká kardinalita (každá hodnota jen jednou), nemonotónní hash → rovnoměrné rozložení dat i zápisů. Ověřeno `analyzeShardKey` (dotaz Q11). |
| `order_items` | `{ order_id: "hashed" }` | Stejný klíč jako `orders` → stejný hash, stejné hranice chunků → položky leží na stejném shardu jako jejich objednávka. Dotaz „položky objednávky X“ jde na 1 shard. |
| `customers` | `{ customer_id: "hashed" }` | Jedinečný identifikátor, vyhledání zákazníka (`$lookup` z objednávek, Q4) je cílené na 1 shard. |

**Proč hashed, ne rozsahový (ranged) klíč:** identifikátory jsou sekvenční
(`O00000001`, `O00000002`, …), takže rozsahový klíč by poslal všechny nové objednávky do
posledního chunku na jediný shard (hot spot). Hash takové hodnoty rozprostře. Cenou je,
že rozsahové dotazy na shard key jdou na všechny shardy (Q12 c).

**Proč ne jiné klíče** (podrobně Q11 – metriky z `analyzeShardKey`):

- `customer_state` – jen 12 hodnot, SP má 43 % dokumentů → nanejvýš 12 chunků, jeden
  shard by nesl téměř polovinu dat.
- `order_purchase_timestamp` – monotónní (korelace 0,998) → zápisový hot spot.
- `customer_id` u `orders` – použitelný (11 602 hodnot, max 0,17 %), cílil by dotazy na
  zákazníka, ale objednávky by nebyly na stejném shardu jako položky.

**Počáteční chunky:** kolekce se shardují **prázdné** (před importem). `shardCollection`
s hashed klíčem na prázdné kolekci vytvoří předem 1 chunk na každý shard s hranicemi
v hashovém prostoru (−∞ … −3,07·10¹⁸ … 3,07·10¹⁸ … +∞). Data se tak během importu
rozdělují rovnou na všechny 3 shardy bez jakékoli migrace. Velikost chunků řeší
kapitola 8.

### 3.5 Indexy

| Kolekce | Index | Účel |
|---|---|---|
| všechny | `_id` (automaticky) | primární klíč dokumentu |
| `orders`, `order_items` | `{ order_id: "hashed" }` | index shard key (vzniká při `shardCollection`); cílené dotazy a `$lookup` podle `order_id` |
| `customers` | `{ customer_id: "hashed" }` | dtto pro zákazníky |
| `orders` | `{ customer_id: 1, order_purchase_timestamp: 1 }` | historie objednávek zákazníka (Q8, Q12 b); kandidát `{customer_id: 1}` pro `analyzeShardKey` |
| `orders` | `{ order_purchase_timestamp: 1 }` | časové výřezy; kandidát monotónního klíče pro `analyzeShardKey` |
| `orders` | `{ customer_state: 1, order_status: 1 }` | reporty podle státu a stavu; kandidát nízkokardinálního klíče |

**Proč to stačí:** dataset je malý (~40 MB nekomprimovaných dokumentů, ~13 MB na shard), vejde se celý do WiredTiger cache, a
většina dotazů jsou analytické agregace přes celou kolekci, kde index nepomůže
(stejně se čte vše). Indexy jsou tam, kde se hledá malá část dat: podle shard key
a podle zákazníka. Každý index navíc zpomaluje zápisy a zabírá cache, proto nejsou
indexována pole, podle kterých se jen agreguje (kategorie, ceny). Zátěž je
převážně čtecí (reporty), zápisy jsou jednotlivé objednávky.

Unikátní index na `customer_email` není: v shardované kolekci MongoDB umí
garantovat unikátnost jen u indexu, jehož prefixem je shard key.

### 3.6 Replikace

Každý shard i config server je **replica set o 3 členech = 3 kopie dat** (1 PRIMARY,
2 SECONDARY). Zápisy jdou vždy na PRIMARY, ten je zapíše do **oplogu** (kolekce
`local.oplog.rs`, idempotentní záznamy operací) a SECONDARY si oplog asynchronně
stahují a aplikují.

- **Write concern:** výchozí v clusteru je `{ w: "majority" }` (výchozí od MongoDB 5.0,
  ověřeno `getDefaultRWConcern` v Q15): zápis je potvrzen až po uložení na 2 ze 3 uzlů
  včetně zápisu do žurnálu. Takový zápis přežije výpadek primáru.
- **Read concern:** výchozí `local` (čte se, co má uzel); pro čtení jen potvrzených dat
  `majority`.
- **Read preference:** výchozí `primary` – čtení vlastních zápisů je konzistentní.
- **Oplog:** velikost není nastavená, platí výchozí 5 % volného místa na disku, max.
  50 GB (na testovacím stroji 51 200 MB). Při ~40 MB dat oplog pojme historii zápisů za velmi
  dlouhou dobu, takže se vrácený uzel dorovná i po dlouhém výpadku (při překročení
  oplogu by musel provést úplnou počáteční synchronizaci); v produkci by se velikost nastavila podle objemu zápisů za den
  (`replication.oplogSizeMB`).
- **Volba primáru:** heartbeat každé 2 s, `electionTimeoutMillis` 10 s. Naměřená doba
  od pádu primáru do zvolení nového je ~8–10 s (Q14).

Ověření: `check.sh` vypisuje stav (PRIMARY/SECONDARY), replikační zpoždění a počty
dokumentů pro každý z 9 uzlů – všechny 3 uzly shardu mají stejné počty.

### 3.7 Perzistence dat

MongoDB používá úložný engine **WiredTiger**:

- **Primární paměť (RAM):** WiredTiger cache (0,5 GB na shard) drží pracovní sadu –
  dokumenty a indexy, se kterými se pracuje. Čtení jde z cache, a když data v cache
  nejsou, načtou se z disku. Zbytek RAM používá souborová cache OS
  (komprimované soubory).
- **Sekundární paměť (disk):** data a indexy jsou v souborech `.wt` v `/data/db`,
  komprimované (kolekce snappy, indexy prefix compression).
- **Žurnál (write-ahead log):** každý zápis se nejdřív zapíše do žurnálu a ten se
  zapisuje na disk po skupinách každých 100 ms nebo okamžitě při `j: true` / `w: "majority"`.
- **Checkpointy:** každých 60 s WiredTiger zapíše konzistentní snímek dat z cache na
  disk. Při pádu se uzel obnoví z posledního checkpointu a přehraje žurnál (Q14 krok 3:
  uzly po `docker compose kill` naběhly bez ztráty potvrzených zápisů).
- **Oplog** je také perzistentní (kolekce na disku), takže se uzel po restartu dorovná
  od místa, kde skončil.

Každý z 9 datových uzlů i 3 config serverů má **vlastní pojmenovaný volume**
(`sh1a-data` … `sh3c-data`, `cfg1-data` … `cfg3-data`), tedy perzistence je na všech
3 shardech a ve všech 3 kopiích. Volume přežije `docker compose down` i restart
hostitele, smaže ho jen `docker compose down -v`.

### 3.8 Distribuce dat

Shrnutí cesty dat:

1. **Zápis:** klient → `mongos1` spočítá hash `order_id` → podle mapy chunků (z config
   serverů, má ji v cache) určí shard → PRIMARY shardu zapíše do žurnálu a oplogu →
   2 SECONDARY oplog replikují → po potvrzení většiny dostane klient odpověď.
2. **Čtení podle shard key:** `mongos` pošle dotaz jen na 1 shard (Q12 a).
3. **Čtení podle jiného pole:** `mongos` pošle dotaz na všechny shardy, každý
   použije svůj lokální index a `mongos` výsledky sloučí (Q12 b).
4. **Agregace:** první část pipeline (např. `$match`, dílčí `$group`) běží paralelně
   na shardech, sloučení na jednom shardu nebo na `mongos` (Q1).

Aktuální rozložení (výstup `scripts/check.sh` po čistém spuštění):

| Kolekce | shard1rs | shard2rs | shard3rs | Celkem | Chunky |
|---|---|---|---|---|---|
| customers | 5 043 (33,6 %) | 5 088 (33,9 %) | 4 869 (32,5 %) | 15 000 | 1 + 1 + 1 |
| orders | 16 797 (33,6 %) | 16 506 (33,0 %) | 16 697 (33,4 %) | 50 000 | 1 + 1 + 1 |
| order_items | 29 512 (33,7 %) | 28 777 (32,9 %) | 29 200 (33,4 %) | 87 489 | 1 + 1 + 1 |

Každé číslo je uloženo 3× (na všech uzlech replica setu). Rozložení je automatické:
o umístění rozhoduje hash shard key a hranice chunků, které vytvořil `shardCollection`;
nerovnoměrnost by vyrovnával balancer (kapitola 8). Odchylka od ideální třetiny je pod
1 % (Q13). Kontrolní skript pro distribuci a počty na uzlech:

```bash
docker compose exec mongos1 bash /scripts/check.sh
```

### 3.9 Zabezpečení

- **Interní autentizace (keyFile):** všechny `mongod` a `mongos` sdílejí klíč, kterým
  se navzájem ověřují (členové replica setu, mongos ↔ shardy ↔ config servery).
  Klíč **není v repozitáři** – generuje ho služba `mongo-keyfile-init` při prvním
  startu (`head -c 756 /dev/urandom | base64`, ~1 008 znaků, rozsah 6–1 024) do
  pojmenovaného volume `mongo-keyfile`, s právy `400` a vlastníkem uid 999 (uživatel
  `mongodb` v obrazu). Ostatní kontejnery ho mají připojený jen pro čtení.
- **Autorizace:** `security.authorization: enabled` – bez přihlášení nelze nic číst ani
  zapisovat. Bez přihlášení projdou jen příkazy, které autentizaci nevyžadují
  (např. `ping` použitý v healthchecku nebo `hello` pro zjištění role uzlu).
- **Uživatelé** (přihlašovací údaje pouze z `.env`, nikde v compose ani ve skriptech
  nejsou napsané):

  | Uživatel | Kde | Role | Účel |
  |---|---|---|---|
  | `${MONGO_ROOT_USER}` | cluster (config servery, přes `mongos`) | `root` | správa clusteru, init, dotazy Q11–Q15 |
  | `${MONGO_ROOT_USER}` | lokálně na každém shardu | `root` | diagnostika přímo na uzlu (`rs.status()`, `check.sh`, Q14) |
  | `${MONGO_APP_USER}` | databáze `eshop` | `readWrite` na `eshop` | aplikační účet s nejmenšími potřebnými právy |

- **Localhost exception:** dokud neexistuje žádný uživatel, MongoDB povolí připojení
  z localhostu bez hesla – tím se vytvoří první uživatel. Init služby proto sdílejí
  síťový namespace uzlu (`network_mode: "service:<uzel>"`) a připojují se přes
  localhost. Uživatelé vytvoření přes `mongos` se ukládají na config servery; shard
  sám uživatele nemá, takže by na něm výjimka zůstala otevřená. Proto se na každém
  shardu vytváří lokální admin, čímž se výjimka uzavře.
- **Síť:** na hostitele jsou publikované jen porty `mongos1` a `compass-web`; shardy
  a config servery jsou dostupné jen v interní síti `mongonet`.

## 4. Popis docker-compose.yml

Soubor odpovídá Compose Specification (bez atributu `version`), název projektu
`nosql-mongodb-eshop`. Opakované bloky jsou definované jako YAML kotvy
(`x-mongod-healthcheck`, `x-configsvr`, `x-shardsvr`, `x-init`).

### 4.1 Služby

| Služba | Obraz | Účel |
|---|---|---|
| `mongo-keyfile-init` | `mongo:${MONGO_VERSION}` (8.2.12) | jednorázově vygeneruje keyfile (běží jako root kvůli `chown`) |
| `mongo-cfg1..3` | `mongo:8.2.12` | config server replica set `cfgrs` |
| `mongo-sh1a..c`, `mongo-sh2a..c`, `mongo-sh3a..c` | `mongo:8.2.12` | datové shardy `shard1rs`, `shard2rs`, `shard3rs` |
| `init-cfg-rs`, `init-sh1-rs`, `init-sh2-rs`, `init-sh3-rs` | `mongo:8.2.12` | jednorázově inicializují replica sety |
| `mongos1` | `mongo:8.2.12` | router, vstupní bod |
| `init-cluster` | `mongo:8.2.12` | jednorázově nastaví uživatele, shardy, kolekce, indexy a importuje data |
| `compass-web` | `haohanyang/compass-web:${COMPASS_VERSION}` (0.5.1) | webové GUI |

**Volba obrazů:** `mongo` je oficiální obraz (Docker Official Image) a obsahuje
`mongod`, `mongos`, `mongosh` i `mongoimport` – všechny služby včetně init tak používají
jediný obraz a není potřeba vlastní Dockerfile. Bitnami se nepoužívá (dle zadání).
`haohanyang/compass-web` je komunitní webová verze MongoDB Compass doporučená zadáním;
oficiální Compass je jen desktopová aplikace.

**Verze 8.2.12 místo 8.3:** pravidlo verzí povoluje 8.0–8.3. Verze 8.3.x i 8.0.x na
testovacím stroji (jádro Linux 6.19+, viz HOWTO) nenastartovaly (chyba
SERVER-121912), 8.2.12 je nejnovější funkční verze v povoleném rozsahu.

### 4.2 Porty

| Služba | Host | Kontejner | Poznámka |
|---|---|---|---|
| `mongos1` | `${MONGOS_PORT}` (27017) | 27017 | připojení klientů ke clusteru |
| `compass-web` | `${COMPASS_PORT}` (8081) | 8080 | GUI v prohlížeči |
| `mongo-cfg*`, `mongo-sh*` | – | 27017 | jen interně v síti `mongonet`; klient k shardům přímo nesmí – obešel by router |

### 4.3 Volumes

| Volume | Typ | Připojení | Přežije restart / `down` |
|---|---|---|---|
| `mongo-keyfile` | pojmenovaný | `/keyfile` (ro u uzlů) | ano (smaže jen `down -v`) |
| `cfg1-data` … `cfg3-data` | pojmenovaný | `/data/db` config serverů | ano |
| `sh1a-data` … `sh3c-data` (9×) | pojmenovaný | `/data/db` datových uzlů | ano |
| `./config/mongod-configsvr.conf`, `mongod-shardsvr.conf`, `mongos.conf` | bind mount (ro) | `/etc/mongo/*.conf` | soubor v repu |
| `./scripts` | bind mount (ro) | `/scripts` (init služby a `mongos1`) | soubor v repu |
| `./data` | bind mount (ro) | `/import` (`init-cluster`) | soubor v repu |

Přípona `:z` u bind mountů zajistí SELinux relabeling (nutné na Fedoře, jinde nic nedělá).

### 4.4 Proměnné prostředí

Všechny hodnoty jsou v `.env` (vzor `.env.example`), compose je jen předává:

| Proměnná | Význam | Kde se používá |
|---|---|---|
| `MONGO_VERSION` | tag obrazu `mongo` | všechny Mongo služby |
| `COMPASS_VERSION` | tag obrazu Compass Web | `compass-web` |
| `MONGO_ROOT_USER`, `MONGO_ROOT_PASSWORD` | administrátor clusteru a shardů | `init-sh*-rs`, `init-cluster`, `mongos1` (pro `check.sh` a dotazy) |
| `MONGO_APP_USER`, `MONGO_APP_PASSWORD` | aplikační uživatel | `init-cluster` |
| `MONGO_APP_DB` | název aplikační databáze (`eshop`) | `init-cluster`, `mongos1` |
| `MONGOS_PORT`, `COMPASS_PORT` | porty na hostiteli | `ports` |

### 4.5 Sítě

Jedna uživatelská bridge síť **`mongonet`**. Docker v ní poskytuje DNS podle názvu
služby/kontejneru, proto se uzly adresují `mongo-sh1a:27017` apod. (stejná jména jsou
v konfiguraci replica setů, `addShard` i `sharding.configDB`). Init služby
`init-*-rs` a `init-cluster` nemají vlastní síť – mají `network_mode: "service:…"`, tj.
sdílejí síťový namespace cílového uzlu (localhost exception, kapitola 3.9).

### 4.6 Závislosti, pořadí startu a healthchecky

Healthcheck všech `mongod` a `mongos` (kotva `x-mongod-healthcheck`):

```yaml
test: ["CMD", "mongosh", "--quiet", "--eval", "db.adminCommand('ping').ok"]
interval: 10s      # jak často
timeout: 5s        # max. doba jednoho testu
retries: 12        # po 12 neúspěších = unhealthy (2 min)
start_period: 20s  # během startu se neúspěchy nepočítají
```

`ping` nevyžaduje přihlášení, takže healthcheck funguje i před vytvořením uživatelů.
`compass-web` používá healthcheck z obrazu (`curl -f http://localhost:8080/healthz`,
interval 30 s).

Pořadí startu (žádný pevný `sleep`, vše přes `depends_on`):

```
mongo-keyfile-init ──completed──► mongo-cfg1..3, mongo-sh1a..3c (healthy)
mongo-cfg1..3   ──healthy──► init-cfg-rs ──completed──► mongos1 (healthy)
mongo-shNa..c   ──healthy──► init-shN-rs ──completed──┐
mongos1         ──healthy─────────────────────────────┴─► init-cluster ──completed──► compass-web
```

Uvnitř init skriptů se čeká jen na splnění podmínky (smyčka `ping`, čekání na zvolení
PRIMARY po `rs.initiate`), nikdy na pevný čas.

### 4.7 Inicializační skripty

| Pořadí | Služba / skript | Co dělá | Idempotence |
|---|---|---|---|
| 1 | `mongo-keyfile-init` → `scripts/keyfile-init.sh` | vygeneruje keyfile, nastaví práva 400 a vlastníka 999 | existující keyfile se nepřepisuje |
| 2 | `init-cfg-rs`, `init-sh1..3-rs` → `scripts/init-replset.sh` | `rs.initiate` (u config RS s `configsvr: true`), počká na PRIMARY; u shardů vytvoří lokálního admina | `rs.status()` uspěje → už inicializováno; `Unauthorized` → už zabezpečeno; přeskočí |
| 3 | `init-cluster` → `scripts/init-cluster.sh` | root uživatel; `addShard` ×3 | root: zkusí se přihlásit; shardy: porovná s `listShards` |
| 3a | → `scripts/setup-collections.js` | `enableSharding`, `chunkSize` 1 MB, kolekce s `$jsonSchema` validátorem, `shardCollection`, sekundární indexy, aplikační uživatel | existující kolekce → `collMod`; shardovaná → přeskočí; `createIndex` je idempotentní; uživatel se kontroluje |
| 3b | → `mongoimport` | import CSV s typy podle `scripts/fields/*.fields` | importuje **jen do prázdné kolekce** |

Opakované `docker compose up -d` tedy nic neduplikuje (ověřeno: druhé spuštění
proběhne za ~7 s a init vypíše „import přeskočen“).

### 4.8 Omezení prostředků

Viz kapitola 3.3. Init služby limit nemají – běží jen jednorázově několik sekund.

## 5. Případ užití

Databáze slouží jako **úložiště objednávek internetového tržiště** (zákazníci,
objednávky, položky) s analytickými reporty nad nimi: tržby v čase, kategorie,
logistika, segmentace zákazníků, košíková analýza.

**Proč MongoDB:**

- **Dokumentový model** odpovídá doméně: objednávka je přirozeně dokument s
  proměnlivým počtem položek a volitelnými poli (datum doručení jen u doručených).
  Lze ho uložit vnořeně i odděleně a spojovat za běhu (`$lookup`, Q5).
- **Agregační pipeline** zvládá složité analytické dotazy na serveru (okenní funkce,
  percentily, `$lookup`, `$facet`) – Q1–Q9.
- **Validace schématu** (`$jsonSchema`) dává flexibilitu dokumentů, ale chrání
  integritu dat (Q10).
- **Sharding s automatickým vyvažováním** a **replica sety s automatickým
  failoverem** – horizontální škálování i vysoká dostupnost bez aplikační logiky.
- **Silná konzistence volitelně** (`w/readConcern: majority`) – u objednávek a
  plateb nechceme ztratit potvrzený zápis.

**Proč ne jiná NoSQL databáze:**

- **Redis** je primárně in-memory key-value úložiště; vhodný jako cache, košík nebo
  session, ne jako hlavní úložiště objednávek s analytikou. Replikace je asynchronní,
  takže při failoveru může potvrzený zápis zmizet; agregace přes celý dataset v
  clusteru (data rozházená po slotech) jsou omezené.
- **Apache Cassandra** je optimalizovaná na obrovské objemy zápisů s dotazy známými
  předem (tabulka na dotaz). Ad-hoc analytika (spojení kolekcí, seskupení podle
  libovolného pole) se v ní dělá špatně – chybí joiny a `GROUP BY` je omezený na
  partition key. Navíc je eventuálně konzistentní (AP), pro platby by vyžadovala
  QUORUM na čtení i zápis.

## 6. Výhody a nevýhody řešení

**Výhody**

- Tolerance výpadku 1 uzlu v každém replica setu bez ztráty potvrzených dat
  (`w: "majority"`) – ověřeno v Q14.
- Rovnoměrné rozložení dat i zápisů díky hashed shard key (odchylka < 1 %, Q13).
- Objednávka a její položky leží na stejném shardu (stejný shard key a hranice chunků).
- Plně automatická a idempotentní inicializace – `docker compose up -d` z prázdného
  stavu za ~65 s, opakovaně za ~7 s.
- Validace schématu chrání integritu dat i v „bezschémové“ databázi.
- Bezpečnost: autentizace mezi uzly i klienty, keyfile vzniká až při startu, hesla
  jen v `.env`, ven jsou otevřené jen 2 porty.

**Nevýhody**

- Na jednom hostiteli nejde o skutečnou vysokou dostupnost – výpadek stroje vyřadí vše.
- Jediný `mongos` je single point of failure pro klienty.
- Dotazy mimo shard key (např. podle zákazníka v `orders`) jdou na všechny shardy
  (Q12 b); rozsahové dotazy na `order_id` dokonce bez indexu (Q12 c).
- Pro ~40 MB dat je sharded cluster zbytečně složitý: 13 procesů a ~3,5 GB RAM tam,
  kde by stačil jeden replica set. Smysl má jako demonstrace škálovatelnosti.
- Bez TLS – hesla a data jdou interní sítí nešifrovaně.
- Unikátnost lze garantovat jen u indexů s prefixem shard key (např. ne e-mail
  zákazníka).

## 7. Garance: CAP a PACELC

### 7.1 CAP

V každém replica setu (shardu) existuje v jeden okamžik nejvýš jeden PRIMARY, který
musí mít podporu většiny. Při rozdělení sítě (P) to znamená:

- strana s většinou (2 ze 3) zvolí PRIMARY a pokračuje,
- strana s menšinou (1 ze 3) PRIMARY nemá – **zápisy odmítá**, čtení z primáru také.

S nastavením `writeConcern: majority` a `readPreference: primary` se cluster chová
jako **CP**: dává přednost konzistenci, menšinová strana není dostupná. Doloženo
v Q14 krok 2: zbude-li 1 uzel ze 3, `mongos` nenajde primár shardu a zápis po ~15 s
odmítne (k žádnému uzlu se nedostane), čtení z primáru vyprší.

Dostupnost lze na úkor konzistence posílit nastavením klienta:
`readPreference: secondaryPreferred` + `readConcern: "available"` vrátí data i bez
primáru (Q14: 3 ms), ale mohou být zastaralá nebo obsahovat osiřelé dokumenty z
nedokončených migrací.

**Proč CP stačí:** pro objednávky a platby je horší ztratit nebo zdvojit potvrzený
zápis než mít ~10 s nedostupnost jednoho shardu během volby. Výpadek se navíc týká jen
třetiny dat – ostatní shardy fungují dál.

| Nastavení | Kde | Hodnota | Dopad |
|---|---|---|---|
| `writeConcern` | výchozí v clusteru | `{ w: "majority" }` | potvrzený zápis je na 2 ze 3 uzlů a v žurnálu → přežije výpadek primáru |
| `readConcern` | výchozí | `local` | čte z primáru, nejnovější data (data čerstvě zapsaná `w:1` by mohla být při failoveru odvolána) |
| `readConcern` | volitelně | `majority` / `linearizable` | jen data potvrzená většinou / navíc ověření, že primár je stále primár |
| `readPreference` | výchozí | `primary` | čtení vlastních zápisů |

### 7.2 PACELC

**Kategorie: PC/EC** (s tímto nastavením).

- **P → C:** při rozdělení sítě dává přednost konzistenci (viz CAP).
- **E → C:** i v běžném provozu (Else) se potvrzuje až po replikaci na většinu a
  zápisu do žurnálu, tedy konzistence a trvanlivost za cenu vyšší latence.

V literatuře (Abadi, 2012) je MongoDB řazena jako PA/EC; tehdy byl výchozí
`w: 1`. Od verze 5.0 je výchozí `w: "majority"`, čímž se posouvá k PC/EC.
Klient si úroveň volí pro každou operaci: `w: 1` + `readPreference: secondary`
posouvá chování k **EL** (nižší latence, možná ztráta zápisu při failoveru,
zastaralé čtení).

**Měření (Q15)** – 300 operací na neshardované kolekci (1 replica set o 3 uzlech),
latence klient → `mongos` → shard:

| Operace | Průměr | Medián | p95 |
|---|---|---|---|
| zápis `w: 1` | 0,91 ms | 0,86 ms | 1,33 ms |
| zápis `w: 1, j: true` | 2,10 ms | 2,02 ms | 2,55 ms |
| zápis `w: "majority"` (výchozí) | 3,30 ms | 3,33 ms | 4,13 ms |
| zápis `w: 3` (bez `j`) | 1,21 ms | 1,10 ms | 1,97 ms |
| zápis `w: 3, j: true` | 3,35 ms | 3,33 ms | 4,15 ms |
| čtení primary / `local` | 0,63 ms | 0,56 ms | 1,03 ms |
| čtení primary / `majority` | 0,60 ms | 0,54 ms | 0,91 ms |
| čtení primary / `linearizable` | 4,96 ms | 5,03 ms | 7,18 ms |
| čtení secondary / `local` | 0,60 ms | 0,52 ms | 0,93 ms |

Interpretace:

- Konzistentní a trvanlivý zápis (`majority`) je **3,6× pomalejší** než `w: 1` – to je
  cena za EC.
- Většinu rozdílu tvoří **žurnál**, ne počet replik: `w: 3` bez `j` je rychlejší než
  `majority`, ale `w: 3, j: true` je stejně pomalý. `majority` implicitně čeká na žurnál
  (`writeConcernMajorityJournalDefault: true`). `w: 3` navíc nelze použít
  produkčně – při výpadku 1 uzlu by se zápis zablokoval.
- Čtení `majority` je téměř zdarma (čte se ze snapshotu), `linearizable` stojí
  ~8× víc, protože primár musí u většiny ověřit, že je stále primárem.
- V jednom hostiteli je síťová latence zanedbatelná; v reálném nasazení s uzly v
  různých zónách by rozdíl mezi `w: 1` a `majority` rostl o round-trip k nejbližší replice.

## 8. Další specifika

Specifika vyžadovaná zadáním pro MongoDB:

- **Shard key podle `analyzeShardKey`:** zdůvodnění v kapitole 3.4, metriky
  (kardinalita, frekvence, monotónnost) pro 4 kandidáty v dotazu Q11.
- **Distribuce** doložena třemi způsoby: `sh.status()` a `getShardDistribution()` v
  `scripts/check.sh`, `$shardedDataDistribution` v Q13 a v `check.sh`.
- **Validace schématu** (`scripts/setup-collections.js`): všechny 3 kolekce mají
  `$jsonSchema` validátor zadaný při `createCollection`:
  - povinná pole (`required`), typy (`bsonType`: string, date, int, double),
  - rozsahy (`payment_installments` 1–24, `price`, `freight_value`, `payment_value` ≥ 0,
    `order_item_id` ≥ 1). Horní mez 24 splátek je obchodní limit: data mají nanejvýš 12,
    validátor nechává rezervu, aby rozšíření nabídky splátek nevyžadovalo změnu schématu,
  - enumy (`customer_state` 12 států, `order_status` 6 stavů, `payment_type` 4 typy,
    `product_category` 20 kategorií), regulární výraz pro e-mail;
  - `validationLevel: "strict"` (kontrolují se všechny vkládané i měněné dokumenty),
    `validationAction: "error"` (neplatný zápis je odmítnut, ne jen zalogován).
  - Odmítnutí neplatného dokumentu ukazuje Q10 (chyba 121 se 6 porušenými pravidly).
- **Velikost chunku:** v init skriptu (`setup-collections.js`) je nastaveno
  `config.settings { _id: "chunksize", value: 1 }` = **1 MB** místo výchozích 128 MB.
  Zdůvodnění: od MongoDB 7.0 se chunky automaticky nedělí podle velikosti a balancer
  vyvažuje podle **objemu dat**. Kolekce se považuje za vyváženou, dokud se data mezi
  nejvíc a nejméně zaplněným shardem neliší o víc než 3 × chunkSize. Při 128 MB by
  se u ~6 MB dat na shard nevyrovnávala žádná nerovnováha; s 1 MB balancer zasáhne
  při rozdílu nad 3 MB. Pre-split (`sh.splitAt()`) není potřeba, protože hashed
  `shardCollection` na prázdné kolekci vytvoří předem 1 chunk na shard. Aktuální
  největší rozdíl (95 KB u `orders`) je pod prahem, proto žádná migrace neproběhla.
- **Init služby s `depends_on`** a vše automatizované přes compose – kapitola 4.
- **Shard-lokální admin** (`init-replset.sh` krok 4) – nad rámec běžného postupu,
  uzavírá localhost exception na shardech (kapitola 3.9).

Odlišnosti od doporučeného nasazení jsou shrnuté v kapitole 2. Mimo ně žádná další
specifika řešení nemá.

## 9. Dataset

### 9.1 Zdroj a generování

Data jsou **syntetická**, vygenerovaná skriptem [`data/generate_data.py`](data/generate_data.py)
(Faker s lokalizací `pt_BR`, NumPy) s **pevným seedem 42** – každé spuštění dá
identické soubory. Struktura a závislosti jsou inspirované veřejným datasetem
*Brazilian E-Commerce Public Dataset by Olist* (Kaggle); jeho data se nepoužívají.

Generátor záměrně vytváří realistické závislosti, aby měly dotazy interpretační hodnotu:
růst objednávek v čase a sezónnost (Black Friday), cena podle kategorie, doprava podle
vzdálenosti prodejce, delší doručení na severovýchodě, stornování plateb boletem,
kategorie kupované společně, věrní zákazníci.

Generátor také záměrně obsahuje pole vhodná a nevhodná pro shard key (vysoká
kardinalita, nevyvážený stát, monotónní čas) pro analýzu `analyzeShardKey`.

### 9.2 Soubory a datové typy

| Soubor | Záznamů | Sloupců | Velikost | Kolekce |
|---|---|---|---|---|
| `data/customers.csv` | 15 000 | 8 | 1,5 MB | `customers` |
| `data/orders.csv` | 50 000 | 11 | 6,5 MB | `orders` |
| `data/order_items.csv` | 87 489 | 8 | 4,9 MB | `order_items` |

Formát CSV (UTF-8, hlavička). Import přes `mongoimport` s typy podle
`scripts/fields/*.fields` (`--columnsHaveTypes`): řetězce, `date` (formát
`2006-01-02 15:04:05`), `int32`, `double`. Prázdné hodnoty se vynechávají
(`--ignoreBlanks`) – pole pak v dokumentu chybí, místo aby bylo prázdný řetězec.

- **customers:** `customer_id` (C00000001…), `customer_unique_id`, `customer_name`,
  `customer_email`, `customer_city`, `customer_state` (12 brazilských států),
  `customer_zip_prefix` (string, aby se neztratily úvodní nuly), `registration_date` (date).
- **orders:** `order_id` (O00000001…), `customer_id` → customers, `customer_state`,
  `order_status` (6 stavů), 4 časová pole (date), `payment_type`,
  `payment_installments` (int), `payment_value` (double).
- **order_items:** `order_id` → orders, `order_item_id` (1–5, int), `product_id`,
  `product_category` (20 kategorií), `seller_id`, `seller_state`, `price`,
  `freight_value` (double).

**Proč tři kolekce a ne vnořené dokumenty:** položky se analyzují samostatně (kategorie,
prodejci, košíková analýza – Q2, Q6, Q9) a objednávka se často čte bez položek
(Q1, Q3, Q7). Oddělené kolekce se stejným shard key zachovávají lokalitu (objednávka a
položky na stejném shardu) a vnořený pohled lze složit za běhu (Q5). Vnoření
zákazníka do objednávky by duplikovalo jeho údaje u každé objednávky.

### 9.3 Analýza v Pythonu

Notebook [`data/analyza_dat.ipynb`](data/analyza_dat.ipynb) (s výstupy) a knihovny
s verzemi v [`data/requirements.txt`](data/requirements.txt). Shrnutí:

- **Rozměry a typy:** customers 15 000 × 8, orders 50 000 × 11, order_items 87 489 × 8;
  typy odpovídají popisu výše až na `customer_zip_prefix`, který pandas načte jako
  číslo (int64) – do MongoDB se importuje jako řetězec, aby se neztratily úvodní nuly.
- **Chybějící hodnoty** jsou jen tam, kde dávají smysl: `order_delivered_customer_date`
  u 7 228 nedoručených objednávek, `order_approved_at` u 897 stornovaných objednávek
  placených boletem (platba nedorazila). Jinde žádné.
- **Statistiky:** `payment_value` průměr 289,80, medián 218,58, max 2 606
  (pravostranně zešikmené); `price` průměr 144, `freight_value` průměr 21,6;
  1,75 položky na objednávku, 3,29 splátky.
- **Četnosti:** `customer_state` silně nevyvážený (SP 42,6 %, RJ 13,2 %, …, CE 1,9 %);
  `order_status` 85,5 % delivered; `payment_type` 73,5 % credit_card, 19,3 % boleto.
- **Grafy:** počet zákazníků podle státu; rozdělení hodnoty objednávky a počet
  objednávek podle měsíce; 10 nejčastějších kategorií; podíl zpožděných doručení
  podle státu a podle měsíce nákupu.
- **Propojitelnost:** 100 % objednávek má existujícího zákazníka, 100 % položek
  existující objednávku, 100 % objednávek má položky; 77,4 % zákazníků má aspoň jednu
  objednávku (průměr 4,31 objednávky na zákazníka).
- **Závislosti:** zpožděno 15,1 % doručení; doprava od lokálního prodejce průměrně
  14,27 vs. 28,87 od mezistátního; boleto se stornuje v 9,3 % případů (karta 2,5 %).

### 9.4 Data v clusteru

| Kolekce | Dokumentů | Velikost dat | Chunky | Na shard |
|---|---|---|---|---|
| customers | 15 000 | ~4,1 MB | 3 (1 na shard) | ~5 000, ~1,35 MB |
| orders | 50 000 | ~16,7 MB | 3 | ~16 700, ~5,5 MB |
| order_items | 87 489 | ~17,9 MB | 3 | ~29 200, ~5,9 MB |

Velikosti jsou nekomprimované velikosti dokumentů (`ownedSizeBytes` z
`$shardedDataDistribution`); na disku jsou díky kompresi menší. Každý shard má data
3× (replikace), replikační zpoždění v klidu 0 s (`check.sh`), po výpadku uzel dorovná
~1 minutu chybějících operací za ~1 s (Q14). Consistency level: výchozí
`w: "majority"`, `readConcern: local`, `readPreference: primary` (kapitola 7).

## 10. Dotazy

Všech 15 dotazů je v [queries.txt](queries.txt) ve formátu: zadání, přesný příkaz,
výstup z konzole, vysvětlení, interpretace. Spouštění:

```bash
docker compose exec mongos1 bash /scripts/query.sh <N>   # N = 1–13, 15
bash scripts/failover-demo.sh                            # Q14 (na hostiteli)
```

| # | Téma | Hlavní operace |
|---|---|---|
| 1 | Měsíční tržby, meziměsíční růst, klouzavý průměr | `$group` + `$dateTrunc`, `$setWindowFields` (`$shift`, okno) |
| 2 | Kategorie podle tržeb, Paretova analýza | `$group` + `$addToSet`, `$setWindowFields` (`$rank`, kumulativní součet) |
| 3 | Spolehlivost doručení podle státu | `$dateDiff`, `$percentile`, podmíněné agregace |
| 4 | Top 10 zákazníků podle útraty | `$group`, top-k `$sort`/`$limit`, `$lookup` na shard key |
| 5 | Objednávka s vnořenými položkami, kontrola plateb | `$lookup` s pipeline, `$map`, `$facet` |
| 6 | Vliv vzdálenosti prodejce na dopravu a doručení | `$lookup`, `$switch` (regiony), `$setWindowFields` |
| 7 | RFM segmentace zákazníků | dvoustupňový `$group`, `$switch` |
| 8 | Kohorty podle roku registrace | `$lookup` s pipeline a indexem, `preserveNullAndEmptyArrays` |
| 9 | Košíková analýza (support, lift) | `$facet`, `$reduce`/`$map`/`$filter`, `$arrayToObject`, `$getField` |
| 10 | Validace schématu a odmítnutí dokumentu | `$jsonSchema`, `$nor`, `errInfo` |
| 11 | **Cluster:** volba shard key | `analyzeShardKey` |
| 12 | **Cluster:** směrování dotazů | `explain("executionStats")`, SINGLE_SHARD vs. SHARD_MERGE |
| 13 | **Cluster:** distribuce dat (povinný) | `$shardedDataDistribution`, `config.chunks` |
| 14 | **Cluster:** výpadek uzlů a obnovení | `docker compose kill/start`, `rs.status()`, read/write concern |
| 15 | **Cluster:** PACELC měření latence | `writeConcern`, `readConcern`, `readPreference` |

## 11. Závěr

Cluster MongoDB 8.2.12 se 3 shardy po 3 replikách, config server replica setem a routerem
se spustí jediným příkazem a plně automaticky: vygeneruje keyfile, inicializuje
replica sety, vytvoří uživatele a kolekce s validací, rozdělí je hashed shard key a
importuje data. Opakované spuštění nic neduplikuje.

Hashed shard key `order_id` rozdělil data rovnoměrně (odchylka < 1 %) a díky shodnému
klíči leží objednávky a jejich položky na stejném shardu. Měření potvrdilo, že
výchozí `w: "majority"` stojí asi 2,4 ms navíc na zápis, ale zápis díky tomu přežije
výpadek primáru. Simulace výpadku ukázala volbu nového primáru za ~10 s a odmítnutí
zápisů bez většiny (CP chování). Po obnovení uzly samy dorovnaly replikaci.

Pro produkci by bylo třeba rozložit uzly na samostatné stroje, přidat další routery,
TLS, monitoring a zálohování. Pro objem dat této práce by stačil jeden replica set;
sharded cluster zde slouží jako demonstrace horizontálního škálování.

## 12. Prohlášení o použití AI

> **TODO – doplnit a upravit autorkou.** Text níže je návrh podle skutečného průběhu
> práce; musí odpovídat tomu, co jsi s AI opravdu dělala a co jsi opravovala.

- **Nástroj:** Claude Code (Anthropic), model Claude Opus 5.5 (`claude-opus-5-5`),
  CLI v terminálu, období září–listopad 2026.
- **K čemu byl použit:**
  - návrh a psaní `docker-compose.yml`, konfiguračních souborů a init skriptů,
  - generátor dat `generate_data.py` a kostra notebooku s analýzou,
  - návrh dotazů Q1–Q15, skriptu pro simulaci výpadku a jejich vysvětlení,
  - lokální testování (čisté spuštění, idempotence, běh dotazů) a ladění chyb,
  - návrh textu této dokumentace, `HOWTO.md` a schématu architektury.
- **Co bylo potřeba opravit / ověřit:**
  - MongoDB 8.3.x a 8.0.x nenastartovaly na jádře Linux 6.19+ → verze snížena na 8.2.12,
  - na datových shardech zůstávala otevřená localhost exception → doplněn shard-lokální admin,
  - součet paměťových limitů (17 GB) přesahoval požadovaných 16 GB → limity shardů sníženy na 1 GB,
  - výstup zápisu v Q14 byl zavádějící (`ok: 1` i při neúspěšném zápisu) → přidáno pole `success`,
  - neočekávaný výsledek měření v Q15 (`w: 3` rychlejší než `majority`) – vysvětlen
    implicitním čekáním na žurnál a upraven popisek,
  - kontrolní skript neukazoval počty na jednotlivých uzlech → doplněno,
  - _(doplnit vlastní opravy a ověření)_.
- Všechny výstupy v `queries.txt` a v této dokumentaci pocházejí ze skutečného běhu
  clusteru. Za správnost řešení odpovídá autorka.

## 13. Zdroje a nástroje

Abecedně:

- Abadi, D. *Consistency Tradeoffs in Modern Distributed Database System Design: CAP is Only Part of the Story.* IEEE Computer 45(2), 2012.
- Brewer, E. *CAP Twelve Years Later: How the "Rules" Have Changed.* IEEE Computer 45(2), 2012.
- Claude Code (Anthropic), model Claude Opus 5.5 – viz Prohlášení o použití AI.
- Docker Compose – Compose Specification. https://docs.docker.com/reference/compose-file/
- Docker Hub – oficiální obraz `mongo`. https://hub.docker.com/_/mongo
- draw.io / diagrams.net – formát schématu architektury. https://www.drawio.com/
- Faker (Python), verze v `data/requirements.txt`. https://faker.readthedocs.io/
- haohanyang/compass-web – webová verze MongoDB Compass. https://github.com/haohanyang/compass-web
- Jupyter Notebook. https://jupyter.org/
- Matplotlib. https://matplotlib.org/
- MongoDB Documentation – Aggregation Pipeline. https://www.mongodb.com/docs/manual/aggregation/
- MongoDB Documentation – analyzeShardKey. https://www.mongodb.com/docs/manual/reference/command/analyzeShardKey/
- MongoDB Documentation – Balancer, Range Size. https://www.mongodb.com/docs/manual/core/sharding-balancer-administration/
- MongoDB Documentation – Deploy a Self-Managed Sharded Cluster. https://www.mongodb.com/docs/manual/tutorial/deploy-shard-cluster/
- MongoDB Documentation – Hashed Sharding. https://www.mongodb.com/docs/manual/core/hashed-sharding/
- MongoDB Documentation – Internal/Membership Authentication (keyFile). https://www.mongodb.com/docs/manual/core/security-internal-authentication/
- MongoDB Documentation – Read Concern, Write Concern, Read Preference. https://www.mongodb.com/docs/manual/reference/read-concern/
- MongoDB Documentation – Replica Set Elections. https://www.mongodb.com/docs/manual/core/replica-set-elections/
- MongoDB Documentation – Schema Validation. https://www.mongodb.com/docs/manual/core/schema-validation/
- MongoDB Documentation – $shardedDataDistribution. https://www.mongodb.com/docs/manual/reference/operator/aggregation/shardedDataDistribution/
- MongoDB Documentation – WiredTiger Storage Engine, Journaling. https://www.mongodb.com/docs/manual/core/wiredtiger/
- MongoDB JIRA – SERVER-121912 (start na jádře Linux 6.19+). https://jira.mongodb.org/browse/SERVER-121912
- NumPy. https://numpy.org/
- Olist – Brazilian E-Commerce Public Dataset (inspirace struktury dat, CC BY-NC-SA 4.0). https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce
- pandas. https://pandas.pydata.org/
- PyMongo. https://pymongo.readthedocs.io/
- seaborn. https://seaborn.pydata.org/
