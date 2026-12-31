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

V první části práce jsem nasadila databázi MongoDB 8.2.12 jako shardovaný cluster.
Jako téma jsem zvolila internetový obchod typu tržiště, ve kterém nakupují zákazníci
u různých prodejců. Data jsou ve třech kolekcích: `customers` (zákazníci), `orders`
(objednávky) a `order_items` (položky objednávek).

Nejdřív popisuji, jak je cluster postavený a proč, a potom nastavení shardingu,
replikace, perzistence, validace a zabezpečení. Dál ukazuji, jak se data mezi shardy
skutečně rozdělila, jaké záruky konzistence cluster dává a co se stane, když některé uzly
vypadnou. Závěr práce tvoří 15 dotazů, které začínají obchodními přehledy a končí
prací se samotným clusterem.

Cluster běží v Docker Compose nad oficiálním obrazem `mongo`. S databází pracuji přes
mongosh, data se nahrávají nástrojem mongoimport a prohlížet se dají ve webovém rozhraní
Compass Web. Data jsou připravená a analyzovaná v Pythonu (Faker, pandas, NumPy,
Matplotlib, Seaborn) v Jupyter notebooku. Jde o 15 000 zákazníků, 50 000 objednávek
a 87 489 položek, podrobněji v kapitole 9.

Do práce by se k tématu hodilo ještě několik oblastí, které jsem vynechala:

| Oblast | Proč není součástí |
|---|---|
| Více datacenter / geograficky rozložené repliky | Všechno běží na jednom počítači, takže by rozdělení do lokalit nic neukázalo. Chybí síťová latence i oddělené výpadky. |
| TLS mezi uzly a ke klientům | Znamenalo by to vlastní certifikační autoritu a certifikáty pro 13 procesů. Komunikace probíhá jen uvnitř sítě Dockeru a ven vedou 2 porty, v produkci by ale TLS bylo nutné. |
| Monitoring (Prometheus exporter, MongoDB Ops Manager / Atlas) | Je to samostatné téma. Stav clusteru vypíše `scripts/check.sh`. |
| Zálohování (mongodump, snapshoty) | Data jsou v repozitáři a při startu se dají kdykoli nahrát znovu. |
| Více routerů `mongos` | Pro ukázku stačí jeden. V produkci by jich bylo víc, například jeden na každý aplikační server. |

## 2. Architektura

![Schéma architektury](docs/architektura.png)

Schéma je uložené také ve zdrojové podobě pro draw.io
([architektura.drawio](docs/architektura.drawio)) a jako
[SVG](docs/architektura.svg).

Cluster se skládá ze 13 procesů MongoDB, každý běží ve vlastním kontejneru. K tomu patří
webové rozhraní a několik jednorázových služeb, které cluster při prvním startu nastaví.

| Komponenta | Kontejnery | Role |
|---|---|---|
| Router | `mongos1` | Jediný vstupní bod pro klienty. Nemá vlastní data; podle metadat z config serverů posílá dotazy na správné shardy a slučuje výsledky. |
| Config server RS `cfgrs` | `mongo-cfg1..3` | Metadata clusteru: seznam shardů, mapa chunk → shard, uživatelé, nastavení balanceru. |
| Shard 1 `shard1rs` | `mongo-sh1a..c` | Replica set: 1 PRIMARY + 2 SECONDARY, ~1/3 dat. |
| Shard 2 `shard2rs` | `mongo-sh2a..c` | Stejné složení, druhá třetina dat. |
| Shard 3 `shard3rs` | `mongo-sh3a..c` | Stejné složení, poslední třetina dat. |
| GUI | `compass-web` | Webové rozhraní Compass, připojuje se k `mongos1`. |
| Init služby | `mongo-keyfile-init`, `init-cfg-rs`, `init-sh1-rs`, `init-sh2-rs`, `init-sh3-rs`, `init-cluster` | Jednorázová inicializace (keyfile, replica sety, uživatelé, shardy, kolekce, import). |

Config servery i každý shard tvoří replica set o třech členech. Tři je nejmenší počet, při
kterém může jeden uzel vypadnout a zbylé dva mají pořád většinu. Díky tomu si zvolí nový
PRIMARY a dál potvrzují zápisy s `w: "majority"`. Stejnou topologii doporučuje
MongoDB jako základ i pro produkční nasazení.

V několika věcech se moje řešení od doporučeného nasazení liší:

- Všechny uzly běží na jednom počítači. Správně by měl být každý člen replica setu na
  samostatném stroji, nejlépe v jiné zóně dostupnosti. Tady by výpadek počítače
  vyřadil celý cluster, ale řešení se zato dá kdekoli spustit jedním příkazem.
- Router `mongos` je jen jeden. V produkci by jich mělo být víc kvůli dostupnosti
  i rozložení zátěže.
- Komunikace není šifrovaná přes TLS, důvod je v úvodu.
- Paměťové limity i WiredTiger cache (0,25 a 0,5 GB) jsou malé, aby se 13 procesů vešlo
  do 16 GB RAM. Na samostatném serveru by si databáze ve výchozím stavu vzala polovinu
  paměti zmenšené o 1 GB (kapitola 3.3).
- Velikost chunku je 1 MB místo výchozích 128 MB, protože dat je málo (kapitola 8).

## 3. Specifika konfigurace

### 3.1 Cluster

Pro data jednoho e-shopu stačí jeden cluster. Růst dat řeší přidáním shardů
a výpadky řeší replikace. Druhý cluster by měl smysl třeba pro oddělené testovací
prostředí nebo kdyby data musela zůstat v určité zemi.

### 3.2 Uzly

| Typ | Počet | Proč |
|---|---|---|
| Datové uzly (`mongod --shardsvr`) | 9 = 3 shardy × 3 | Každý shard je replica set o 3 členech (minimum pro toleranci výpadku 1 uzlu). |
| Config servery (`mongod --configsvr`) | 3 | Od MongoDB 3.4 musí být config servery replica set; 3 členové ze stejného důvodu jako u shardů. |
| Router (`mongos`) | 1 | Bezstavový, lze ho kdykoli přidat; jeden stačí pro demonstraci. |

Všichni členové replica setu mají stejnou prioritu (1) a všichni hlasují. Arbitra jsem
nepoužila. Ten sice hlasuje, ale neukládá data, takže by zůstaly jen dvě kopie a po
výpadku jednoho datového uzlu by už nešlo potvrdit zápis s `w: "majority"`.

### 3.3 Omezení paměti

Paměť kontejnerů omezuje `deploy.resources.limits.memory` v `docker-compose.yml`. Velikost
WiredTiger cache je v souborech `config/*.conf`
(`storage.wiredTiger.engineConfig.cacheSizeGB`). MongoDB neběží na JVM, halda se tu tedy
nenastavuje a podobnou roli má právě tato cache.

| Služba | Limit | WiredTiger cache | Naměřeno (po importu a dotazech) | Zdůvodnění |
|---|---|---|---|---|
| `mongo-cfg1..3` | 1 GB | 0,25 GB (minimum) | ~150–280 MB | Config servery drží jen metadata (jednotky MB). |
| `mongo-sh*` (9×) | 1 GB | 0,5 GB | ~220–400 MB | Data na shardu ~13 MB včetně indexů – vejdou se do cache celá; zbytek limitu je režie procesu (spojení, agregace, build indexů při importu). |
| `mongos1` | 512 MB | – | ~80 MB | Router nemá úložiště, paměť potřebuje jen na spojení a slučování výsledků. |
| `compass-web` | 512 MB | – | ~50–150 MB | Node.js server GUI. |

Kdyby `cacheSizeGB` chybělo, vzal by si každý `mongod` 50 % z limitu zmenšeného o 1 GB,
nejméně 0,25 GB. Hodnotu jsem raději nastavila přímo, aby bylo jasné, s čím uzly počítají.
Limity dávají dohromady 13 GB (3 × 1 + 9 × 1 + 0,5 + 0,5), ve skutečnosti si celý cluster
bere kolem 3,5 GB. Na počítač s 16 GB RAM se tedy vejde.

### 3.4 Sharding

Data jsou rozdělená na 3 shardy a shardovaná je každá ze tří kolekcí:

| Kolekce | Shard key | Zdůvodnění |
|---|---|---|
| `orders` | `{ order_id: "hashed" }` | Každá hodnota je v kolekci jen jednou a hash ji rozprostře, takže se data i zápisy rozdělí rovnoměrně (ověřeno v Q11). |
| `order_items` | `{ order_id: "hashed" }` | Stejný klíč jako u `orders` znamená stejný hash i hranice chunků. Položky proto leží na stejném shardu jako jejich objednávka a stačí se ptát jednoho. |
| `customers` | `{ customer_id: "hashed" }` | Jedinečný identifikátor, vyhledání zákazníka (`$lookup` z objednávek, Q4) je cílené na 1 shard. |

Identifikátory jdou po sobě (`O00000001`, `O00000002`, …). Kdybych je dělila podle rozsahu,
všechny nové objednávky by končily v posledním chunku na jednom shardu a ten by byl
přetížený. Hash je rozprostře rovnoměrně. Nevýhoda je, že dotaz na rozsah
identifikátorů musí na všechny shardy (Q12 c).

Zvažovala jsem i jiné klíče. Metriky z `analyzeShardKey` jsou v dotazu Q11:

- `customer_state` má jen 12 hodnot a samotné SP obsahuje 43 % dokumentů. Vzniklo by nanejvýš
  12 chunků a jeden shard by držel skoro polovinu dat.
- `order_purchase_timestamp` pořád roste (korelace 0,998), takže by se zapisovalo stále na
  stejné místo.
- `customer_id` by se u objednávek použít dal (11 602 hodnot, nejčastější 0,17 %).
  Zrychlil by dotazy na zákazníka, ale objednávka by pak nebyla na stejném shardu jako
  její položky.

Kolekce se shardují ještě prázdné, před importem. Příkaz `shardCollection` s hashovaným
klíčem v takovém případě rovnou vytvoří na každém shardu jeden chunk s hranicemi
−∞ … −3,07·10¹⁸ … 3,07·10¹⁸ … +∞. Data se tak rozdělují už během importu a nic se
nemusí přesouvat. Velikosti chunků se věnuji v kapitole 8.

### 3.5 Indexy

| Kolekce | Index | Účel |
|---|---|---|
| všechny | `_id` (automaticky) | primární klíč dokumentu |
| `orders`, `order_items` | `{ order_id: "hashed" }` | index shard key (vzniká při `shardCollection`); cílené dotazy a `$lookup` podle `order_id` |
| `customers` | `{ customer_id: "hashed" }` | index shard key pro vyhledání zákazníka |
| `orders` | `{ customer_id: 1, order_purchase_timestamp: 1 }` | historie objednávek zákazníka (Q8, Q12 b); kandidát `{customer_id: 1}` pro `analyzeShardKey` |
| `orders` | `{ order_purchase_timestamp: 1 }` | časové výřezy; kandidát monotónního klíče pro `analyzeShardKey` |
| `orders` | `{ customer_state: 1, order_status: 1 }` | reporty podle státu a stavu; kandidát nízkokardinálního klíče |

Dat je málo, asi 40 MB nekomprimovaných dokumentů a 13 MB na shard, takže se celá vejdou
do cache. Většina dotazů navíc prochází celou kolekci a tam index nepomůže. Indexy
jsem proto vytvořila jen tam, kde se hledá malá část dat, tedy podle shard key a podle
zákazníka. Každý další index by zpomaloval zápisy a zabíral cache. Pole, podle kterých se
jen agreguje (kategorie, ceny), proto indexovaná nejsou.

Na `customer_email` by se hodil unikátní index. V shardované kolekci ale MongoDB umí
zaručit unikátnost jen u indexu, který začíná shard key, takže tu není.

### 3.6 Replikace

Každý shard i config server má tři kopie dat, jeden uzel je PRIMARY a dva jsou SECONDARY.
Zapisuje se vždy na PRIMARY. Ten si operaci uloží do oplogu (kolekce `local.oplog.rs`)
a SECONDARY si z něj operace průběžně stahují a provádějí je u sebe.

- **Write concern** je `{ w: "majority" }`, výchozí hodnota od MongoDB 5.0 (ověřeno v Q15
  příkazem `getDefaultRWConcern`). Zápis se potvrdí, až když je na 2 ze 3 uzlů včetně
  žurnálu, takže přežije i výpadek primáru.
- **Read concern** je výchozí `local`, uzel vrátí to, co právě má. Kdo potřebuje jen
  potvrzená data, může použít `majority`.
- **Read preference** je výchozí `primary`, klient tedy vždy vidí svoje vlastní zápisy.
- **Oplog** má výchozí velikost, tedy 5 % volného místa na disku a nejvýš 50 GB (na mém
  počítači 51 200 MB). Při 40 MB dat v něm zůstane historie za velmi dlouhou dobu a uzel se
  dorovná i po delším výpadku. Kdyby oplog nestačil, musel by se uzel celý zkopírovat
  znovu. V produkci by se velikost nastavila podle denního objemu zápisů
  (`replication.oplogSizeMB`).
- **Volba primáru:** uzly se kontrolují každé 2 s, `electionTimeoutMillis` je 10 s. Od pádu
  primáru do zvolení nového uběhlo při měření 8–10 s (Q14).

Skript `check.sh` vypíše u všech 9 uzlů jejich roli, zpoždění replikace a počet dokumentů.
Všechny tři uzly jednoho shardu mají počty stejné.

### 3.7 Perzistence dat

MongoDB ukládá data přes engine WiredTiger. Dokumenty a indexy, se kterými se právě pracuje,
drží v paměti v cache (na datových uzlech 0,5 GB). Co v cache není, načte z disku. Na disku
jsou data v souborech `.wt` ve složce `/data/db` a jsou komprimovaná, kolekce
algoritmem snappy a indexy pomocí prefix compression. Zbytek paměti využívá operační systém
jako souborovou cache.

Každý zápis jde nejdřív do žurnálu. Ten se na disk ukládá každých 100 ms, nebo hned, pokud
klient použije `j: true` nebo `w: "majority"`. Jednou za 60 s pak WiredTiger zapíše
checkpoint, tedy konzistentní stav dat. Po pádu uzel vyjde z posledního checkpointu
a zbytek doplní ze žurnálu. V dotazu Q14 takto uzly naběhly i po tvrdém vypnutí
(`docker compose kill`) a žádný potvrzený zápis se neztratil. Na disku je i oplog, takže uzel po
restartu naváže tam, kde skončil.

Všech 9 datových uzlů i 3 config servery mají vlastní pojmenovaný volume (`sh1a-data` až
`sh3c-data`, `cfg1-data` až `cfg3-data`). Data tak přežijí `docker compose down` i restart
počítače, smaže je až `docker compose down -v`.

### 3.8 Distribuce dat

Při zápisu spočítá `mongos1` hash z `order_id` a podle mapy chunků, kterou má uloženou
z config serverů, vybere shard. Jeho PRIMARY operaci zapíše do žurnálu a oplogu, SECONDARY ji
převezmou a po potvrzení většinou dostane klient odpověď.

U čtení záleží na tom, podle čeho se hledá. Dotaz podle shard key jde na jediný shard
(Q12 a). Dotaz podle jiného pole jde na všechny, každý shard použije svůj index
a `mongos` výsledky spojí (Q12 b). Agregace se dělí na dvě fáze: `$match` a dílčí `$group`
počítají shardy souběžně a výsledky se pak sloučí na jednom shardu nebo na `mongos` (Q1).

Rozložení po čistém spuštění podle skriptu `scripts/check.sh`:

| Kolekce | shard1rs | shard2rs | shard3rs | Celkem | Chunky |
|---|---|---|---|---|---|
| customers | 5 043 (33,6 %) | 5 088 (33,9 %) | 4 869 (32,5 %) | 15 000 | 1 + 1 + 1 |
| orders | 16 797 (33,6 %) | 16 506 (33,0 %) | 16 697 (33,4 %) | 50 000 | 1 + 1 + 1 |
| order_items | 29 512 (33,7 %) | 28 777 (32,9 %) | 29 200 (33,4 %) | 87 489 | 1 + 1 + 1 |

Každý dokument je uložený třikrát, na všech uzlech daného replica setu. O umístění
rozhoduje hash a hranice chunků, ručně jsem nic nerozdělovala. Odchylka od přesné třetiny
je pod 1 % (Q13). Kdyby se data začala hromadit na jednom shardu, přesouval by je balancer
(kapitola 8). Aktuální počty lze kdykoli vypsat:

```bash
docker compose exec mongos1 bash /scripts/check.sh
```

### 3.9 Zabezpečení

Procesy MongoDB se mezi sebou ověřují společným klíčem (keyfile). V repozitáři není,
při prvním startu ho vytvoří služba `mongo-keyfile-init` příkazem
`head -c 756 /dev/urandom | base64`. Vyjde z něj 1 008 znaků, povoleno je 6 až 1 024. Klíč
se uloží do volume `mongo-keyfile` s právy `400` a vlastníkem uid 999, což je uživatel
`mongodb` v obrazu. Ostatní kontejnery ho mají připojený jen pro čtení.

Přihlášení je povinné (`security.authorization: enabled`). Bez něj projdou jen příkazy, které
ho nevyžadují, například `ping` v healthchecku nebo `hello`. Přihlašovací údaje jsou pouze
v souboru `.env`, v compose ani ve skriptech zapsané nejsou. Uživatelé jsou tito:

| Uživatel | Kde | Role | Účel |
|---|---|---|---|
| `${MONGO_ROOT_USER}` | cluster (config servery, přes `mongos`) | `root` | správa clusteru, init, dotazy Q11–Q15 |
| `${MONGO_ROOT_USER}` | lokálně na každém shardu | `root` | diagnostika přímo na uzlu (`rs.status()`, `check.sh`, Q14) |
| `${MONGO_APP_USER}` | databáze `eshop` | `readWrite` na `eshop` | aplikační účet: čte a zapisuje objednávky, jinam nesmí |
| `${MONGO_READONLY_USER}` | databáze `eshop` | `read` na `eshop` | reporty a analýzy: data smí jen číst, zápis server odmítne |

Dokud v MongoDB neexistuje žádný uživatel, dovolí připojení bez hesla z localhostu
(localhost exception). Díky tomu se dá vytvořit první účet. Inicializační služby proto sdílejí síť
s cílovým uzlem (`network_mode: "service:<uzel>"`) a připojují se přes localhost.
Uživatelé založení přes `mongos` se ale ukládají na config servery a na samotných shardech
by výjimka zůstala otevřená. Každý shard má proto ještě vlastního správce, čímž se zavře.

Z počítače jsou dostupné jen porty `mongos1` a `compass-web`. Shardy a config servery jsou
vidět pouze ve vnitřní síti `mongonet`.

## 4. Popis docker-compose.yml

Soubor je napsaný podle Compose Specification a projekt se jmenuje `nosql-mongodb-eshop`.
Nastavení, které se opakuje, je v YAML kotvách `x-mongod-healthcheck`, `x-configsvr`,
`x-shardsvr` a `x-init`.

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

Oficiální obraz `mongo` obsahuje `mongod`, `mongos`, `mongosh` i `mongoimport`. Stačí tedy
pro všechny služby včetně inicializačních a vlastní Dockerfile jsem nepotřebovala. Compass
nabízí MongoDB jen jako desktopovou aplikaci, proto používám komunitní webovou verzi
`haohanyang/compass-web`.

Původně měla být použita verze 8.3. Verze 8.3.x ani 8.0.x ale na mém počítači s jádrem
Linux 6.19+ nenastartovaly kvůli chybě SERVER-121912. Z podporovaných verzí funguje nejnovější
8.2.12.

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

Přípona `:z` u připojených složek nastaví správný kontext pro SELinux. Je potřeba na
Fedoře, jinde nemá žádný vliv.

### 4.4 Proměnné prostředí

Všechny hodnoty se berou ze souboru `.env`, jeho vzor je v `.env.example`:

| Proměnná | Význam | Kde se používá |
|---|---|---|
| `MONGO_VERSION` | tag obrazu `mongo` | všechny Mongo služby |
| `COMPASS_VERSION` | tag obrazu Compass Web | `compass-web` |
| `MONGO_ROOT_USER`, `MONGO_ROOT_PASSWORD` | administrátor clusteru a shardů | `init-sh*-rs`, `init-cluster`, `mongos1` (pro `check.sh` a dotazy) |
| `MONGO_APP_USER`, `MONGO_APP_PASSWORD` | aplikační uživatel (čtení i zápis) | `init-cluster` |
| `MONGO_READONLY_USER`, `MONGO_READONLY_PASSWORD` | uživatel jen pro čtení | `init-cluster` |
| `MONGO_APP_DB` | název aplikační databáze (`eshop`) | `init-cluster`, `mongos1` |
| `MONGOS_PORT`, `COMPASS_PORT` | porty na hostiteli | `ports` |

### 4.5 Sítě

Kontejnery jsou v jedné síti typu bridge pojmenované `mongonet`. Docker v ní překládá názvy
služeb na adresy, takže se uzly oslovují jménem, například `mongo-sh1a:27017`. Stejná
jména používají replica sety, `addShard` i `sharding.configDB`. Služby `init-*-rs`
a `init-cluster` vlastní síť nemají a přes `network_mode: "service:…"` sdílejí síť uzlu,
který nastavují (kapitola 3.9).

### 4.6 Závislosti, pořadí startu a healthchecky

Všechny procesy `mongod` a `mongos` mají společný healthcheck:

```yaml
test: ["CMD", "mongosh", "--quiet", "--eval", "db.adminCommand('ping').ok"]
interval: 10s      # jak často
timeout: 5s        # max. doba jednoho testu
retries: 12        # po 12 neúspěších = unhealthy (2 min)
start_period: 20s  # během startu se neúspěchy nepočítají
```

Příkaz `ping` nevyžaduje přihlášení, proto kontrola funguje ještě před vytvořením
uživatelů. `compass-web` má healthcheck přímo v obrazu
(`curl -f http://localhost:8080/healthz` každých 30 s).

Pořadí startu určuje `depends_on`:

```
mongo-keyfile-init ──completed──► mongo-cfg1..3, mongo-sh1a..3c (healthy)
mongo-cfg1..3   ──healthy──► init-cfg-rs ──completed──► mongos1 (healthy)
mongo-shNa..c   ──healthy──► init-shN-rs ──completed──┐
mongos1         ──healthy─────────────────────────────┴─► init-cluster ──completed──► compass-web
```

Skripty nikde nečekají pevně daný čas. Vždy opakovaně ověřují podmínku, například
jestli uzel odpovídá na `ping` nebo jestli už je po `rs.initiate` zvolený PRIMARY.

### 4.7 Inicializační skripty

| Pořadí | Služba / skript | Co dělá | Idempotence |
|---|---|---|---|
| 1 | `mongo-keyfile-init` → `scripts/keyfile-init.sh` | vygeneruje keyfile, nastaví práva 400 a vlastníka 999 | existující keyfile se nepřepisuje |
| 2 | `init-cfg-rs`, `init-sh1..3-rs` → `scripts/init-replset.sh` | `rs.initiate` (u config RS s `configsvr: true`), počká na PRIMARY; u shardů vytvoří lokálního admina | `rs.status()` uspěje → už inicializováno; `Unauthorized` → už zabezpečeno; přeskočí |
| 3 | `init-cluster` → `scripts/init-cluster.sh` | root uživatel; `addShard` ×3 | root: zkusí se přihlásit; shardy: porovná s `listShards` |
| 3a | → `scripts/setup-collections.js` | `enableSharding`, `chunkSize` 1 MB, kolekce s `$jsonSchema` validátorem, `shardCollection`, sekundární indexy, aplikační uživatel a uživatel jen pro čtení | existující kolekce → `collMod`; shardovaná → přeskočí; `createIndex` je idempotentní; uživatel se kontroluje |
| 3b | → `mongoimport` | import CSV s typy podle `scripts/fields/*.fields` | importuje **jen do prázdné kolekce** |

Příkaz `docker compose up -d` lze tedy pustit opakovaně. Druhé spuštění trvá asi 7 s
a skript jen vypíše, že import přeskočil.

### 4.8 Omezení prostředků

Limity jsou popsané v kapitole 3.3. Inicializační služby limit nemají, protože běží jen
několik sekund.

## 5. Případ užití

Databáze slouží jako úložiště objednávek internetového tržiště a zároveň se nad ní dělají
přehledy: tržby v čase, prodejnost kategorií, doručování, rozdělení zákazníků do skupin
a zboží kupované společně.

MongoDB se mi k tomu hodila hlavně proto, že objednávka je přirozeně dokument. Má různý
počet položek a některá pole nemusí mít vůbec, třeba datum doručení u nedoručené
objednávky. Dokumenty lze ukládat vnořené i odděleně a spojit je až v dotazu přes `$lookup`
(Q5). Agregace zvládnou přímo na serveru i složitější výpočty, například klouzavé průměry
nebo percentily (Q1–Q9). Přes volnější strukturu si data hlídá validace `$jsonSchema`
(Q10). Sharding a replikace jsou součástí databáze, takže je nemusí řešit
aplikace. U objednávek a plateb je pro mě také důležité, že se potvrzený zápis neztratí.

Redis drží data hlavně v paměti a hodí se spíš na cache, košík nebo přihlášené uživatele.
Replikuje asynchronně, takže při výpadku může zmizet i potvrzený zápis, a souhrnné dotazy
přes celý cluster jsou v něm omezené.

Apache Cassandra je výborná na velké objemy zápisů, když předem víme, na co se budeme ptát.
Pro každý dotaz se v ní navrhuje vlastní tabulka. Nemá spojování tabulek a `GROUP BY` umí jen
podle primárního klíče, takže by se v ní různé přehledy dělaly špatně. Navíc upřednostňuje
dostupnost a u plateb by bylo potřeba číst i zapisovat s úrovní QUORUM.

## 6. Výhody a nevýhody řešení

**Výhody**

- V každém replica setu může vypadnout jeden uzel a potvrzená data se neztratí (Q14).
- Data i zápisy jsou rozložené rovnoměrně, odchylka je menší než 1 % (Q13).
- Objednávka a její položky leží vždy na stejném shardu.
- Celý cluster se nastaví sám. První spuštění trvalo asi 65 s, další kolem 7 s.
- Databáze odmítne dokument, který neodpovídá schématu.
- Přihlašují se klienti i uzly mezi sebou, klíč vzniká až při startu, hesla jsou jen
  v `.env` a ven vedou pouze 2 porty.

**Nevýhody**

- Všechno běží na jednom počítači. Když vypadne, vypadne celý cluster.
- Router je jen jeden, bez něj se klienti k datům nedostanou.
- Dotazy, které nehledají podle shard key, musí na všechny shardy (Q12 b). U rozsahu
  `order_id` se navíc nepoužije ani index (Q12 c).
- Na 40 MB dat je takový cluster zbytečně velký. Běží v něm 13 procesů a zabírá asi 3,5 GB
  paměti, přitom by stačil jeden replica set.
- Bez TLS putují data vnitřní sítí nešifrovaně.
- Unikátnost lze zaručit jen u indexů začínajících shard key, například u e-mailu
  zákazníka tedy ne.

## 7. Garance: CAP a PACELC

### 7.1 CAP

V každém shardu může být najednou jen jeden PRIMARY a musí mít podporu většiny uzlů. Když se
síť rozdělí, strana se 2 uzly ze 3 si PRIMARY zvolí a pracuje dál. Strana s jedním uzlem
ho nemá, takže odmítá zápisy a nejde z ní číst ani s nastavením `primary`.

S `writeConcern: majority` a `readPreference: primary` se tedy cluster chová jako **CP**,
dává přednost konzistenci před dostupností. Je to vidět v Q14: když z shardu zbyl jediný
uzel, `mongos` nenašel primár a zápis po 15 s odmítl. Vypršelo i čtení z primáru.

Klient si může říct o větší dostupnost. S `readPreference: secondaryPreferred`
a `readConcern: "available"` dostal data i bez primáru, a to za 3 ms (Q14). Musí ale počítat
s tím, že můžou být zastaralá nebo obsahovat osiřelé dokumenty z nedokončeného přesunu.

U objednávek a plateb mi toto chování vyhovuje. Ztracená nebo zdvojená platba je horší než
asi 10 s čekání na volbu nového primáru. Výpadek se navíc týká jen třetiny dat, ostatní
shardy fungují dál.

| Nastavení | Kde | Hodnota | Dopad |
|---|---|---|---|
| `writeConcern` | výchozí v clusteru | `{ w: "majority" }` | potvrzený zápis je na 2 ze 3 uzlů a v žurnálu → přežije výpadek primáru |
| `readConcern` | výchozí | `local` | čte z primáru, nejnovější data (data čerstvě zapsaná `w:1` by mohla být při failoveru odvolána) |
| `readConcern` | volitelně | `majority` / `linearizable` | jen data potvrzená většinou / navíc ověření, že primár je stále primár |
| `readPreference` | výchozí | `primary` | čtení vlastních zápisů |

### 7.2 PACELC

Podle modelu PACELC patří toto nastavení do kategorie **PC/EC**. Při rozdělení sítě vítězí
konzistence, jak je popsáno výše. Stejně je to i v běžném provozu, kdy se zápis potvrdí až po
uložení na většinu uzlů a do žurnálu, takže trvá déle.

Abadi (2012) řadí MongoDB mezi PA/EC, tehdy ale byl výchozí zápis `w: 1`. Od verze 5.0 je
výchozí `w: "majority"` a tím se databáze posunula k PC/EC. Úroveň si jde zvolit u každé
operace zvlášť. S `w: 1` a čtením ze SECONDARY se chování blíží EL: odpověď je rychlejší, ale
při výpadku se může ztratit zápis a čtení může vrátit starší data.

Rozdíl jsem ověřila měřením v Q15. Každá operace proběhla 300× na neshardované kolekci
v jednom replica setu a měřila se doba od klienta přes `mongos` k shardu a zpět:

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

Zápis s `majority` je 3,6× pomalejší než s `w: 1`. Překvapivě za to ale nemůže počet kopií,
nýbrž žurnál. Zápis s `w: 3` bez žurnálu je rychlejší než `majority`, zatímco
`w: 3, j: true` vychází stejně. `majority` totiž na žurnál čeká automaticky
(`writeConcernMajorityJournalDefault: true`). Hodnota `w: 3` se do provozu stejně nehodí,
protože by se zápisy zastavily při výpadku jediného uzlu.

Čtení s `majority` nestojí skoro nic navíc. `linearizable` je asi 8× pomalejší, protože si
primár musí u většiny ověřit, že je stále primárem. Všechny uzly jsou na jednom počítači,
takže se síť v měření téměř neprojeví. Mezi vzdálenými servery by byl rozdíl mezi `w: 1`
a `majority` větší o cestu k nejbližší replice.

## 8. Další specifika

**Volba shard key.** Klíč jsem vybírala podle metrik z `analyzeShardKey`, tedy kardinality,
frekvence a monotónnosti. Zdůvodnění je v kapitole 3.4 a čísla pro 4 kandidáty v Q11.

**Ověření distribuce.** Rozložení ukazuje `sh.status()` a `getShardDistribution()` ve
skriptu `scripts/check.sh` a `$shardedDataDistribution` ve stejném skriptu a v Q13.

**Validace schématu.** Všechny tři kolekce mají od vytvoření validátor `$jsonSchema`
(`scripts/setup-collections.js`). Kontroluje:

- povinná pole a datové typy (string, date, int, double),
- rozsahy: `payment_installments` 1–24, `price`, `freight_value` a `payment_value` nejméně 0,
  `order_item_id` nejméně 1. V datech je nanejvýš 12 splátek. Hranici 24 jsem nechala
  s rezervou, aby se schéma nemuselo měnit, kdyby obchod nabídku splátek rozšířil,
- povolené hodnoty: 12 států, 6 stavů objednávky, 4 typy platby a 20 kategorií,
- tvar e-mailu regulárním výrazem.

Nastavení `validationLevel: "strict"` kontroluje všechny vkládané i měněné dokumenty
a `validationAction: "error"` neplatný zápis odmítne. Q10 ukazuje dokument, který poruší
6 pravidel najednou a skončí chybou 121.

**Velikost chunku.** Inicializační skript nastaví
`config.settings { _id: "chunksize", value: 1 }`, tedy 1 MB místo 128 MB. Od verze 7.0
MongoDB chunky automaticky nedělí a balancer se řídí objemem dat. Zasáhne, až když se
nejplnější a nejprázdnější shard liší o víc než trojnásobek velikosti chunku. Na jednom
shardu má kolekce nejvýš asi 6 MB, takže by při 128 MB nezasáhl nikdy. S 1 MB zasáhne při
rozdílu nad 3 MB. Největší rozdíl je teď 95 KB u `orders`, proto se nic nepřesouvalo. Ruční
dělení přes `sh.splitAt()` nebylo potřeba, protože hashované shardování prázdné kolekce
vytvoří na každém shardu chunk předem.

**Správce na každém shardu.** `init-replset.sh` vytváří na shardech místního správce, aby na
nich nezůstala otevřená localhost exception (kapitola 3.9). Je to krok navíc oproti běžnému
postupu.

Odlišnosti od doporučeného nasazení jsou v kapitole 2, další řešení nemá.

## 9. Dataset

### 9.1 Zdroj a generování

Data jsou vygenerovaná skriptem [`data/generate_data.py`](data/generate_data.py). Používá
knihovnu Faker s brazilskou lokalizací `pt_BR` a NumPy. Seed je pevně 42, takže
každé spuštění vytvoří stejné soubory. Struktura vychází z veřejného datasetu *Brazilian
E-Commerce Public Dataset by Olist* na Kaggle, samotná data z něj převzatá nejsou.

Aby měly dotazy co ukázat, jsou v datech záměrně souvislosti, jaké by měl
skutečný obchod. Objednávek postupně přibývá a na Black Friday vyskočí, cena závisí na
kategorii a doprava na vzdálenosti prodejce. Na severovýchod se doručuje déle, objednávky
placené přes boleto se častěji ruší, některé kategorie se kupují spolu a část zákazníků
se vrací. V datech jsou i pole, která se na shard key hodí, a pole, která
se nehodí, aby šla v Q11 porovnat.

### 9.2 Soubory a datové typy

| Soubor | Záznamů | Sloupců | Velikost | Kolekce |
|---|---|---|---|---|
| `data/customers.csv` | 15 000 | 8 | 1,5 MB | `customers` |
| `data/orders.csv` | 50 000 | 11 | 6,5 MB | `orders` |
| `data/order_items.csv` | 87 489 | 8 | 4,9 MB | `order_items` |

Soubory jsou v CSV s hlavičkou a kódováním UTF-8. Nahrává je `mongoimport` a typy bere ze
souborů `scripts/fields/*.fields` (`--columnsHaveTypes`): řetězce, `date` ve formátu
`2006-01-02 15:04:05`, `int32` a `double`. Díky `--ignoreBlanks` prázdná hodnota v dokumentu
úplně chybí a neukládá se jako prázdný řetězec.

- `customers`: `customer_id` (C00000001…), `customer_unique_id`, `customer_name`,
  `customer_email`, `customer_city`, `customer_state` (12 brazilských států),
  `customer_zip_prefix` (řetězec, aby se neztratily úvodní nuly) a `registration_date`.
- `orders`: `order_id` (O00000001…), `customer_id` s vazbou na zákazníka, `customer_state`,
  `order_status` (6 stavů), 4 časová pole, `payment_type`, `payment_installments` (int)
  a `payment_value` (double).
- `order_items`: `order_id` s vazbou na objednávku, `order_item_id` (1–5, int),
  `product_id`, `product_category` (20 kategorií), `seller_id`, `seller_state`, `price`
  a `freight_value` (double).

Položky by šlo vnořit přímo do objednávky. Nechala jsem je zvlášť, protože se s nimi často
pracuje samostatně (Q2, Q6, Q9) a objednávky se naopak často čtou bez nich (Q1, Q3, Q7).
Mají stejný shard key, takže leží na stejném shardu a do jednoho dokumentu se dají složit až
v dotazu (Q5). Kdyby byl do objednávky vnořený i zákazník, opakovaly by se jeho údaje
u každého nákupu.

### 9.3 Analýza v Pythonu

Celá analýza i s výstupy je v notebooku [`data/analyza_dat.ipynb`](data/analyza_dat.ipynb),
verze knihoven v [`data/requirements.txt`](data/requirements.txt). Hlavní zjištění:

- **Rozměry a typy.** customers má 15 000 řádků a 8 sloupců, orders 50 000 a 11, order_items
  87 489 a 8. Typy odpovídají popisu výše, jen `customer_zip_prefix` načte pandas jako
  číslo (int64). Do MongoDB se proto importuje jako řetězec.
- **Chybějící hodnoty** mají vždy vysvětlení. Datum doručení
  (`order_delivered_customer_date`) nemá 7 228 nedoručených objednávek a `order_approved_at`
  chybí u 897 zrušených objednávek placených přes boleto, protože platba nedorazila.
- **Číselné hodnoty.** Průměrná objednávka má hodnotu 289,80, medián je 218,58 a maximum
  2 606, rozdělení je tedy zešikmené doprava. Průměrná cena položky je 144 a doprava 21,6. Na
  objednávku připadá 1,75 položky a 3,29 splátky.
- **Kategorie.** Státy jsou zastoupené velmi nerovnoměrně, SP má 42,6 %, RJ 13,2 % a CE jen
  1,9 %. Doručených je 85,5 % objednávek. Kartou se platí v 73,5 % případů, přes boleto
  v 19,3 %.
- **Grafy** ukazují zákazníky podle státu, rozdělení hodnoty objednávek a jejich počet po
  měsících, 10 nejčastějších kategorií a podíl zpožděných doručení podle státu a měsíce.
- **Propojení souborů.** Každá objednávka má existujícího zákazníka i položky a každá položka
  existující objednávku (100 %). Alespoň jednou nakoupilo 77,4 % zákazníků, v průměru
  připadá na zákazníka 4,31 objednávky.
- **Závislosti.** Pozdě dorazilo 15,1 % zásilek. Doprava od prodejce ze stejného státu stojí
  průměrně 14,27, z jiného 28,87. Platby přes boleto končí zrušením v 9,3 % případů, platby
  kartou v 2,5 %.

### 9.4 Data v clusteru

| Kolekce | Dokumentů | Velikost dat | Chunky | Na shard |
|---|---|---|---|---|
| customers | 15 000 | ~4,1 MB | 3 (1 na shard) | ~5 000, ~1,35 MB |
| orders | 50 000 | ~16,7 MB | 3 | ~16 700, ~5,5 MB |
| order_items | 87 489 | ~17,9 MB | 3 | ~29 200, ~5,9 MB |

Velikosti platí pro nekomprimované dokumenty (`ownedSizeBytes`
z `$shardedDataDistribution`), na disku zaberou méně. Každý shard drží svoje data třikrát.
V klidu je zpoždění replikace 0 s. Po výpadku uzel dohnal asi minutu chybějících operací
zhruba za 1 s (Q14). Používám výchozí úrovně `w: "majority"`, `readConcern: local`
a `readPreference: primary` (kapitola 7).

## 10. Dotazy

Všech 15 dotazů je níže i v [queries.txt](queries.txt) ve formátu: zadání, přesný příkaz,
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
| 13 | **Cluster:** distribuce dat | `$shardedDataDistribution`, `config.chunks` |
| 14 | **Cluster:** výpadek uzlů a obnovení | `docker compose kill/start`, `rs.status()`, read/write concern |
| 15 | **Cluster:** PACELC měření latence | `writeConcern`, `readConcern`, `readPreference` |

Plné znění dotazů:

### Dotaz 1 – Měsíční tržby, meziměsíční růst a klouzavý průměr

**Zadání**:

Pro každý měsíc spočítej počet platných objednávek (bez stavů canceled a unavailable),
tržbu, průměrnou hodnotu objednávky, meziměsíční změnu tržby v % a tříměsíční
klouzavý průměr tržby.

**Příkaz** (scripts/queries/q01.js; spuštění: docker compose exec mongos1 bash /scripts/query.sh 1):

```js
// Q1 – Měsíční tržby, průměrná objednávka, meziměsíční růst a klouzavý průměr
db.orders.aggregate([
  { $match: { order_status: { $nin: ["canceled", "unavailable"] } } },
  { $group: {
      _id: { $dateTrunc: { date: "$order_purchase_timestamp", unit: "month" } },
      orders:    { $sum: 1 },
      revenue:   { $sum: "$payment_value" },
      avg_order: { $avg: "$payment_value" } } },
  { $setWindowFields: {
      sortBy: { _id: 1 },
      output: {
        prev_revenue:   { $shift: { output: "$revenue", by: -1 } },
        revenue_3m_avg: { $avg: "$revenue", window: { documents: [-2, 0] } } } } },
  { $project: {
      _id: 0,
      month:     { $dateToString: { date: "$_id", format: "%Y-%m" } },
      orders: 1,
      revenue:   { $round: ["$revenue", 0] },
      avg_order: { $round: ["$avg_order", 2] },
      mom_pct:   { $cond: [ { $eq: ["$prev_revenue", null] }, null,
                   { $round: [ { $multiply: [100, { $divide: [
                       { $subtract: ["$revenue", "$prev_revenue"] }, "$prev_revenue"] }] }, 1] } ] },
      revenue_3m_avg: { $round: ["$revenue_3m_avg", 0] } } },
  { $sort: { month: 1 } }
]).forEach(row);
```

**Výstup** (všech 24 měsíců):

```text
{"orders":1095,"month":"2023-01","revenue":299704,"avg_order":273.7,"mom_pct":null,"revenue_3m_avg":299704}
{"orders":1044,"month":"2023-02","revenue":310874,"avg_order":297.77,"mom_pct":3.7,"revenue_3m_avg":305289}
{"orders":1432,"month":"2023-03","revenue":412712,"avg_order":288.21,"mom_pct":32.8,"revenue_3m_avg":341097}
{"orders":1441,"month":"2023-04","revenue":400885,"avg_order":278.2,"mom_pct":-2.9,"revenue_3m_avg":374824}
{"orders":1442,"month":"2023-05","revenue":418849,"avg_order":290.46,"mom_pct":4.5,"revenue_3m_avg":410816}
{"orders":1571,"month":"2023-06","revenue":458313,"avg_order":291.73,"mom_pct":9.4,"revenue_3m_avg":426016}
{"orders":1645,"month":"2023-07","revenue":480887,"avg_order":292.33,"mom_pct":4.9,"revenue_3m_avg":452683}
{"orders":1680,"month":"2023-08","revenue":504645,"avg_order":300.38,"mom_pct":4.9,"revenue_3m_avg":481282}
{"orders":1558,"month":"2023-09","revenue":448596,"avg_order":287.93,"mom_pct":-11.1,"revenue_3m_avg":478043}
{"orders":1635,"month":"2023-10","revenue":487508,"avg_order":298.17,"mom_pct":8.7,"revenue_3m_avg":480250}
{"orders":3543,"month":"2023-11","revenue":1019995,"avg_order":287.89,"mom_pct":109.2,"revenue_3m_avg":652033}
{"orders":2185,"month":"2023-12","revenue":644089,"avg_order":294.78,"mom_pct":-36.9,"revenue_3m_avg":717197}
{"orders":1616,"month":"2024-01","revenue":472512,"avg_order":292.4,"mom_pct":-26.6,"revenue_3m_avg":712198}
{"orders":1551,"month":"2024-02","revenue":458084,"avg_order":295.35,"mom_pct":-3.1,"revenue_3m_avg":524895}
{"orders":1936,"month":"2024-03","revenue":532162,"avg_order":274.88,"mom_pct":16.2,"revenue_3m_avg":487586}
{"orders":1922,"month":"2024-04","revenue":558093,"avg_order":290.37,"mom_pct":4.9,"revenue_3m_avg":516113}
{"orders":2058,"month":"2024-05","revenue":593792,"avg_order":288.53,"mom_pct":6.4,"revenue_3m_avg":561349}
{"orders":1981,"month":"2024-06","revenue":569495,"avg_order":287.48,"mom_pct":-4.1,"revenue_3m_avg":573793}
{"orders":2121,"month":"2024-07","revenue":630023,"avg_order":297.04,"mom_pct":10.6,"revenue_3m_avg":597770}
{"orders":2187,"month":"2024-08","revenue":645998,"avg_order":295.38,"mom_pct":2.5,"revenue_3m_avg":615172}
{"orders":2104,"month":"2024-09","revenue":615858,"avg_order":292.71,"mom_pct":-4.7,"revenue_3m_avg":630626}
{"orders":2278,"month":"2024-10","revenue":662083,"avg_order":290.64,"mom_pct":7.5,"revenue_3m_avg":641313}
{"orders":4643,"month":"2024-11","revenue":1319773,"avg_order":284.25,"mom_pct":99.3,"revenue_3m_avg":865904}
{"orders":2965,"month":"2024-12","revenue":850949,"avg_order":287,"mom_pct":-35.5,"revenue_3m_avg":944268}
```

**Vysvětlení**:

- `$match` vyřadí zrušené a nedostupné objednávky. Podmínka není na shard key, proto ji
  mongos rozešle na všechny 3 shardy a každý ji vyhodnotí nad svou částí dat.
- `$group` seskupí objednávky podle začátku měsíce (`$dateTrunc` unit "month").
  V shardovaném clusteru se `$group` dělí na dvě fáze: každý shard spočítá dílčí
  součty a počty a slučující shard (merger) je sečte. `$avg` se slučuje přes součet a
  počet, ne jako průměr průměrů.
- `$setWindowFields` běží až na sloučených datech, setříděných podle měsíce. `$shift`
  (by: -1) vrátí tržbu předchozího měsíce, `$avg` s oknem documents [-2, 0] spočítá
  průměr aktuálního a dvou předchozích měsíců.
- `$project` spočítá meziměsíční změnu v %; první měsíc nemá předchůdce, proto null.

**Interpretace**:

- Tržby rostou: stejné měsíce roku 2024 jsou o 29–58 % výš než v roce 2023
  (leden 300 tis. → 473 tis., listopad 1,02 mil. → 1,32 mil.).
- Výrazná sezónnost: listopad (Black Friday) přináší skok o +109 % (2023) a +99 % (2024),
  v prosinci a lednu následuje propad o 27–37 %. Klouzavý průměr vyhlazuje tento
  jednorázový výkyv a lépe ukazuje trend.
- Průměrná objednávka je stabilní (274–300), růst tedy tvoří počet objednávek,
  ne jejich hodnota. Listopadovou špičku dělají zákazníci, kteří nakupují víc
  objednávek, ne dražší objednávky.

### Dotaz 2 – Kategorie podle tržeb: podíl, kumulativní podíl, pořadí a náklady na dopravu

**Zadání**:

Pro každou kategorii produktů spočítej počet položek, počet různých objednávek,
tržbu, průměrnou cenu, podíl dopravy na tržbě, podíl kategorie na celkové tržbě,
kumulativní podíl (Paretova analýza) a pořadí.

**Příkaz** (scripts/queries/q02.js; docker compose exec mongos1 bash /scripts/query.sh 2):

```js
// Q2 – Kategorie podle tržeb: tržba, doprava, počet objednávek, podíl na celku a pořadí
db.order_items.aggregate([
  { $group: {
      _id: "$product_category",
      items:     { $sum: 1 },
      orders:    { $addToSet: "$order_id" },
      revenue:   { $sum: "$price" },
      freight:   { $sum: "$freight_value" },
      avg_price: { $avg: "$price" } } },
  { $setWindowFields: {
      sortBy: { revenue: -1 },
      output: {
        rank:          { $rank: {} },
        total_revenue: { $sum: "$revenue", window: { documents: ["unbounded", "unbounded"] } },
        cum_revenue:   { $sum: "$revenue", window: { documents: ["unbounded", "current"] } } } } },
  { $project: {
      _id: 0, rank: 1, category: "$_id", items: 1,
      orders:      { $size: "$orders" },
      revenue:     { $round: ["$revenue", 0] },
      avg_price:   { $round: ["$avg_price", 2] },
      freight_pct: { $round: [ { $multiply: [100, { $divide: ["$freight", "$revenue"] }] }, 1] },
      share_pct:   { $round: [ { $multiply: [100, { $divide: ["$revenue", "$total_revenue"] }] }, 1] },
      cum_pct:     { $round: [ { $multiply: [100, { $divide: ["$cum_revenue", "$total_revenue"] }] }, 1] } } },
  { $sort: { rank: 1 } }
]).forEach(row);
```

**Výstup** (všech 20 kategorií):

```text
{"items":10040,"rank":1,"category":"computers_accessories","orders":9470,"revenue":2018734,"avg_price":201.07,"freight_pct":9.8,"share_pct":16,"cum_pct":16}
{"items":5737,"rank":2,"category":"electronics","orders":4926,"revenue":1648689,"avg_price":287.38,"freight_pct":6.8,"share_pct":13.1,"cum_pct":29.1}
{"items":3438,"rank":3,"category":"office_furniture","orders":3342,"revenue":1078922,"avg_price":313.82,"freight_pct":12.5,"share_pct":8.6,"cum_pct":37.7}
{"items":10379,"rank":4,"category":"perfumery","orders":9661,"revenue":998690,"avg_price":96.22,"freight_pct":20.2,"share_pct":7.9,"cum_pct":45.6}
{"items":5651,"rank":5,"category":"telephony","orders":5441,"revenue":951417,"avg_price":168.36,"freight_pct":11.6,"share_pct":7.6,"cum_pct":53.2}
{"items":4827,"rank":6,"category":"cool_stuff","orders":4642,"revenue":880918,"avg_price":182.5,"freight_pct":10.7,"share_pct":7,"cum_pct":60.1}
{"items":5719,"rank":7,"category":"bed_bath_table","orders":5507,"revenue":619406,"avg_price":108.31,"freight_pct":21.6,"share_pct":4.9,"cum_pct":65.1}
{"items":4434,"rank":8,"category":"garden_tools","orders":4271,"revenue":588182,"avg_price":132.65,"freight_pct":19.7,"share_pct":4.7,"cum_pct":69.7}
{"items":7050,"rank":9,"category":"housewares","orders":6487,"revenue":578838,"avg_price":82.1,"freight_pct":24.1,"share_pct":4.6,"cum_pct":74.3}
{"items":3447,"rank":10,"category":"furniture_decor","orders":3318,"revenue":534123,"avg_price":154.95,"freight_pct":20.4,"share_pct":4.2,"cum_pct":78.6}
{"items":2125,"rank":11,"category":"watches_gifts","orders":2083,"revenue":475834,"avg_price":223.92,"freight_pct":8.6,"share_pct":3.8,"cum_pct":82.3}
{"items":5403,"rank":12,"category":"health_beauty","orders":4833,"revenue":410454,"avg_price":75.97,"freight_pct":25.9,"share_pct":3.3,"cum_pct":85.6}
{"items":3435,"rank":13,"category":"sports_leisure","orders":3329,"revenue":384163,"avg_price":111.84,"freight_pct":17.5,"share_pct":3,"cum_pct":88.7}
{"items":2356,"rank":14,"category":"construction_tools","orders":2130,"revenue":372016,"avg_price":157.9,"freight_pct":17.4,"share_pct":3,"cum_pct":91.6}
{"items":2820,"rank":15,"category":"baby","orders":2709,"revenue":299051,"avg_price":106.05,"freight_pct":18.8,"share_pct":2.4,"cum_pct":94}
{"items":1822,"rank":16,"category":"toys","orders":1699,"revenue":194581,"avg_price":106.8,"freight_pct":18.4,"share_pct":1.5,"cum_pct":95.5}
{"items":3948,"rank":17,"category":"stationery","orders":3819,"revenue":175085,"avg_price":44.35,"freight_pct":44.5,"share_pct":1.4,"cum_pct":96.9}
{"items":1925,"rank":18,"category":"fashion_bags","orders":1890,"revenue":170014,"avg_price":88.32,"freight_pct":22.3,"share_pct":1.3,"cum_pct":98.3}
{"items":2472,"rank":19,"category":"pet_shop","orders":2446,"revenue":167556,"avg_price":67.78,"freight_pct":29.1,"share_pct":1.3,"cum_pct":99.6}
{"items":461,"rank":20,"category":"auto","orders":460,"revenue":50965,"avg_price":110.55,"freight_pct":16.9,"share_pct":0.4,"cum_pct":100}
```

**Vysvětlení**:

- Pracuje s kolekcí order_items (87 489 položek). `$group` podle product_category
  sčítá cenu a dopravu; `$addToSet` sbírá unikátní order_id, takže počet objednávek
  v kategorii nezapočítá dvakrát objednávku se dvěma položkami stejné kategorie.
- `$setWindowFields` setřídí kategorie sestupně podle tržby a v jednom průchodu
  spočítá `$rank` (pořadí), celkový součet (okno unbounded–unbounded) a průběžný
  kumulativní součet (unbounded–current).
- `$project` z toho odvodí procentní podíly; `$size` převede množinu order_id na počet.

**Interpretace**:

- Tržby jsou koncentrované: první 2 kategorie (computers_accessories, electronics)
  tvoří 29 % tržeb, prvních 6 kategorií 60 % a prvních 12 kategorií 86 %.
- Pořadí podle tržby a podle počtu položek se liší: perfumery má nejvíc položek
  (10 379), ale je až 4. v tržbě kvůli nízké průměrné ceně (96).
- Podíl dopravy je nepřímo úměrný ceně: u levného zboží (stationery 44,5 %,
  pet_shop 29 %) je doprava podstatná část ceny, u elektroniky jen 6,8 %. Kandidáti
  na minimální hodnotu objednávky nebo dopravu zdarma od určité částky.

### Dotaz 3 – Spolehlivost doručení podle státu zákazníka

**Zadání**:

Pro doručené objednávky spočítej podle státu zákazníka průměrnou dobu doručení,
90. percentil doby doručení, podíl objednávek doručených po odhadovaném termínu
a průměrné zpoždění těch, které se opozdily. Seřaď od nejhoršího podílu zpoždění.

**Příkaz** (scripts/queries/q03.js; docker compose exec mongos1 bash /scripts/query.sh 3):

```js
// Q3 – Spolehlivost doručení podle státu: průměrná a 90. percentil doby doručení,
//      podíl zpožděných objednávek a průměrné zpoždění těch zpožděných
db.orders.aggregate([
  { $match: { order_status: "delivered" } },
  { $project: {
      customer_state: 1,
      delivery_days: { $dateDiff: { startDate: "$order_purchase_timestamp",
                                    endDate: "$order_delivered_customer_date", unit: "day" } },
      delay_days:    { $dateDiff: { startDate: "$order_estimated_delivery_date",
                                    endDate: "$order_delivered_customer_date", unit: "day" } } } },
  { $group: {
      _id: "$customer_state",
      delivered:        { $sum: 1 },
      avg_delivery:     { $avg: "$delivery_days" },
      p90_delivery:     { $percentile: { input: "$delivery_days", p: [0.9], method: "approximate" } },
      late:             { $sum: { $cond: [ { $gt: ["$delay_days", 0] }, 1, 0 ] } },
      avg_delay_late:   { $avg: { $cond: [ { $gt: ["$delay_days", 0] }, "$delay_days", "$$REMOVE" ] } } } },
  { $project: {
      _id: 0, state: "$_id", delivered: 1,
      avg_delivery_days: { $round: ["$avg_delivery", 1] },
      p90_delivery_days: { $arrayElemAt: ["$p90_delivery", 0] },
      late_pct:          { $round: [ { $multiply: [100, { $divide: ["$late", "$delivered"] }] }, 1] },
      avg_delay_of_late: { $round: ["$avg_delay_late", 1] } } },
  { $sort: { late_pct: -1 } }
]).forEach(row);
```

**Výstup** (všech 12 států):

```text
{"delivered":1379,"state":"DF","avg_delivery_days":24.6,"p90_delivery_days":34,"late_pct":19.8,"avg_delay_of_late":5.4}
{"delivered":1116,"state":"GO","avg_delivery_days":24.7,"p90_delivery_days":35,"late_pct":19,"avg_delay_of_late":5.9}
{"delivered":789,"state":"CE","avg_delivery_days":28.4,"p90_delivery_days":38,"late_pct":17.7,"avg_delay_of_late":6}
{"delivered":2188,"state":"SC","avg_delivery_days":22.1,"p90_delivery_days":31,"late_pct":17.6,"avg_delay_of_late":5.1}
{"delivered":1806,"state":"BA","avg_delivery_days":28.3,"p90_delivery_days":37,"late_pct":17.5,"avg_delay_of_late":5.1}
{"delivered":1256,"state":"PE","avg_delivery_days":28.4,"p90_delivery_days":38,"late_pct":17.4,"avg_delay_of_late":5.7}
{"delivered":2195,"state":"PR","avg_delivery_days":22.1,"p90_delivery_days":31,"late_pct":16.2,"avg_delay_of_late":5.9}
{"delivered":2593,"state":"RS","avg_delivery_days":21.8,"p90_delivery_days":31,"late_pct":15.7,"avg_delay_of_late":5.5}
{"delivered":895,"state":"ES","avg_delivery_days":17.5,"p90_delivery_days":26,"late_pct":14.1,"avg_delay_of_late":5}
{"delivered":5706,"state":"RJ","avg_delivery_days":17.1,"p90_delivery_days":25,"late_pct":13.1,"avg_delay_of_late":4.7}
{"delivered":4425,"state":"MG","avg_delivery_days":17.1,"p90_delivery_days":25,"late_pct":12.3,"avg_delay_of_late":4.9}
{"delivered":18424,"state":"SP","avg_delivery_days":16.3,"p90_delivery_days":25,"late_pct":11.5,"avg_delay_of_late":5}
```

**Vysvětlení**:

- `$match` vybere jen doručené objednávky (jen ty mají datum doručení).
- `$project` spočítá dvě odvozené hodnoty pomocí `$dateDiff`: dobu doručení
  (nákup → doručení) a zpoždění (odhad → skutečné doručení; kladné = pozdě).
- `$group` podle customer_state: `$percentile` (od MongoDB 7.0, method "approximate"
  = algoritmus t-digest, slučitelný mezi shardy) dává 90. percentil; podmíněný
  `$sum` počítá zpožděné; $`$REMOVE` vyřadí včas doručené z průměru zpoždění.

**Interpretace**:

- SP (43 % objednávek a 42 % položek od prodejců z SP) má nejrychlejší doručení (16,3 dne) a
  nejmenší podíl zpoždění (11,5 %). Jihovýchod (SP, RJ, MG, ES) je celkově nejlepší.
- Nejdelší doby doručení mají severovýchodní státy (CE, PE, BA: ~28 dní, p90 37–38).
- Nejvíc zpožděných objednávek ale mají DF a GO (~19–20 %), ne nejvzdálenější státy:
  odhad termínu je pro severovýchod zřejmě nastaven s větší rezervou. Pro DF a GO by
  bylo vhodné odhad prodloužit nebo zlepšit logistiku.
- Průměrné zpoždění zpožděných objednávek je všude podobné (4,7–6 dní).

### Dotaz 4 – 10 zákazníků s nejvyšší útratou, doplněných o údaje z customers (`$lookup`)

**Zadání**:

Najdi 10 zákazníků s nejvyšší celkovou útratou za platné objednávky; uveď počet
objednávek, průměrnou objednávku, datum prvního a posledního nákupu a z kolekce
customers jméno, stát a datum registrace.

**Příkaz** (scripts/queries/q04.js; docker compose exec mongos1 bash /scripts/query.sh 4):

```js
// Q4 – 10 zákazníků s nejvyšší útratou: útrata, počet objednávek, první/poslední nákup,
//      doplněno o jméno, stát a datum registrace z kolekce customers ($lookup)
db.orders.aggregate([
  { $match: { order_status: { $nin: ["canceled", "unavailable"] } } },
  { $group: {
      _id: "$customer_id",
      spent:  { $sum: "$payment_value" },
      orders: { $sum: 1 },
      first:  { $min: "$order_purchase_timestamp" },
      last:   { $max: "$order_purchase_timestamp" } } },
  { $sort: { spent: -1 } },
  { $limit: 10 },
  { $lookup: { from: "customers", localField: "_id", foreignField: "customer_id", as: "c" } },
  { $unwind: "$c" },
  { $project: {
      _id: 0, customer_id: "$_id", name: "$c.customer_name", state: "$c.customer_state",
      registered: { $dateToString: { date: "$c.registration_date", format: "%Y-%m-%d" } },
      orders: 1,
      spent:     { $round: ["$spent", 2] },
      avg_order: { $round: [ { $divide: ["$spent", "$orders"] }, 2] },
      first: { $dateToString: { date: "$first", format: "%Y-%m-%d" } },
      last:  { $dateToString: { date: "$last",  format: "%Y-%m-%d" } } } }
]).forEach(row);
```

**Výstup** (10 zákazníků):

```text
{"orders":79,"customer_id":"C00008706","name":"Srta. Beatriz Pires","state":"SP","registered":"2022-06-01","spent":20507.34,"avg_order":259.59,"first":"2023-01-13","last":"2024-12-21"}
{"orders":52,"customer_id":"C00007219","name":"Luiz Henrique Cavalcante","state":"RS","registered":"2022-02-25","spent":17368.45,"avg_order":334.01,"first":"2023-01-31","last":"2024-12-29"}
{"orders":52,"customer_id":"C00006735","name":"Ana Beatriz da Conceição","state":"CE","registered":"2021-03-02","spent":16346.03,"avg_order":314.35,"first":"2023-01-07","last":"2024-12-28"}
{"orders":56,"customer_id":"C00013147","name":"Ravi Lucca Vasconcelos","state":"BA","registered":"2021-02-01","spent":15729.57,"avg_order":280.89,"first":"2023-01-07","last":"2024-12-27"}
{"orders":40,"customer_id":"C00004626","name":"Alice Martins","state":"RS","registered":"2021-09-13","spent":13684.9,"avg_order":342.12,"first":"2023-01-05","last":"2024-12-30"}
{"orders":23,"customer_id":"C00007353","name":"Cauê Nogueira","state":"SP","registered":"2022-03-25","spent":11601.67,"avg_order":504.42,"first":"2023-02-15","last":"2024-09-09"}
{"orders":35,"customer_id":"C00014100","name":"Mateus Rocha","state":"RJ","registered":"2021-11-17","spent":11023.28,"avg_order":314.95,"first":"2023-02-04","last":"2024-12-28"}
{"orders":40,"customer_id":"C00005136","name":"Davi Lucas da Cruz","state":"GO","registered":"2021-11-20","spent":10844.48,"avg_order":271.11,"first":"2023-01-11","last":"2024-12-25"}
{"orders":37,"customer_id":"C00008258","name":"Bruna da Mata","state":"SP","registered":"2022-02-17","spent":10657.27,"avg_order":288.03,"first":"2023-01-10","last":"2024-12-04"}
{"orders":31,"customer_id":"C00002719","name":"Pedro Cunha","state":"MG","registered":"2022-11-02","spent":10321.86,"avg_order":332.96,"first":"2023-01-23","last":"2024-12-11"}
```

**Vysvětlení**:

- `$group` podle customer_id agreguje 50 000 objednávek na ~11 600 zákazníků
  (dílčí skupiny na shardech, sloučení na mergeru).
- `$sort` + `$limit` se optimalizuje na top-k řazení (drží jen 10 nejlepších), takže
  `$lookup` se provede jen pro 10 dokumentů, ne pro všechny zákazníky.
- `$lookup` do customers (shardované podle customer_id): rovnost na shard key
  znamená, že každé vyhledání jde cíleně na jediný shard. `$unwind` převede pole c
  na vnořený dokument, `$project` vybere a zformátuje pole.

**Interpretace**:

- Nejlepší zákaznice C00008706 utratila 20 507 v 79 objednávkách – o 18 % víc než
  druhý zákazník. Většina z top 10 nakupuje pravidelně po celé období 2023–2024.
- C00007353 dosáhl top 10 s jen 23 objednávkami díky nejvyšší průměrné objednávce
  (504), ale naposledy nakoupil v září 2024 – kandidát na reaktivaci (viz Q7).
- Na tuto zákaznici (C00008706) navazuje Q5 a Q12.

### Dotaz 5 – Objednávka s vnořenými položkami a kontrola konzistence plateb

**Zadání**:

Spoj každou objednávku s jejími položkami do jednoho dokumentu a ověř, zda
payment_value odpovídá součtu cen a dopravy položek. Vypiš souhrn kontroly přes
všechny objednávky a jako ukázku nejdražší objednávku zákaznice C00008706 z Q4.

**Příkaz** (scripts/queries/q05.js; docker compose exec mongos1 bash /scripts/query.sh 5):

```js
// Q5 – Objednávka jako jeden dokument s vnořenými položkami ($lookup) a kontrola
//      konzistence: odpovídá payment_value součtu cen a dopravy položek? ($facet:
//      souhrn přes všechny objednávky + ukázka největší objednávky nejlepšího zákazníka z Q4)
db.orders.aggregate([
  { $lookup: {
      from: "order_items", localField: "order_id", foreignField: "order_id", as: "items",
      pipeline: [ { $project: { _id: 0, order_item_id: 1, product_category: 1,
                                seller_state: 1, price: 1, freight_value: 1 } },
                  { $sort: { order_item_id: 1 } } ] } },
  { $addFields: {
      items_total: { $round: [ { $sum: { $map: { input: "$items",
                     in: { $add: ["$$this.price", "$$this.freight_value"] } } } }, 2] } } },
  { $addFields: { diff: { $round: [ { $subtract: ["$payment_value", "$items_total"] }, 2] } } },
  { $facet: {
      consistency: [
        { $group: {
            _id: null,
            orders:         { $sum: 1 },
            consistent:     { $sum: { $cond: [ { $lte: [ { $abs: "$diff" }, 0.01 ] }, 1, 0 ] } },
            without_items:  { $sum: { $cond: [ { $eq: [ { $size: "$items" }, 0 ] }, 1, 0 ] } },
            max_abs_diff:   { $max: { $abs: "$diff" } },
            avg_items:      { $avg: { $size: "$items" } } } },
        { $project: { _id: 0 } } ],
      example: [
        { $match: { customer_id: "C00008706" } },
        { $sort: { payment_value: -1 } },
        { $limit: 1 },
        { $project: { _id: 0, order_id: 1, customer_id: 1, order_status: 1,
                      payment_type: 1, payment_installments: 1, payment_value: 1,
                      items_total: 1, items: 1 } } ]
  } }
]).forEach(d => { d.consistency.forEach(row); d.example.forEach(e => printjson(e)); });
```

**Výstup**:

```text
{"orders":50000,"consistent":50000,"without_items":0,"max_abs_diff":0,"avg_items":1.74978}
{
  order_id: 'O00032519',
  customer_id: 'C00008706',
  order_status: 'delivered',
  payment_type: 'credit_card',
  payment_installments: 7,
  payment_value: 1038.14,
  items: [
    {
      order_item_id: 1,
      product_category: 'housewares',
      seller_state: 'SP',
      price: 45.81,
      freight_value: 9.71
    },
    {
      order_item_id: 2,
      product_category: 'computers_accessories',
      seller_state: 'SP',
      price: 176.88,
      freight_value: 18.95
    },
    {
      order_item_id: 3,
      product_category: 'office_furniture',
      seller_state: 'SC',
      price: 404.82,
      freight_value: 27.25
    },
    {
      order_item_id: 4,
      product_category: 'office_furniture',
      seller_state: 'SC',
      price: 187.58,
      freight_value: 56.49
    },
    {
      order_item_id: 5,
      product_category: 'electronics',
      seller_state: 'SP',
      price: 103.38,
      freight_value: 7.27
    }
  ],
  items_total: 1038.14
}
```

**Vysvětlení**:

- `$lookup` s vnořenou pipeline připojí k objednávce položky z order_items (vazba
  order_id → order_id), vybere jen potřebná pole a seřadí je podle order_item_id.
  Obě kolekce jsou shardované stejným hashed klíčem order_id se stejnými hranicemi
  chunků (viz Q13), takže objednávka a její položky leží na stejném shardu.
- `$map` + `$sum` spočítá součet (price + freight_value) přes pole položek; diff je
  rozdíl proti payment_value.
- `$facet` spustí nad stejným mezivýsledkem dvě nezávislé větve: souhrn kontroly
  (`$group` přes všechny objednávky) a ukázkový dokument.

**Interpretace**:

- Všech 50 000 objednávek je konzistentních (rozdíl 0), žádná objednávka není bez
  položek; průměrně 1,75 položky na objednávku (= 87 489 / 50 000).
- Ukázka ukazuje, jak by vypadal denormalizovaný model (objednávka s vnořenými
  položkami). Data ukládáme odděleně (viz README – Dataset), protože položky se
  analyzují i samostatně (Q2, Q6, Q9), a tento dotaz ukazuje, že vnořený pohled
  jde vytvořit za běhu.

### Dotaz 6 – Vliv vzdálenosti prodejce na cenu dopravy a dobu doručení

**Zadání**:

Rozděl položky podle vzdálenosti prodejce od zákazníka (stejný stát / stejný region
/ jiný region) a pro každou skupinu spočítej podíl položek, průměrnou cenu dopravy,
podíl dopravy na ceně zboží a průměrnou dobu doručení.

**Příkaz** (scripts/queries/q06.js; docker compose exec mongos1 bash /scripts/query.sh 6):

```js
// Q6 – Vliv vzdálenosti prodejce na dopravu a doručení: položky rozdělené na
//      lokální (stejný stát) / stejný region / jiný region; cena dopravy, její podíl
//      na ceně a doba doručení objednávky (údaje o zákazníkovi z orders přes $lookup)
const region = s => ({ $switch: { branches: [
  { case: { $in: [s, ["SP","RJ","MG","ES"]] }, then: "SE" },
  { case: { $in: [s, ["RS","PR","SC"]] },      then: "S"  },
  { case: { $in: [s, ["DF","GO"]] },           then: "CO" } ], default: "NE" } });
db.order_items.aggregate([
  { $lookup: { from: "orders", localField: "order_id", foreignField: "order_id", as: "o",
               pipeline: [ { $project: { _id: 0, customer_state: 1, order_status: 1,
                                         order_purchase_timestamp: 1, order_delivered_customer_date: 1 } } ] } },
  { $unwind: "$o" },
  { $addFields: {
      distance: { $cond: [ { $eq: ["$seller_state", "$o.customer_state"] }, "1_lokální",
                  { $cond: [ { $eq: [ region("$seller_state"), region("$o.customer_state") ] },
                             "2_stejný region", "3_jiný region" ] } ] },
      delivery_days: { $cond: [ { $eq: ["$o.order_status", "delivered"] },
                       { $dateDiff: { startDate: "$o.order_purchase_timestamp",
                                      endDate: "$o.order_delivered_customer_date", unit: "day" } },
                       "$$REMOVE" ] } } },
  { $group: {
      _id: "$distance",
      items:         { $sum: 1 },
      avg_freight:   { $avg: "$freight_value" },
      freight_ratio: { $avg: { $divide: ["$freight_value", "$price"] } },
      avg_delivery:  { $avg: "$delivery_days" } } },
  { $setWindowFields: { output: { all: { $sum: "$items", window: { documents: ["unbounded", "unbounded"] } } } } },
  { $project: {
      _id: 0, distance: "$_id", items: 1,
      items_pct:         { $round: [ { $multiply: [100, { $divide: ["$items", "$all"] }] }, 1] },
      avg_freight:       { $round: ["$avg_freight", 2] },
      freight_of_price_pct: { $round: [ { $multiply: [100, "$freight_ratio"] }, 1] },
      avg_delivery_days: { $round: ["$avg_delivery", 1] } } },
  { $sort: { distance: 1 } }
]).forEach(row);
```

**Výstup**:

```text
{"items":43385,"distance":"1_lokální","items_pct":49.6,"avg_freight":14.27,"freight_of_price_pct":14.7,"avg_delivery_days":17}
{"items":16099,"distance":"2_stejný region","items_pct":18.4,"avg_freight":21.59,"freight_of_price_pct":22.4,"avg_delivery_days":18.7}
{"items":28005,"distance":"3_jiný region","items_pct":32,"avg_freight":33.05,"freight_of_price_pct":34.3,"avg_delivery_days":24.9}
```

**Vysvětlení**:

- Startuje z order_items (stát prodejce), stát zákazníka a data doručení doplní
  `$lookup` z orders (rovnost na shard key order_id → cílené vyhledání).
- Funkce region() v mongosh generuje výraz `$switch`, který převede kód státu na
  brazilský region (SE, S, CO, NE). Do `$cond` se vloží dvakrát (pro prodejce i
  zákazníka); funkce jen skládá dokument pipeline, výpočet běží na serveru.
- delivery_days se počítá jen pro doručené objednávky ($`$REMOVE` jinak pole vynechá,
  takže `$avg` nedoručené ignoruje).
- Druhé `$setWindowFields` bez sortBy a partitionBy spočítá celkový počet položek
  pro výpočet podílu.

**Interpretace**:

- Polovina položek (49,6 %) se prodává v rámci jednoho státu.
- Doprava z jiného regionu je 2,3× dražší (33,05 vs. 14,27) a tvoří třetinu ceny
  zboží; doručení trvá o 8 dní déle (24,9 vs. 17 dní).
- Stejný region je jen mírně horší než lokální prodej v délce doručení
  (18,7 vs. 17 dní), ale o polovinu dražší v dopravě. Sklady v dalších regionech
  by výrazně zkrátily doručení zákazníkům mimo jihovýchod (srov. Q3).

### Dotaz 7 – RFM segmentace zákazníků

**Zadání**:

Pro každého zákazníka spočítej Recency (dny od posledního nákupu k 1. 1. 2025),
Frequency (počet objednávek) a Monetary (útrata), zařaď ho do segmentu a pro
každý segment vypiš počet a podíl zákazníků, průměrné RFM hodnoty a podíl na tržbách.

**Příkaz** (scripts/queries/q07.js; docker compose exec mongos1 bash /scripts/query.sh 7):

```js
// Q7 – RFM segmentace zákazníků (Recency, Frequency, Monetary) k 1. 1. 2025:
//      metriky na zákazníka → segment ($switch) → souhrn segmentu a jeho podíl na tržbách
const REF = ISODate("2025-01-01T00:00:00Z");
db.orders.aggregate([
  { $match: { order_status: { $nin: ["canceled", "unavailable"] } } },
  { $group: {
      _id: "$customer_id",
      last:      { $max: "$order_purchase_timestamp" },
      frequency: { $sum: 1 },
      monetary:  { $sum: "$payment_value" } } },
  { $addFields: { recency: { $dateDiff: { startDate: "$last", endDate: REF, unit: "day" } } } },
  { $addFields: { segment: { $switch: { branches: [
      { case: { $and: [ { $lte: ["$recency", 60] },  { $gte: ["$frequency", 8] } ] }, then: "1 šampioni" },
      { case: { $and: [ { $lte: ["$recency", 120] }, { $gte: ["$frequency", 4] } ] }, then: "2 věrní" },
      { case: { $and: [ { $gt:  ["$recency", 180] }, { $gte: ["$frequency", 4] } ] }, then: "4 ohrožení" },
      { case: { $and: [ { $lte: ["$recency", 90] },  { $lte: ["$frequency", 2] } ] }, then: "3 noví / slibní" },
      { case: { $gt: ["$recency", 365] }, then: "5 spící" } ],
      default: "6 ostatní" } } } },
  { $group: {
      _id: "$segment",
      customers:     { $sum: 1 },
      avg_recency:   { $avg: "$recency" },
      avg_frequency: { $avg: "$frequency" },
      avg_monetary:  { $avg: "$monetary" },
      revenue:       { $sum: "$monetary" } } },
  { $setWindowFields: { output: {
      all_rev:  { $sum: "$revenue",   window: { documents: ["unbounded", "unbounded"] } },
      all_cust: { $sum: "$customers", window: { documents: ["unbounded", "unbounded"] } } } } },
  { $project: {
      _id: 0, segment: "$_id", customers: 1,
      customers_pct: { $round: [ { $multiply: [100, { $divide: ["$customers", "$all_cust"] }] }, 1] },
      avg_recency_days: { $round: ["$avg_recency", 0] },
      avg_frequency:    { $round: ["$avg_frequency", 1] },
      avg_monetary:     { $round: ["$avg_monetary", 0] },
      revenue_pct:      { $round: [ { $multiply: [100, { $divide: ["$revenue", "$all_rev"] }] }, 1] } } },
  { $sort: { segment: 1 } }
]).forEach(row);
```

**Výstup** (6 segmentů):

```text
{"customers":1165,"segment":"1 šampioni","customers_pct":10.2,"avg_recency_days":26,"avg_frequency":12.7,"avg_monetary":3672,"revenue_pct":31}
{"customers":2407,"segment":"2 věrní","customers_pct":21,"avg_recency_days":47,"avg_frequency":5.8,"avg_monetary":1676,"revenue_pct":29.2}
{"customers":2156,"segment":"3 noví / slibní","customers_pct":18.8,"avg_recency_days":40,"avg_frequency":1.5,"avg_monetary":427,"revenue_pct":6.7}
{"customers":713,"segment":"4 ohrožení","customers_pct":6.2,"avg_recency_days":280,"avg_frequency":5.4,"avg_monetary":1535,"revenue_pct":7.9}
{"customers":1098,"segment":"5 spící","customers_pct":9.6,"avg_recency_days":488,"avg_frequency":1.6,"avg_monetary":459,"revenue_pct":3.7}
{"customers":3916,"segment":"6 ostatní","customers_pct":34.2,"avg_recency_days":158,"avg_frequency":2.6,"avg_monetary":757,"revenue_pct":21.5}
```

**Vysvětlení**:

- Dvě úrovně agregace: první `$group` (objednávky → zákazník) spočítá F a M a datum
  posledního nákupu, `$dateDiff` z něj vypočte R. `$switch` vyhodnocuje větve v pořadí,
  první splněná vyhraje – proto jsou „ohrožení“ (vysoká F, dávno) testováni dřív
  než obecné pravidlo pro „spící“.
- Druhý `$group` (zákazník → segment) spočítá souhrny segmentu; `$setWindowFields` přes
  všechny segmenty dodá celkové součty pro podíly.
- Navazuje na Q4 (útrata na zákazníka), ale místo top 10 klasifikuje všechny.

**Interpretace**:

- Pareto: „šampioni“ jsou 10 % zákazníků a přinášejí 31 % tržeb; spolu s „věrnými“
  je to 31 % zákazníků a 60 % tržeb.
- „Ohrožení“ (713 zákazníků, průměrně 5,4 objednávky, ale 280 dní bez nákupu) mají
  nejvyšší hodnotu pro reaktivační kampaň – dříve nakupovali jako věrní.
- „Spící“ (rok a víc bez nákupu, 1–2 objednávky) tvoří 9,6 % zákazníků, ale jen
  3,7 % tržeb; reaktivace se u nich vyplatí méně.

### Dotaz 8 – Kohortní analýza podle roku registrace

**Zadání**:

Pro každou kohortu zákazníků podle roku registrace spočítej velikost kohorty, počet
a podíl aktivních (alespoň 1 platná objednávka), průměrnou dobu od registrace do
prvního nákupu a průměrný počet objednávek a útratu na aktivního zákazníka.

**Příkaz** (scripts/queries/q08.js; docker compose exec mongos1 bash /scripts/query.sh 8):

```js
// Q8 – Kohorty podle roku registrace: velikost kohorty, aktivní zákazníci, doba od
//      registrace do 1. nákupu, objednávky a útrata na aktivního zákazníka.
//      Startuje z customers a připojuje objednávky přes index {customer_id, order_purchase_timestamp}.
db.customers.aggregate([
  { $lookup: {
      from: "orders", localField: "customer_id", foreignField: "customer_id", as: "o",
      pipeline: [ { $match: { order_status: { $nin: ["canceled", "unavailable"] } } },
                  { $group: { _id: null, n: { $sum: 1 }, spent: { $sum: "$payment_value" },
                              first: { $min: "$order_purchase_timestamp" } } } ] } },
  { $unwind: { path: "$o", preserveNullAndEmptyArrays: true } },
  { $group: {
      _id: { $year: "$registration_date" },
      cohort_size:     { $sum: 1 },
      active:          { $sum: { $cond: [ { $gt: ["$o.n", 0] }, 1, 0 ] } },
      orders:          { $sum: { $ifNull: ["$o.n", 0] } },
      revenue:         { $sum: { $ifNull: ["$o.spent", 0] } },
      days_to_first:   { $avg: { $dateDiff: { startDate: "$registration_date", endDate: "$o.first", unit: "day" } } } } },
  { $project: {
      _id: 0, reg_year: "$_id", cohort_size: 1, active: 1,
      active_pct:            { $round: [ { $multiply: [100, { $divide: ["$active", "$cohort_size"] }] }, 1] },
      avg_days_to_first:     { $round: ["$days_to_first", 0] },
      orders_per_active:     { $round: [ { $divide: ["$orders", { $max: ["$active", 1] }] }, 2] },
      revenue_per_active:    { $round: [ { $divide: ["$revenue", { $max: ["$active", 1] }] }, 0] } } },
  { $sort: { reg_year: 1 } }
]).forEach(row);
```

**Výstup** (4 kohorty):

```text
{"cohort_size":1633,"active":1530,"reg_year":2021,"active_pct":93.7,"avg_days_to_first":664,"orders_per_active":5.5,"revenue_per_active":1615}
{"cohort_size":3398,"active":3147,"reg_year":2022,"active_pct":92.6,"avg_days_to_first":332,"orders_per_active":5.33,"revenue_per_active":1526}
{"cohort_size":4393,"active":3800,"reg_year":2023,"active_pct":86.5,"avg_days_to_first":135,"orders_per_active":4.21,"revenue_per_active":1226}
{"cohort_size":5576,"active":2978,"reg_year":2024,"active_pct":53.4,"avg_days_to_first":84,"orders_per_active":2.15,"revenue_per_active":625}
```

**Vysvětlení**:

- Na rozdíl od Q4 a Q7 startuje z customers, aby započítal i zákazníky bez
  objednávky. `$lookup` s pipeline provede pro každého zákazníka agregaci jeho
  objednávek (`$match` + `$group` uvnitř `$lookup`). Vyhledání podle customer_id používá
  sekundární index {customer_id: 1, order_purchase_timestamp: 1} na orders; protože
  customer_id není shard key orders, jde každé vyhledání na všechny 3 shardy –
  proto je to nejpomalejší dotaz řady (~5 s).
- `$unwind` s preserveNullAndEmptyArrays ponechá zákazníky bez objednávek (o chybí);
  `$ifNull` je pak započítá nulou. `$max`: [`$active`, 1] chrání před dělením nulou.

**Interpretace**:

- Objednávky v datech začínají až 1. 1. 2023, proto mají starší kohorty uměle
  dlouhou dobu do prvního nákupu (2021: 664 dní) – jde o efekt okna dat
  (censoring), ne o chování zákazníků.
- Kohorta 2024 má jen 53 % aktivních a 2,15 objednávky na aktivního – měla na nákupy
  nejméně času. U starších kohort je aktivita stabilní (87–94 %), útrata na
  aktivního zákazníka roste s délkou vztahu (625 → 1 615).

### Dotaz 9 – Analýza nákupního košíku: které kategorie se kupují společně

**Zadání**:

Pro každou dvojici kategorií, které se vyskytly v téže objednávce alespoň 50×,
spočítej support (podíl objednávek s oběma kategoriemi) a lift (kolikrát častěji
se kupují spolu, než by odpovídalo nezávislosti). Vypiš 12 dvojic s nejvyšším liftem.

**Příkaz** (scripts/queries/q09.js; docker compose exec mongos1 bash /scripts/query.sh 9):

```js
// Q9 – Které kategorie se kupují společně (analýza nákupního košíku):
//      pro každou dvojici kategorií v jedné objednávce support a lift
//      (lift > 1 = kupují se spolu častěji, než odpovídá náhodě)
db.order_items.aggregate([
  { $group: { _id: "$order_id", cats: { $addToSet: "$product_category" } } },
  { $facet: {
      total:  [ { $count: "n" } ],
      single: [ { $unwind: "$cats" }, { $group: { _id: "$cats", n: { $sum: 1 } } } ],
      pairs:  [
        { $match: { "cats.1": { $exists: true } } },
        { $project: { pairs: { $reduce: { input: "$cats", initialValue: [], in: {
            $concatArrays: [ "$$value", { $map: {
              input: { $filter: { input: "$cats", as: "b", cond: { $gt: ["$$b", "$$this"] } } },
              as: "b", in: ["$$this", "$$b"] } } ] } } } } },
        { $unwind: "$pairs" },
        { $group: { _id: "$pairs", n: { $sum: 1 } } },
        { $match: { n: { $gte: 50 } } } ] } },
  { $project: {
      N: { $first: "$total.n" },
      single: { $arrayToObject: { $map: { input: "$single", in: { k: "$$this._id", v: "$$this.n" } } } },
      pairs: 1 } },
  { $unwind: "$pairs" },
  { $project: {
      _id: 0,
      a: { $first: "$pairs._id" }, b: { $last: "$pairs._id" },
      together: "$pairs.n",
      support_pct: { $round: [ { $multiply: [100, { $divide: ["$pairs.n", "$N"] }] }, 2] },
      lift: { $round: [ { $divide: [ { $multiply: ["$pairs.n", "$N"] },
              { $multiply: [
                { $getField: { field: { $first: "$pairs._id" }, input: "$single" } },
                { $getField: { field: { $last:  "$pairs._id" }, input: "$single" } } ] } ] }, 2] } } },
  { $sort: { lift: -1 } },
  { $limit: 12 }
]).forEach(row);
```

**Výstup** (12 dvojic):

```text
{"a":"baby","b":"toys","together":695,"support_pct":1.39,"lift":7.55}
{"a":"construction_tools","b":"garden_tools","together":992,"support_pct":1.98,"lift":5.45}
{"a":"health_beauty","b":"perfumery","together":2420,"support_pct":4.84,"lift":2.59}
{"a":"bed_bath_table","b":"furniture_decor","together":926,"support_pct":1.85,"lift":2.53}
{"a":"electronics","b":"telephony","together":1340,"support_pct":2.68,"lift":2.5}
{"a":"computers_accessories","b":"electronics","together":2153,"support_pct":4.31,"lift":2.31}
{"a":"housewares","b":"pet_shop","together":620,"support_pct":1.24,"lift":1.95}
{"a":"furniture_decor","b":"housewares","together":663,"support_pct":1.33,"lift":1.54}
{"a":"bed_bath_table","b":"housewares","together":1009,"support_pct":2.02,"lift":1.41}
{"a":"fashion_bags","b":"stationery","together":135,"support_pct":0.27,"lift":0.94}
{"a":"fashion_bags","b":"sports_leisure","together":116,"support_pct":0.23,"lift":0.92}
{"a":"office_furniture","b":"watches_gifts","together":123,"support_pct":0.25,"lift":0.88}
```

**Vysvětlení**:

- `$group` podle order_id + `$addToSet` převede položky na množinu kategorií objednávky.
- `$facet` spočítá v jednom průchodu tři věci: celkový počet objednávek N, četnost
  každé kategorie (single) a četnost dvojic (pairs). Dvojice generuje `$reduce` +
  `$map` + `$filter`: pro každou kategorii vezme ty, které jsou abecedně větší
  → každá neuspořádaná dvojice vznikne právě jednou.
- `$arrayToObject` udělá ze single slovník kategorie → četnost; `$getField` z něj
  vybere četnosti obou kategorií pro výpočet liftu:
      lift = P(A∩B) / (P(A)·P(B)) = n_AB · N / (n_A · n_B).

**Interpretace**:

- Nejsilnější vazby jsou logické: baby + toys (lift 7,55), construction_tools +
  garden_tools (5,45), health_beauty + perfumery, electronics + telephony a
  computers_accessories + electronics. Vhodné pro doporučování („kdo koupil…“) a
  společné akce.
- Lift kolem 1 nebo menší (fashion_bags + stationery 0,94, office_furniture +
  watches_gifts 0,88) znamená, že se kategorie spolu kupují jen náhodně.
- Vysoký support (health_beauty + perfumery 4,8 % objednávek) je obchodně
  zajímavější než vysoký lift u malých kategorií.

### Dotaz 10 – Validace schématu: nastavení, kontrola uložených dat a odmítnutí dokumentu

**Zadání**:

Vypiš nastavení validátoru kolekce orders, ověř, že žádný uložený dokument
validátor neporušuje, a pokus se vložit objednávku s neplatnými hodnotami; ukaž,
která pravidla porušuje, a ověř, že se neuložila.

**Příkaz** (scripts/queries/q10.js; docker compose exec mongos1 bash /scripts/query.sh 10):

```js
// Q10 – Validace schématu: nastavení validátoru kolekce orders, kontrola, že žádný
//       uložený dokument schéma neporušuje, a pokus o vložení neplatné objednávky
const info = db.getCollectionInfos({ name: "orders" })[0].options;
row({ collection: "orders", validationLevel: info.validationLevel,
      validationAction: info.validationAction,
      required: info.validator.$jsonSchema.required });

// existující dokumenty, které NEsplňují validátor ($nor = negace celého $jsonSchema)
row({ violating_docs: db.orders.countDocuments({ $nor: [ info.validator ] }) });

try {
  db.orders.insertOne({
    order_id: "O99999999", customer_id: "C00000001", customer_state: "XX",
    order_status: "lost", order_purchase_timestamp: "2024-12-24",
    payment_type: "bitcoin", payment_installments: 36, payment_value: -10.0 });
  print("NEOČEKÁVANĚ vloženo");
} catch (e) {
  row({ code: e.code, error: e.errmsg || e.message });
  e.errInfo.details.schemaRulesNotSatisfied.forEach(r =>
    (r.propertiesNotSatisfied || []).forEach(p => row({
      field: p.propertyName,
      rule: p.details.map(d => d.operatorName + ": " + (d.reason || "")).join("; "),
      value: (p.details[0].consideredValue !== undefined) ? p.details[0].consideredValue
             : p.details[0].consideredType })));
}
row({ O99999999_exists: db.orders.countDocuments({ order_id: "O99999999" }) });
```

**Výstup**:

```text
{"collection":"orders","validationLevel":"strict","validationAction":"error","required":["order_id","customer_id","order_status","order_purchase_timestamp","payment_type","payment_installments","payment_value"]}
{"violating_docs":0}
{"code":121,"error":"Document failed validation"}
{"field":"customer_state","rule":"enum: value was not found in enum","value":"XX"}
{"field":"order_status","rule":"enum: value was not found in enum","value":"lost"}
{"field":"order_purchase_timestamp","rule":"bsonType: type did not match","value":"2024-12-24"}
{"field":"payment_type","rule":"enum: value was not found in enum","value":"bitcoin"}
{"field":"payment_installments","rule":"maximum: comparison failed","value":36}
{"field":"payment_value","rule":"minimum: comparison failed; bsonType: type did not match","value":-10}
{"O99999999_exists":0}
```

**Vysvětlení**:

- Validátor `$jsonSchema` je definován v scripts/setup-collections.js při
  createCollection (povinná pole, bsonType, minimum/maximum, enum).
  validationLevel "strict" = kontrolují se všechny vkládané i měněné dokumenty;
  validationAction "error" = neplatný zápis je odmítnut (ne jen zalogován jako u "warn").
- countDocuments({`$nor`: [validator]}) najde dokumenty, které validátor nesplňují
  (dotaz se pošle na všechny shardy, každý zkontroluje svá data).
- insertOne s 6 chybami skončí chybou 121 DocumentValidationFailure; errInfo.details
  obsahuje strukturovaný popis porušených pravidel, který skript rozbalí na řádky.
- Validaci provádí shard, na který mongos zápis směruje (podle hashe order_id);
  validátor je stejný na všech shardech.

**Interpretace**:

- Všechna importovaná data (50 000 objednávek) schéma splňují.
- Neplatná objednávka je odmítnuta jako celek: neplatný stát XX a stav lost (enum),
  datum jako řetězec místo Date (bsonType), 36 splátek > maximum a záporná platba
  (-10.0 mongosh uloží jako int, takže selže i bsonType double). Dokument O99999999 v kolekci není (0).
- Validace chrání dotazy Q1–Q9: např. `$dateDiff` a `$dateTrunc` by s datem uloženým jako
  řetězec selhaly.

### Dotaz 11 – Volba shard key podle analyzeShardKey (cluster)

**Zadání**:

Porovnej 4 kandidáty na shard key kolekce orders podle charakteristik z
analyzeShardKey: počet různých hodnot (kardinalita), četnost nejčastější hodnoty a
monotónnost.

**Příkaz** (scripts/queries/q11.js; docker compose exec mongos1 bash /scripts/query.sh 11):

```js
// Q11 – Volba shard key podle analyzeShardKey: kardinalita, frekvence nejčastější
//       hodnoty a monotónnost pro 4 kandidáty na kolekci orders
const N = db.orders.estimatedDocumentCount();
[ { order_id: "hashed" }, { customer_id: 1 }, { customer_state: 1 }, { order_purchase_timestamp: 1 } ]
.forEach(key => {
  const kc = db.adminCommand({ analyzeShardKey: "eshop.orders", key: key,
                               keyCharacteristics: true, readWriteDistribution: false }).keyCharacteristics;
  const top = kc.mostCommonValues[0];
  row({
    key: key,
    distinct_values: Number(kc.numDistinctValues),
    top_value: Object.values(top.value)[0],
    top_freq_pct: Math.round(10000 * Number(top.frequency) / N) / 100,
    max_docs_per_value: Number(top.frequency),
    monotonicity: kc.monotonicity.type,
    corr: kc.monotonicity.recordIdCorrelationCoefficient
  });
});
```

**Výstup**:

```text
{"key":{"order_id":"hashed"},"distinct_values":50000,"top_value":"O00015039","top_freq_pct":0,"max_docs_per_value":1,"monotonicity":"not monotonic","corr":0}
{"key":{"customer_id":1},"distinct_values":11602,"top_value":"C00008706","top_freq_pct":0.17,"max_docs_per_value":85,"monotonicity":"not monotonic","corr":0.0155573167}
{"key":{"customer_state":1},"distinct_values":12,"top_value":"SP","top_freq_pct":43.05,"max_docs_per_value":21524,"monotonicity":"not monotonic","corr":0.1857644086}
{"key":{"order_purchase_timestamp":1},"distinct_values":49975,"top_value":"2024-11-23T18:11:05","top_freq_pct":0,"max_docs_per_value":2,"monotonicity":"monotonic","corr":0.9980976233}
```

**Vysvětlení**:

- analyzeShardKey (od 7.0) s keyCharacteristics: true spočítá nad existujícím
  indexem s klíčem jako prefixem: numDistinctValues, mostCommonValues (nejčastější
  hodnoty a jejich četnost) a monotonicity (korelace mezi hodnotou klíče a pořadím
  záznamů na disku; > 0,7 = monotónní). Kandidáty lze testovat bez reshardingu,
  proto jsou pro ně v setup-collections.js vytvořené sekundární indexy.
- readWriteDistribution: false – nesbírá vzorky dotazů (configureQueryAnalyzer),
  vyhodnocuje jen data.

**Interpretace** (proč je zvolen { order_id: "hashed" }):

- order_id hashed: 50 000 různých hodnot, každá jen jednou, nemonotónní →
  rovnoměrné rozložení dat i nových zápisů na 3 shardy (viz Q13), žádný hot shard.
  Stejný klíč u order_items umisťuje položky na stejný shard jako objednávku (Q5).
- customer_id: dobrá kardinalita (11 602), nejčastější hodnota jen 0,17 % → také
  použitelný; zacílil by dotazy na zákazníka (Q8, Q12 b), ale objednávky by nebyly
  na stejném shardu jako položky a zápisy by se řídily aktivitou zákazníků.
- customer_state: jen 12 hodnot a SP má 43 % dokumentů → nejvýš 12 chunků, jeden
  shard by nesl skoro polovinu dat a nešlo by to dál dělit. Nevhodné.
- order_purchase_timestamp: monotónní (korelace 0,998) → všechny nové objednávky
  by šly do posledního chunku na jediný shard (hot spot). Nevhodné jako
  rozsahový klíč; řešením by byl hashed index – to je pak ekvivalent zvoleného
  přístupu.

### Dotaz 12 – Směrování dotazů mongosem: cílený dotaz vs. scatter-gather (cluster)

**Zadání**:

Pomocí explain("executionStats") porovnej, kolik shardů mongos osloví a jaký plán
shardy použijí pro tři dotazy: (a) rovnost na shard key, (b) rovnost na indexovaném
poli mimo shard key, (c) rozsah na shard key.

**Příkaz** (scripts/queries/q12.js; docker compose exec mongos1 bash /scripts/query.sh 12):

```js
// Q12 – Směrování dotazů mongosem (explain "executionStats"):
//   a) rovnost na shard key            -> cílený dotaz na 1 shard
//   b) rovnost na jiném poli (index)   -> scatter-gather na všechny shardy, ale IXSCAN
//   c) rozsah na hashed shard key      -> scatter-gather + COLLSCAN (hash neumí rozsah)
function stages(p) {               // řetězec stage od kořene k listu, např. FETCH>IXSCAN
  const out = [];
  for (let s = p.queryPlan || p; s; s = s.inputStage || (s.inputStages || [])[0]) out.push(s.stage);
  return out.join(">");
}
function summary(label, explain) {
  const qp = explain.queryPlanner.winningPlan, ex = explain.executionStats;
  row({ query: label, mongos_stage: qp.stage, shards_contacted: ex.executionStages.shards.length,
        nReturned: ex.nReturned, keysExamined: ex.totalKeysExamined, docsExamined: ex.totalDocsExamined,
        ms: ex.executionTimeMillis });
  ex.executionStages.shards.forEach((s, i) => row({ "  shard": s.shardName,
        plan: stages(qp.shards[i].winningPlan), keys: s.totalKeysExamined,
        docs: s.totalDocsExamined, returned: s.nReturned }));
}
summary("a) orders {order_id}",
  db.orders.find({ order_id: "O00032519" }).explain("executionStats"));
summary("b) orders {customer_id}",
  db.orders.find({ customer_id: "C00008706" }).explain("executionStats"));
summary("c) order_items order_id rozsah",
  db.order_items.find({ order_id: { $gte: "O00032500", $lt: "O00032600" } }).explain("executionStats"));
```

**Výstup**:

```text
{"query":"a) orders {order_id}","mongos_stage":"SINGLE_SHARD","shards_contacted":1,"nReturned":1,"keysExamined":1,"docsExamined":1,"ms":0}
{"  shard":"shard1rs","plan":"FETCH>IXSCAN","keys":1,"docs":1,"returned":1}
{"query":"b) orders {customer_id}","mongos_stage":"SHARD_MERGE","shards_contacted":3,"nReturned":85,"keysExamined":85,"docsExamined":85,"ms":1}
{"  shard":"shard2rs","plan":"SHARDING_FILTER>FETCH>IXSCAN","keys":22,"docs":22,"returned":22}
{"  shard":"shard1rs","plan":"SHARDING_FILTER>FETCH>IXSCAN","keys":28,"docs":28,"returned":28}
{"  shard":"shard3rs","plan":"SHARDING_FILTER>FETCH>IXSCAN","keys":35,"docs":35,"returned":35}
{"query":"c) order_items order_id rozsah","mongos_stage":"SHARD_MERGE","shards_contacted":3,"nReturned":173,"keysExamined":0,"docsExamined":87489,"ms":11}
{"  shard":"shard2rs","plan":"SHARDING_FILTER>COLLSCAN","keys":0,"docs":28777,"returned":61}
{"  shard":"shard1rs","plan":"SHARDING_FILTER>COLLSCAN","keys":0,"docs":29512,"returned":55}
{"  shard":"shard3rs","plan":"SHARDING_FILTER>COLLSCAN","keys":0,"docs":29200,"returned":57}
```

**Vysvětlení**:

- Funkce stages() projde strom plánu od kořene k listu a vypíše názvy stage;
  summary() vypíše souhrn z pohledu mongos a pak řádek za každý oslovený shard.
- (a) mongos spočítá hash order_id, najde chunk v tabulce směrování (z config
  serverů) a pošle dotaz jen na shard1rs: SINGLE_SHARD, IXSCAN na hashed indexu.
- (b) customer_id není součást shard key → mongos neví, kde data jsou, a pošle
  dotaz na všechny shardy (SHARD_MERGE). Každý shard použije sekundární index
  {customer_id, order_purchase_timestamp}; SHARDING_FILTER odfiltruje případné
  osiřelé dokumenty (orphans).
- (c) hashed klíč neumí rozsahové dotazy: sousední order_id mají hashe rozházené
  po všech chuncích → dotaz jde na všechny shardy a order_items nemá vzestupný
  index na order_id → COLLSCAN všech 87 489 položek.

**Interpretace**:

- (a) přečte 1 klíč a 1 dokument na 1 shardu; (b) 85 objednávek zákaznice z Q4 je rozložených
  na 3 shardy (shard1rs 28, shard2rs 22, shard3rs 35), ale díky indexu se čte jen 85 dokumentů;
  (c) vrací 173 položek, ale čte celou kolekci.
- Volba hashed klíče je tedy výhodná pro zápisy a dotazy podle order_id, za cenu
  scatter-gather u ostatních dotazů. Pokud by byly časté rozsahy na order_id, šlo by
  přidat index {order_id: 1} na order_items (IXSCAN místo COLLSCAN, ale stále všechny
  shardy).

### Dotaz 13 – Distribuce dat: `$shardedDataDistribution` a chunky (cluster, povinný dotaz)

**Zadání**:

Pro každou kolekci databáze eshop a každý shard vypiš počet vlastněných dokumentů,
počet osiřelých dokumentů, velikost dat, podíl na kolekci, odchylku od ideální
třetiny a počet chunků. Interpretuj rozložení vzhledem ke shard key.

**Příkaz** (scripts/queries/q13.js; docker compose exec mongos1 bash /scripts/query.sh 13):

```js
// Q13 – Distribuce dat podle $shardedDataDistribution (povinný dotaz) doplněná
//       o počet chunků na shardu z config.chunks a odchylku od ideální 1/3
const dist = db.getSiblingDB("admin").aggregate([
  { $shardedDataDistribution: {} },
  { $match: { ns: /^eshop\./ } },
  { $unwind: "$shards" },
  { $setWindowFields: { partitionBy: "$ns", output: {
      ns_docs:  { $sum: "$shards.numOwnedDocuments", window: { documents: ["unbounded", "unbounded"] } },
      ns_bytes: { $sum: "$shards.ownedSizeBytes",    window: { documents: ["unbounded", "unbounded"] } } } } },
  { $project: { _id: 0, ns: 1, shard: "$shards.shardName",
      docs: "$shards.numOwnedDocuments", orphans: "$shards.numOrphanedDocs",
      size_kb: { $round: [ { $divide: ["$shards.ownedSizeBytes", 1024] }, 0] },
      docs_pct: { $round: [ { $multiply: [100, { $divide: ["$shards.numOwnedDocuments", "$ns_docs"] }] }, 2] },
      dev_from_ideal_pct: { $round: [ { $subtract: [
          { $multiply: [100, { $divide: ["$shards.numOwnedDocuments", "$ns_docs"] }] }, 100 / 3 ] }, 2] } } },
  { $sort: { ns: 1, shard: 1 } }
]).toArray();

// chunky na shard: config.chunks odkazuje na kolekci přes uuid (ne přes jméno)
const cfg = db.getSiblingDB("config");
const chunks = {};
cfg.collections.find({ _id: /^eshop\./ }).forEach(c =>
  cfg.chunks.aggregate([ { $match: { uuid: c.uuid } },
                         { $group: { _id: "$shard", n: { $sum: 1 } } } ])
    .forEach(g => chunks[c._id + "|" + g._id] = g.n));
dist.forEach(d => { d.chunks = chunks[d.ns + "|" + d.shard] || 0; row(d); });
```

**Výstup** (3 kolekce × 3 shardy):

```text
{"ns":"eshop.customers","shard":"shard1rs","docs":5043,"orphans":0,"size_kb":1340,"docs_pct":33.62,"dev_from_ideal_pct":0.29,"chunks":1}
{"ns":"eshop.customers","shard":"shard2rs","docs":5088,"orphans":0,"size_kb":1352,"docs_pct":33.92,"dev_from_ideal_pct":0.59,"chunks":1}
{"ns":"eshop.customers","shard":"shard3rs","docs":4869,"orphans":0,"size_kb":1293,"docs_pct":32.46,"dev_from_ideal_pct":-0.87,"chunks":1}
{"ns":"eshop.order_items","shard":"shard1rs","docs":29512,"orphans":0,"size_kb":5908,"docs_pct":33.73,"dev_from_ideal_pct":0.4,"chunks":1}
{"ns":"eshop.order_items","shard":"shard2rs","docs":28777,"orphans":0,"size_kb":5761,"docs_pct":32.89,"dev_from_ideal_pct":-0.44,"chunks":1}
{"ns":"eshop.order_items","shard":"shard3rs","docs":29200,"orphans":0,"size_kb":5846,"docs_pct":33.38,"dev_from_ideal_pct":0.04,"chunks":1}
{"ns":"eshop.orders","shard":"shard1rs","docs":16797,"orphans":0,"size_kb":5479,"docs_pct":33.59,"dev_from_ideal_pct":0.26,"chunks":1}
{"ns":"eshop.orders","shard":"shard2rs","docs":16506,"orphans":0,"size_kb":5384,"docs_pct":33.01,"dev_from_ideal_pct":-0.32,"chunks":1}
{"ns":"eshop.orders","shard":"shard3rs","docs":16697,"orphans":0,"size_kb":5446,"docs_pct":33.39,"dev_from_ideal_pct":0.06,"chunks":1}
```

**Vysvětlení**:

- `$shardedDataDistribution` (od 6.3, spouští se v databázi admin přes mongos) vrátí
  pro každou shardovanou kolekci pole shards s numOwnedDocuments,
  numOrphanedDocs a ownedSizeBytes. `$unwind` z něj udělá řádek na shard.
- `$setWindowFields` s partitionBy: `$ns` spočítá součty za kolekci, ze kterých se
  počítá podíl a odchylka od 33,33 %.
- Počet chunků není v `$shardedDataDistribution`; skript ho dopočítá z config.chunks
  (od 5.0 jsou chunky navázané na kolekci přes uuid, proto nejdřív config.collections).

**Interpretace** (vzhledem ke shard key):

- Odchylka od ideální třetiny je u všech kolekcí pod 1 %: hashed shard key rozprostře
  i sekvenční identifikátory (O00000001…, C00000001…) rovnoměrně.
- Každá kolekce má 1 chunk na shardu: shardCollection s hashed klíčem na prázdné
  kolekci vytvoří 1 chunk na shard předem, takže se data během importu rozdělila
  bez migrací. Shodné hranice chunků u orders a order_items (viz check.sh) znamenají
  stejné umístění objednávky a jejích položek.
- Balancer nic nepřesouvá: od 7.0 vyvažuje podle objemu dat a migruje, až když se
  data mezi shardy liší o víc než 3× chunkSize. chunkSize je nastaven na 1 MB, aby
  vyvažování fungovalo i při malém objemu; největší rozdíl (orders: 5 479 − 5 384 KB
  = 95 KB) je hluboko pod prahem 3 MB.
- Orphans = 0: žádná migrace neproběhla, žádná nezůstala nedokončená.

### Dotaz 14 – Simulace výpadku uzlů shardu: volba primáru, ztráta většiny, obnovení (cluster)

**Zadání**:

Na replica setu shard2rs simuluj nejprve výpadek PRIMARY a pak i druhého uzlu.
Před výpadkem, během něj a po obnovení vypiš stav členů a ověř, zda funguje zápis
(writeConcern majority) a čtení s různým readPreference/readConcern na dokument,
který leží právě na shard2rs. Ověř, že se zápis z doby výpadku zreplikoval.

**Příkaz** (spouští se na hostiteli, protože zastavuje kontejnery; z adresáře "1 - NoSQL technologie"):

```text
  bash scripts/failover-demo.sh          # výchozí shard2rs; "bash scripts/failover-demo.sh 3" = shard3rs

Skript orchestruje docker compose kill/start a jednotlivé kroky spouští jako
mongosh uvnitř mongos1 (scripts/queries/q14/*.js). Klíčové kroky:

-- rs-status.js (stav členů z pohledu daného uzlu, lag = rozdíl optime proti PRIMARY)
  // Stav členů replica setu z pohledu uzlu, ke kterému jsme připojeni.
  const st = rs.status();
  const prim = st.members.find(m => m.stateStr === "PRIMARY");
  st.members.forEach(m => row({
    member: m.name, state: m.stateStr, health: m.health,
    lag_s: (prim && m.optimeDate && m.health === 1) ? (prim.optimeDate - m.optimeDate) / 1000 : null,
    info: m.lastHeartbeatMessage || m.infoMessage || "" }));

-- write.js (zápis přes mongos, w:"majority", wtimeout 15 s)
  // Zápis testovací objednávky přes mongos s writeConcern majority (wtimeout 15 s).
  const t0 = Date.now();
  let r;
  try {
    r = db.runCommand({
      insert: "orders",
      documents: [ { order_id: process.env.ORDER_ID, customer_id: "C00008706", customer_state: "SP",
                     order_status: "processing", order_purchase_timestamp: new Date(),
                     payment_type: "credit_card", payment_installments: NumberInt(1), payment_value: 99.9 } ],
      writeConcern: { w: "majority", wtimeout: 15000 }, maxTimeMS: 20000 });
  } catch (e) { r = { ok: 0, errmsg: e.message }; }
  // ok:1 u insertu znamená jen „příkaz zpracován“; chyby zápisu jsou v writeErrors /
  // writeConcernError, proto výsledek shrnuje pole success.
  const we = (r.writeErrors && r.writeErrors[0]) || r.writeConcernError;
  row({ write: process.env.ORDER_ID,
        success: (r.ok === 1 && r.n === 1 && !r.writeErrors && !r.writeConcernError) ? 1 : 0,
        ok: r.ok, n: r.n, code: (we && we.codeName) || r.codeName || null,
        error: r.errmsg || (r.writeErrors && r.writeErrors[0].errmsg) ||
               (r.writeConcernError && r.writeConcernError.errmsg) || null,
        ms: Date.now() - t0 });

-- read.js (čtení přes mongos se zadanou readPreference RP a readConcern RC)
  // Čtení testovací objednávky přes mongos se zadanou readPreference (RP) a
  // volitelně readConcern (RC, výchozí "local").
  const t0 = Date.now();
  const rc = process.env.RC || "local";
  let r;
  try {
    r = db.runCommand({ find: "orders", filter: { order_id: process.env.ORDER_ID },
                        projection: { _id: 0, order_id: 1, order_status: 1 },
                        readConcern: { level: rc },
                        $readPreference: { mode: process.env.RP }, maxTimeMS: 8000 });
  } catch (e) { r = { ok: 0, errmsg: e.message }; }
  row({ read_pref: process.env.RP, read_concern: rc, ok: r.ok,
        found: r.ok ? r.cursor.firstBatch.length : null,
        error: r.errmsg || null, ms: Date.now() - t0 });
```

**Výstup**:

```text
========== 0) PŘED výpadkem – stav shard2rs ==========
{"member":"mongo-sh2a:27017","state":"SECONDARY","health":1,"lag_s":0,"info":""}
{"member":"mongo-sh2b:27017","state":"SECONDARY","health":1,"lag_s":0,"info":""}
{"member":"mongo-sh2c:27017","state":"PRIMARY","health":1,"lag_s":0,"info":""}
PRIMARY = mongo-sh2c, testovací objednávky OFAIL0001 a OFAIL0002 se směrují na shard2rs

========== 1) VÝPADEK PRIMARY: docker compose kill mongo-sh2c ==========
 Container mongo-sh2c Killing
 Container mongo-sh2c Killed
{"new_primary":"mongo-sh2a:27017","waited_s":9.908}
{"member":"mongo-sh2a:27017","state":"PRIMARY","health":1,"lag_s":0,"info":"Could not find member to sync from"}
{"member":"mongo-sh2b:27017","state":"SECONDARY","health":1,"lag_s":14,"info":""}
{"member":"mongo-sh2c:27017","state":"(not reachable/healthy)","health":0,"lag_s":null,"info":"Couldn't get a connection within the time limit"}
--- zápis (w:majority) a čtení během výpadku 1 uzlu:
{"write":"OFAIL0001","success":1,"ok":1,"n":1,"code":null,"error":null,"ms":13}
{"read_pref":"primary","read_concern":"local","ok":1,"found":1,"error":null,"ms":3}

========== 2) VÝPADEK DRUHÉHO UZLU – zbývá 1 z 3 (bez většiny) ==========
docker compose kill mongo-sh2a
 Container mongo-sh2a Killing
 Container mongo-sh2a Killed
{"primary":"ŽÁDNÝ","waited_s":6.28}
{"member":"mongo-sh2a:27017","state":"(not reachable/healthy)","health":0,"lag_s":null,"info":"Couldn't get a connection within the time limit"}
{"member":"mongo-sh2b:27017","state":"SECONDARY","health":1,"lag_s":null,"info":"Could not find member to sync from"}
{"member":"mongo-sh2c:27017","state":"(not reachable/healthy)","health":0,"lag_s":null,"info":"Couldn't get a connection within the time limit"}
--- zápis bez většiny (očekávané selhání) a čtení:
{"write":"OFAIL0002","success":0,"ok":1,"n":0,"code":null,"error":"Write results unavailable from failing to target a host in the shard shard2rs :: caused by :: Could not find host matching read preference { mode: \"primary\" } for set shard2rs","ms":15003}
{"read_pref":"primary","read_concern":"local","ok":0,"found":null,"error":"operation exceeded time limit","ms":8015}
{"read_pref":"secondaryPreferred","read_concern":"local","ok":0,"found":null,"error":"operation exceeded time limit","ms":8012}
{"read_pref":"secondaryPreferred","read_concern":"available","ok":1,"found":1,"error":null,"ms":3}

========== 3) OBNOVENÍ: docker compose start mongo-sh2c mongo-sh2a ==========
 Container mongo-sh2c Starting
 Container mongo-sh2a Starting
 Container mongo-sh2a Started
 Container mongo-sh2c Started
{"all_healthy":true,"waited_s":9.058}
{"member":"mongo-sh2a:27017","state":"SECONDARY","health":1,"lag_s":54,"info":""}
{"member":"mongo-sh2b:27017","state":"PRIMARY","health":1,"lag_s":0,"info":""}
{"member":"mongo-sh2c:27017","state":"SECONDARY","health":1,"lag_s":54,"info":""}
--- dorovnání replikace (vrácené uzly dotahují oplog od PRIMARY):
{"max_lag_s":0,"waited_s":1.012}
--- je zápis z kroku 1 na všech uzlech (dorovnání replikace)?
{"member":"mongo-sh2a:27017","state":"SECONDARY","has_test_doc":1}
{"member":"mongo-sh2b:27017","state":"PRIMARY","has_test_doc":1}
{"member":"mongo-sh2c:27017","state":"SECONDARY","has_test_doc":1}

========== 4) ÚKLID ==========
{"deleted":1,"total_orders":50000}
```

**Vysvětlení**:

- Krok 0: pick-id.js najde testovací order_id, jejichž hash padne na shard2rs
  (ověřeno explain()), aby zápisy opravdu mířily na vypínaný shard.
- Krok 1: docker compose kill = SIGKILL, tvrdý pád bez předání role. Zbylé 2 uzly
  přestanou dostávat heartbeat (každé 2 s) a po electionTimeoutMillis (10 s) zvolí
  nový PRIMARY – volba trvala 9,9 s. 2 ze 3 je většina, takže zápis s w:majority
  projde (13 ms) a čtení z PRIMARY také.
- Krok 2: zůstane 1 uzel z 3 – bez většiny nemůže být PRIMARY, uzel zůstává SECONDARY.
    * zápis selže po ~15 s: mongos čeká, zda se v shard2rs neobjeví primár, a pak
      vrátí chybu „Could not find host matching read preference { mode: "primary" }“.
      Zápis se k žádnému uzlu nedostal, takže se neuplatní ani wtimeout (shoda
      s jeho hodnotou 15 s je náhodná) – nejde o writeConcernError, ale o chybu směrování;
    * čtení z primary vyprší (maxTimeMS 8 s);
    * secondaryPreferred + readConcern "local" také vyprší: uzel byl dříve
      restartován a nemá v cache filtering metadata (které chunky shard vlastní);
      pro jejich obnovení potřebuje primár. (Pokud uzel metadata v cache má,
      čtení projde – v jiném běhu skriptu prošlo za 4 ms.)
    * secondaryPreferred + readConcern "available" projde (3 ms): tato úroveň
      nekontroluje verzi metadat ani nefiltruje osiřelé dokumenty – vrací data
      okamžitě za cenu možné nekonzistence.
- Krok 3: docker compose start; uzly obnoví data z WiredTiger checkpointu a žurnálu,
  vrátí se jako SECONDARY se zpožděním (lag 54 s = doba výpadku) a dotáhnou chybějící
  operace z oplogu PRIMARY (dorovnáno za ~1 s). Nový PRIMARY (sh2b) zůstává – role
  se zpět nepřebírá (všichni mají stejnou prioritu).
- Krok 4: cleanup.js smaže testovací objednávku; počet objednávek je zpět 50 000.

**Interpretace**:

- Výpadek 1 ze 3 uzlů shardu je pro aplikaci transparentní až na ~10 s volby
  (driver opakuje zápis díky retryable writes).
- Bez většiny shard upřednostní konzistenci (CP podle CAP): zápisy se odmítnou,
  aby nevznikl split-brain. Dostupnost čtení si lze vynutit readPreference
  secondary + readConcern "available" za cenu možných zastaralých dat.
- Výpadek se týká jen shard2rs (~1/3 dat); dotazy na ostatní shardy fungují dál.
- Zápis z kroku 1 (w:majority) je po obnovení na všech 3 uzlech – potvrzený
  majority zápis nebyl při výpadku ztracen.

### Dotaz 15 – PACELC: latence zápisu a čtení při různé úrovni konzistence (cluster)

**Zadání**:

Změř latenci (průměr, medián, 95. percentil ze 300 operací) zápisu při různém
writeConcern a čtení při různém readConcern a readPreference v běžném provozu
(bez výpadku) a porovnej cenu silnější konzistence.

**Příkaz** (scripts/queries/q15.js; docker compose exec mongos1 bash /scripts/query.sh 15):

```js
// Q15 – PACELC měření: latence zápisu při různém writeConcern a čtení při různém
//       readConcern/readPreference. Vlastní dočasná kolekce bench_pacelc (po měření smazána);
//       neshardovaná => leží na primárním shardu databáze (replica set o 3 uzlech).
row({ default_write_concern: db.adminCommand({ getDefaultRWConcern: 1 }).defaultWriteConcern,
      bench_on_shard: db.getSiblingDB("config").databases.findOne({ _id: db.getName() }).primary });
const coll = db.getCollection("bench_pacelc");
coll.drop();
coll.insertOne({ _id: "warmup" }, { writeConcern: { w: "majority" } });
const RUNS = 300;
function stats(label, fn) {
  const t = [];
  for (let i = 0; i < RUNS; i++) { const s = performance.now(); fn(i); t.push(performance.now() - s); }
  t.sort((a, b) => a - b);
  const avg = t.reduce((a, b) => a + b, 0) / RUNS;
  const r2 = x => Math.round(x * 100) / 100;
  row({ test: label, runs: RUNS, avg_ms: r2(avg),
        p50_ms: r2(t[Math.floor(RUNS * 0.5)]), p95_ms: r2(t[Math.floor(RUNS * 0.95)]) });
}
const doc = i => ({ i: i, payload: "x".repeat(200), ts: new Date() });
let k = 0;
stats('write w:1',               () => coll.insertOne(doc(k++), { writeConcern: { w: 1 } }));
stats('write w:1, j:true',       () => coll.insertOne(doc(k++), { writeConcern: { w: 1, j: true } }));
stats('write w:"majority"',      () => coll.insertOne(doc(k++), { writeConcern: { w: "majority" } }));
stats('write w:3 (všechny, bez j)',    () => coll.insertOne(doc(k++), { writeConcern: { w: 3 } }));
stats('write w:3, j:true',       () => coll.insertOne(doc(k++), { writeConcern: { w: 3, j: true } }));

const ids = coll.find({}, { _id: 1 }).limit(RUNS).toArray().map(d => d._id);
function read(rp, rc) {
  return i => db.getSiblingDB(db.getName()).runCommand({
    find: "bench_pacelc", filter: { _id: ids[i % ids.length] }, limit: 1,
    readConcern: { level: rc }, $readPreference: { mode: rp } });
}
stats('read primary / local',          read("primary", "local"));
stats('read primary / majority',       read("primary", "majority"));
stats('read primary / linearizable',   read("primary", "linearizable"));
stats('read secondary / local',        read("secondary", "local"));
row({ docs_written: coll.countDocuments(), dropped: coll.drop() });
```

**Výstup**:

```text
{"default_write_concern":{"w":"majority","wtimeout":0},"bench_on_shard":"shard1rs"}
{"test":"write w:1","runs":300,"avg_ms":0.91,"p50_ms":0.86,"p95_ms":1.33}
{"test":"write w:1, j:true","runs":300,"avg_ms":2.1,"p50_ms":2.02,"p95_ms":2.55}
{"test":"write w:\"majority\"","runs":300,"avg_ms":3.3,"p50_ms":3.33,"p95_ms":4.13}
{"test":"write w:3 (všechny, bez j)","runs":300,"avg_ms":1.21,"p50_ms":1.1,"p95_ms":1.97}
{"test":"write w:3, j:true","runs":300,"avg_ms":3.35,"p50_ms":3.33,"p95_ms":4.15}
{"test":"read primary / local","runs":300,"avg_ms":0.63,"p50_ms":0.56,"p95_ms":1.03}
{"test":"read primary / majority","runs":300,"avg_ms":0.6,"p50_ms":0.54,"p95_ms":0.91}
{"test":"read primary / linearizable","runs":300,"avg_ms":4.96,"p50_ms":5.03,"p95_ms":7.18}
{"test":"read secondary / local","runs":300,"avg_ms":0.6,"p50_ms":0.52,"p95_ms":0.93}
{"docs_written":1501,"dropped":true}
```

**Vysvětlení**:

- Měří se dočasná neshardovaná kolekce bench_pacelc: leží na primárním shardu
  databáze (shard1rs) a každý zápis jde na 1 replica set o 3 uzlech; po měření se smaže.
- performance.now() měří dobu round-tripu mongosh → mongos → shard; je v tom
  i režie klienta, srovnání mezi řádky je ale férové (stejná cesta).
- Zápisy:
    w:1               – potvrdí PRIMARY po zápisu do paměti;
    w:1, j:true       – PRIMARY navíc počká na zápis žurnálu na disk;
    w:"majority"      – výchozí v clusteru (getDefaultRWConcern); čeká, až zápis
                        potvrdí 2 ze 3 uzlů. Protože writeConcernMajorityJournalDefault
                        je true, znamená to i zápis žurnálu na většině;
    w:3 (bez j)       – všechny 3 uzly zápis aplikovaly (v paměti);
    w:3, j:true       – všechny 3 uzly zápis zapsaly i do žurnálu.
- Čtení: readConcern local (to, co má uzel), majority (jen data potvrzená většinou –
  čte ze snapshotu, bez čekání), linearizable (PRIMARY musí ověřit u většiny, že je
  stále primárem → síťový round-trip navíc), a readPreference secondary.

**Interpretace** (PACELC: MongoDB s tímto nastavením = PC/EC):

- Zápis w:majority (3,3 ms) je 3,6× pomalejší než w:1 (0,91 ms). Rozdíl je cena za
  to, že potvrzený zápis přežije výpadek primáru (viz Q14) – v režimu bez výpadku
  (E) volíme konzistenci (C) před latencí (L).
- Hlavní cenou je žurnál, ne počet replik: w:3 bez j (1,21 ms) je rychlejší než
  w:majority, ale w:3, j:true (3,35 ms) je stejně pomalý. Při w:3 bez j je potvrzený
  zápis jen v paměti a při současném pádu všech uzlů by se mohl ztratit; navíc w:3
  zápis zablokuje, když jeden uzel vypadne (proto majority, ne 3).
- Čtení local a majority jsou stejně rychlá (~0,6 ms) – majority čtení je v MongoDB
  téměř zdarma. linearizable je ~8× pomalejší (4,96 ms), proto ho používáme jen
  tam, kde je nutné přečíst bezpodmínečně poslední zápis.
- Čtení ze secondary je v jednom stroji stejně rychlé jako z primary; v praxi by
  se volilo kvůli rozložení zátěže nebo blízkosti datacentra, za cenu možných
  zastaralých dat (replication lag) – posun k EL.
- Měření v jednom Docker hostiteli (bez síťové latence) má rozptyl ±1 ms mezi běhy;
  pořadí úrovní je ale mezi opakovanými běhy stabilní.

## 11. Závěr

Podařilo se mi postavit cluster MongoDB se 3 shardy po 3 kopiích, který se jedním příkazem
celý nastaví sám: vytvoří klíč, spojí uzly do replica setů, založí uživatele a kolekce
a nahraje data. Spustit ho jde opakovaně a nic se nezdvojí.

Hashovaný klíč `order_id` rozdělil data téměř na třetiny a objednávky zůstaly pohromadě se svými
položkami. Měření ukázalo, že bezpečnější zápis `w: "majority"` stojí asi 2,4 ms navíc, a to
hlavně kvůli žurnálu. U objednávek mi to připadá jako rozumná cena za to, že zápis přežije
výpadek primáru. Při simulaci výpadku si shard do 10 s zvolil nový PRIMARY, bez většiny
zápisy odmítl a po návratu uzlů se kopie samy dorovnaly.

Slabinou je, že všechno běží na jednom počítači a s jediným routerem. Do skutečného provozu
by bylo potřeba rozdělit uzly na víc strojů, přidat routery, TLS, monitoring a zálohování.
Je také fér přiznat, že na takto malá data by stačil jediný replica set. Cluster tu slouží
hlavně k tomu, aby bylo vidět, jak sharding a replikace fungují. Dál by se dalo zkusit
přidat čtvrtý shard a sledovat, jak balancer data přesune.

## 12. Prohlášení o použití AI
- **Nástroj:** Claude Code (Anthropic), modely Claude Opus 5.5 (`claude-opus-5-5`)
  a Claude Opus 5.6 (`claude-opus-5-6`), CLI v terminálu, období září–prosinec 2026.
- **K čemu byl použit:**
  - návrh a psaní `docker-compose.yml`, konfiguračních souborů a init skriptů,
  - generátor dat `generate_data.py` a kostra notebooku s analýzou,
  - návrh dotazů Q1–Q15, skriptu pro simulaci výpadku a jejich vysvětlení,
  - návrh textu této dokumentace, `HOWTO.md` a schématu architektury,
- **Co bylo potřeba opravit / ověřit:**
  - MongoDB 8.3.x a 8.0.x nenastartovaly na jádře Linux 6.19+ → verze snížena na 8.2.12,
  - na datových shardech zůstávala otevřená localhost exception → doplněn shard-lokální admin,
  - součet paměťových limitů (17 GB) přesahoval požadovaných 16 GB → limity shardů sníženy na 1 GB,
  - výstup zápisu v Q14 byl zavádějící (`ok: 1` i při neúspěšném zápisu) → přidáno pole `success`,
  - neočekávaný výsledek měření v Q15 (`w: 3` rychlejší než `majority`) – vysvětlen
    implicitním čekáním na žurnál a upraven popisek,
  - kontrolní skript neukazoval počty na jednotlivých uzlech → doplněno,
- Všechny výstupy v `queries.txt` a v této dokumentaci pocházejí ze skutečného běhu
  clusteru.

## 13. Zdroje a nástroje

Abecedně:

- Abadi, D. *Consistency Tradeoffs in Modern Distributed Database System Design: CAP is Only Part of the Story.* IEEE Computer 45(2), 2012.
- Brewer, E. *CAP Twelve Years Later: How the "Rules" Have Changed.* IEEE Computer 45(2), 2012.
- Claude Code (Anthropic), modely Claude Opus 5.5 a 5.6 – viz Prohlášení o použití AI.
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
