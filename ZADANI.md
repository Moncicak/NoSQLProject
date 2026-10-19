# Semestrální projekt — zadání

> Uloženo 2026-09-26. Termín odevzdání: **03.01.2027 23:59:59**.

Práce má **dvě části**:
- **1. část (25 b)** — jedna NoSQL databáze (Redis / MongoDB / Apache Cassandra)
- **2. část (25 b)** — Elastic Stack (Elasticsearch, Logstash, Kibana)

Obě části musí být reprodukovatelné přes **Docker Compose** (`docker compose up -d`). Práce se odevzdává jako celek — nelze vypracovat jen jednu část. Zpracovává se **individuálně** (žádné sdílení řešení). Obhajoba je **písemný test** (10 otázek k vlastnímu řešení).

---

## Společné požadavky (platí pro obě části)

### Použití AI
- AI nástroje jsou povolené, ale je **povinné je transparentně přiznat**.
- V každém `README.md` sekce **Prohlášení o použití AI**: které nástroje (název + verze/model), k čemu konkrétně, a **co jste na výstupu museli opravit**.
- Pokud AI nepoužito — uvést výslovně.
- Nástroje uvést i v abecedním seznamu **Zdroje a nástroje**.
- Odpovědnost za správnost je vždy autora. Nepřiznané AI = jako nepřiznaný cizí zdroj.

### Docker Compose a reprodukovatelnost
- Spustitelné **jediným příkazem**: `docker compose up -d`.
- Před spuštěním jen: `cp .env.example .env`. `.env` se **neodevzdává** (je v `.gitignore`), `.env.example` ano (se zkušebními hodnotami). Jiná příprava není povolena.
- Po `docker compose up -d` musí být řešení **plně funkční bez manuálního zásahu** — včetně inicializace clusteru, uživatelů, importu dat, indexů (ve 2. části i zabezpečení a import dashboardu). Vše přes init kontejnery, `depends_on`, entrypointy, `*-init` služby.
- `docker-compose.yml` dle **Compose Specification** (bez zastaralého atributu `version`).
- **Povinné `healthcheck` + `depends_on: condition: service_healthy`.** Každá DB služba (a ve 2. části Elasticsearch + Kibana) má healthcheck. Init služby startují po `service_healthy`; navazující čekají přes `service_completed_successfully`.
- **Žádné pevné `sleep`.** Řešení nesmí fungovat jen „na druhý pokus" nebo „když se chvíli počká". Opakované `docker compose up -d` nad inicializovaným řešením nesmí selhat ani duplikovat data → **init skripty musí být idempotentní** (ověřit, zda akce už proběhla; `CREATE ... IF NOT EXISTS`; import jen do prázdné kolekce nebo upsert).
- Konfigurovatelné hodnoty (verze obrazů, hesla, porty, cesty) přes `.env`, ne natvrdo v compose.
- Verze obrazů **explicitně** (např. `mongo:8.3.11`). **Tag `latest` je zakázán** (i u pomocných obrazů).
- Před odevzdáním ověřit čisté spuštění: `docker compose down -v && docker compose up -d`.
- **1. část**: kontrolní skript (např. `scripts/check.sh`) vypisující stav clusteru a počty záznamů na shardech/uzlech. Musí běžet uvnitř kontejneru (nezávisle na OS), příkaz uvést v `HOWTO.md`.
- V každé části **`HOWTO.md`** s postupem nasazení: kroky od `git clone` po funkční řešení; minimální RAM a otestovaná platforma (musí jet na 16 GB RAM / x86_64; ARM64 vítán, nepovinný); orientační čas startu (první vs. opakované spuštění); kontrolní seznam „jak poznám, že běží správně" (konkrétní příkazy + očekávaný výstup).
- **Popis `docker-compose.yml`** v README každé části musí obsahovat: služby (obraz + verze + účel), porty (co je zveřejněno na host / co jen interně), volumes (pojmenované + bind mounts, co přežije restart), proměnné prostředí (význam + vazba na `.env`, bez hodnot hesel), sítě (jak se služby adresují), závislosti a pořadí startu (`depends_on` + healthchecky s parametry), inicializační skripty (co dělají, pořadí, idempotence), omezení prostředků (paměť + heap u JVM).
- U služeb s JVM (Cassandra, Elasticsearch, Logstash) **explicitně nastavit velikost haldy**.

### Datové soubory v repozitáři
- Data jsou součástí repozitáře (složka `data`), aby bylo řešení reprodukovatelné i offline.
- Jeden soubor **max 100 MB** (limit GitHubu). Větší → rozdělit / komprimovat / nechat stáhnout či vygenerovat init službou (pevná URL konkrétní verze + kontrolní součet; při generování **pevný seed**).

### Pravidlo pro volbu verzí (min. přípustné k 1. 10. 2026)
| Technologie | Aktuální | Nejstarší přípustná |
|---|---|---|
| Redis | 8.10 | 8.4 |
| MongoDB | 8.3 | 8.0 |
| Apache Cassandra | 5.0 | 5.0 |
| Elasticsearch / Logstash / Kibana | 9.5 | 9.2 |

Použít aktuální minor nebo nejvýše 3 předchozí minor v rámci aktuální major. Verze explicitně, `latest` zakázán.

---

## 1. část (25 bodů) — NoSQL databáze

Vybrat **jednu**: Redis / MongoDB / Apache Cassandra.

### Popis řešení databáze
- **Úvod**: téma práce; co se čtenář dozví (oblasti, technologie, datové sady); co **není** součástí, ale mohlo by být (víc DC, TLS, monitoring) a proč ne.
- Uvést **verzi** DB (dodržet pravidlo verzí).
- Uvést **zvolené obrazy z Docker Hub** a zdůvodnit. Preferovat oficiální (`redis`, `mongo`, `cassandra`).
  - Redis: nutný funkční **Redis Insight** (`redis/redisinsight`). Od Redis 8 jsou moduly (JSON, Query Engine, time series, prob. struktury) součástí oficiálního obrazu `redis`; `redis/redis-stack-server` **nepoužívat**.
  - MongoDB: vhodný web Compass — komunitní `haohanyang/compass-web`.
  - **Bitnami nepoužívat** (od 28. 8. 2025 v `bitnamilegacy`).
  - Vlastní Dockerfile není chyba.
- **Stručné seznámení s řešením** — jak konkrétně nasazeno/nastaveno:
  - **a) architektura**: schéma jako obrázek (např. draw.io); jak vypadá a proč; čím se liší od doporučeného a proč.
  - **b) specifika konfigurace**:
    - cluster (min. 1) — kolik a proč
    - uzly (min. 3) — minimální topologie:
      - **Redis Cluster**: 3 primární (16 384 slotů) + 2 repliky ke každému = **9 uzlů**.
      - **MongoDB**: 3 shardy × replica set po 3 = 9 uzlů + config server RS po 3 + ≥1 `mongos`.
      - **Cassandra**: 3 uzly v 1 DC, keyspace `replication_factor: 3`; 3 shardy/partitions splněny rozložením token rangů (vnodes) na 3 uzly.
      - Nastavit **omezení paměti** služeb.
    - sharding/partitioning (min. 3) — kolik a proč; indexy (i sekundární) a proč dostačující (objem, typ dotazů, zátěž)
    - replikace (min. 3 kopie, RF=3; u Mongo/Redis primár + 2 repliky v každém shardu)
    - perzistence dat (min. na 3 shardech) — jak DB řeší perzistenci; práce s primární/sekundární pamětí; jak načítá/ukládá data
    - distribuce dat — shrnutí: rozdělení pomocí shardů, replikace, zápis/čtení; skript pro auto-rozdělení, počty záznamů na uzlech (count)
    - zabezpečení — min. autentizace + autorizace; u Mongo **keyfile generovaný při spuštění** (ne fixní v repu); přihl. údaje **jen z `.env`**, ne v compose/skriptech
  - **c) případ užití** — pro jaký účel DB zvolena a proč; proč ne jiná NoSQL DB.
  - **d) výhody a nevýhody** řešení a proč.
  - **e) garance (CAP + PACELC)**:
    - jaké garance dle CAP splňuje a proč dostačují
    - doložit nastavením: Mongo `writeConcern`/`readConcern`/`readPreference`; Cassandra consistency level R/W; Redis async replikace + failover (přepnutí repliky na primár). Ukázat změnu chování při výpadku uzlu.
    - **PACELC**: kategorie (PA/EL, PC/EC…) a proč; jak nastavení (`writeConcern: majority` vs `w:1`, `readPreference: secondary`, ONE vs QUORUM, Redis `WAIT`) posouvá latenci vs. konzistenci; **alespoň 1 měření/pozorování** (srovnání doby odezvy při různé konzistenci).
  - **f) další specifika** — čím se liší od doporučeného; pokud nic, uvést to výslovně (nedoplňovat obecným textem). Vše automatizované přes compose; podrobný popis compose; init služba s `depends_on`.
    - **Redis**: skripty na serveru přednostně jako **Redis Functions** (`FUNCTION LOAD`, `FCALL`), init je nahraje na všechny primary. Víceklíčové operace → hash tagy `{…}` (stejný slot). Perzistenci (RDB/AOF) v config souboru.
    - **MongoDB**: shard key zdůvodnit metrikami z `analyzeShardKey` (kardinalita, frekvence, monotónnost). Distribuci doložit `sh.status()`, `getShardDistribution()`, `$shardedDataDistribution`. **Validace schématu povinná** (`$jsonSchema` při `createCollection` — povinná pole, typy, rozsahy, enumy; uvést `validationLevel`/`validationAction` a ukázat odmítnutí neplatného dokumentu). Pozor na velikost chunku (default 128 MB) → zmenšit (`configureCollectionBalancing` `chunkSize`, nebo `config.settings`) nebo pre-split (`sh.splitAt()`); v init skriptu + zdůvodnit.
    - **Cassandra**: `user_defined_functions_enabled` (příp. `materialized_views_enabled`) v `cassandra.yaml` připojeném v compose (ne ruční úprava); zdůvodnit bezpečnostní dopad. Sekundární indexy → **SAI** (Storage-Attached Indexes).

### Dotazy
- **Data**: libovolné 3 datové soubory (nebo vygenerovat vlastní). Alespoň 1 soubor **≥ 5 000 záznamů** (aby se projevila distribuce).
  - popsat distribuci shardů/slotů/partitions/tokenů + počet chunků; velikosti chunků/partitions; replication lag / consistency level; počet záznamů a velikost na uzlu; typy a formát dat; proč ne jiné struktury; kolik dat; zdroj/generování.
  - **Analýza dat v Pythonu** (Jupyter, Pandas/NumPy/Matplotlib/Seaborn) ke každému souboru: počet záznamů a sloupců + typy; chybějící hodnoty; základní statistiky číselných + četnosti kategoriálních; ≥1 graf; ověření propojitelnosti souborů. Notebook ve `data/` (např. `data/analyza_dat.ipynb` s výstupy); v README shrnout + odkázat. Knihovny + verze v `data/requirements.txt`. Notebook není nutné pouštět v Compose.
- **15 netriviálních navazujících dotazů** + řešení + podrobné vysvětlení.
  - Netriviální = kombinuje operace, pracuje s vazbami/agregací/strukturou/indexy/clusterem/distribucí a má interpretační hodnotu. NE prosté CRUD, `find`, `GET`, jednoduchý `$match`, `COUNT`, ani variace téhož dotazu.
    - Mongo: `aggregate` s více stupni (`$unwind`+`$group`+`$sort`, `$lookup`+`$match`+`$project`, …).
    - Redis: server-side skripty (Lua `EVAL` nebo Redis Functions `FCALL`); `FT.SEARCH`/`FT.AGGREGATE` (LOAD/APPLY/GROUPBY/REDUCE/SORTBY), práce nad JSON+HASH+Query Engine.
    - Cassandra: UDF/UDA; vědomá práce s partition/clustering key, tokeny, consistency, MV, SAI; srovnání modelů tabulek.
  - **Navazující** = logická řada nad případem užití (od jednodušších ke složitějším), mohou využívat výsledky/struktury předchozích.
  - **Forma každého dotazu** (v `queries.txt` i v dokumentaci): číslo + zadání v přirozeném jazyce; přesný příkaz spustitelný bez úprav; výstup z konzole (u dlouhých reprezentativní část + celkový počet); vysvětlení chování příkazů + jak pracují s daty; interpretace výsledku.
  - Každý dotaz vrací **data**, a **různá** data (žádné dva stejné).
  - **≥ 3 z 15 dotazů pracují s clusterem** (distribuce dat, výpadek uzlu, konzistence/replikace). Mezi nimi **simulace výpadku uzlu** (výpisy před/během/po obnovení + řešení). Mohou obsahovat i Docker/admin příkazy (`docker compose stop/start`, `nodetool status`, `redis-cli --cluster check`).
  - **Povinný dotaz dle DB**:
    - Redis: srovnání `FT.SEARCH`/`FT.AGGREGATE` v clusteru s rozložením klíčů (`CLUSTER KEYSLOT`, `CLUSTER COUNTKEYSINSLOT`) + jak se dotaz rozesílá na shardy.
    - MongoDB: dotaz s `$shardedDataDistribution` + interpretace vzhledem k shard key.
    - Cassandra: srovnání SAI vs. samostatná denormalizovaná tabulka, doložit `TRACING ON`.
  - Volitelná rozšíření: Redis vektorové/hybridní vyhledávání; Mongo `moveCollection`/`unshardCollection`/`reshardCollection`; Cassandra vektorové vyhledávání (`vector`, 5.0).

### Zdroje a nástroje — abecedně.

---

## 2. část (25 bodů) — Elastic Stack (ELK)

### Data
- Jeden **tematický celek**, **jiná data než v 1. části**.
- **≥ 6 datových souborů** v **≥ 3 kolekcích** (každá kolekce ≥ 2 soubory).
- **≥ 2 soubory mají ≥ 5 000 záznamů**.
- Každá kolekce **propojitelná** s alespoň jednou další (společný identifikátor — geografický, časový, id…); soubory uvnitř kolekce propojitelné být nemusí.
- Data musí umožňovat **smysluplné vizualizace**.
- **Zakázáno**: ukázkové řešení a IMDb (či obdoby).
- V oddílu **1. Data** uvést: zdroje + licence každé sady; tematický celek; co lze z dat získat; porozumění sloupcům (typy, obsah, integritní omezení); datový formát; jak data připravíte pro ELK (čištění, sjednocení, agregace); **analýza v Pythonu** (Jupyter/Pandas, stejný rozsah jako 1. část + ověření propojitelnosti kolekcí) — notebook ve `data/`, v README shrnutí; `data/requirements.txt`.

### Elastic Stack
- Uvést **verzi** (ES/Logstash/Kibana 9.2+, všechny stejné).
- Uzly: ES může běžet na 1 uzlu. Víc uzlů povoleno (nepovinné, bez bodů navíc) — pak nutné **TLS** mezi uzly.
- **Import dat přes Logstash**; vizualizace v **Kibaně**.
- Podrobný popis compose (vč. jednorázových služeb: nastavení zabezpečení, import dashboardu).
- Doporučené uspořádání: **1 kolekce = 1 index** se sdílenou **composable index template**; **každý soubor = samostatná pipeline** (`.conf`) zapisující do indexu své kolekce.
  - Pro každý soubor pipeline + registrace v `elk/logstash/config/pipelines.yml`.
  - V `.conf`: popsat příchozí zprávy, parsování, sloupce a typy.
  - Output do ES: uvést `template`, `template_name`, `template_overwrite`, `manage_template` + vysvětlit význam.
  - **Vlastní mapping template** (≥1 na index), formát **composable** (`index_patterns`, `template.settings`, `template.mappings`); **legacy `_template` nepoužívat**.
  - Mapovat/indexovat dle vlastních šablon (`elk/logstash/template`). V dokumentaci definice indexů + mapování sloupců + typy.
- **Zabezpečení**: `xpack.security.enabled` nechat zapnuté; hesla `elastic` a `kibana_system` nastaví jednorázová **setup služba**, hesla z `.env`; TLS povinné jen při více uzlech (certifikáty vytvoří setup); na 1 uzlu je HTTPS volitelné; **Logstash má vlastního uživatele s rolí smějící zapisovat jen do vašich indexů**.
- **Kontrola rozložení dat**: v šablonách nastavit + zdůvodnit `number_of_shards` a `number_of_replicas`. Po importu doložit `GET _cat/indices?v`, `GET _cat/shards?v`, `GET _cat/allocation?v` + interpretovat. Na 1 uzlu vysvětlit UNASSIGNED repliky → stav `yellow` a co pro `green`.
- Adresářová struktura (příklad, relativně k `2 - Elastic Stack`): `elk/elasticsearch/config/elasticsearch.yml`, `elk/kibana/config/kibana.yml`, `elk/logstash/config/{pipelines.yml,logstash.yml}`, `elk/logstash/pipeline/*.conf`, `elk/logstash/template/*.json`, `elk/logstash/data`, `elk/setup/`, `elk/queries/queries.txt`.
- **≥ 5 dotazů v JSON Query DSL** (Dev Tools). V souhrnu: ≥1 s filtrem (`bool/filter`), ≥1 s tříděním, ≥1 s wildcard, ≥2 pokročilé (agregace, nested, range, fulltext s fuzziness). Prvky mohou být kombinované, ale **každý ze 6 dotazů musí být netriviální**.
- **≥ 1 dotaz v ES|QL** (`STATS … BY`, `EVAL`, příp. `LOOKUP JOIN`) + porovnání s ekvivalentem v Query DSL.
- Dotazy uložit ve formátu konzole Dev Tools (`elk/queries/queries.txt`). Forma jako v 1. části.
- Netriviální dotaz ES = kombinace vyhledávání+filtrování (`bool`: must/filter/should/must_not), bucket agregace (terms, date_histogram, range, filters), metrické (avg/sum/max/cardinality/percentiles), pipeline (bucket_script, bucket_selector, cumulative_sum, derivative), práce s analyzéry/nested/aliasy/mappingem. NE prostý match/term/`_search`/jednoduchá agregace.
- **Dashboard v Kibaně s ≥ 8 smysluplnými pohledy**. Export (Saved Objects → NDJSON) do `results`, při startu **automatický import** (jednorázová služba `POST /api/saved_objects/_import`).
  - Primárně editor **Lens** (legacy jen kde Lens nenabízí, uvést v dokumentaci).
  - Každá vizualizace jiného **typu**; **≥ 4 grafy** + **1 heatmapa** kategoriální × kategoriální × metrika (heatmapa se do 4 grafů nepočítá; tabulky/texty také ne). Varianty téhož typu = jeden typ.
  - Každou vizualizaci popsat: co znázorňuje, jak jí rozumíte, jak jste k ní dospěli, jak jste s daty pracovali.

### Zdroje a nástroje — abecedně.

---

## Struktura odevzdávaného repozitáře

```
1 - NoSQL technologie/
  data/            # datové soubory, Jupyter notebook s analýzou, requirements.txt
  docker-compose.yml
  HOWTO.md
  queries.txt
  scripts/         # init skripty + kontrolní check.sh
  README.md        # Úvod / Architektura (schéma, specifika, cluster, uzly, sharding,
                   #   replikace, perzistence, distribuce, zabezpečení) / Případ užití /
                   #   Výhody a nevýhody / CAP + PACELC / Další specifika / Dataset /
                   #   Závěr / Prohlášení o použití AI / Zdroje
2 - Elastic Stack/
  data/            # datové soubory, Jupyter notebook, requirements.txt
  docker-compose.yml
  elk/             # veškerá konfigurace ELK
  HOWTO.md
  README.md        # Úvod / Data (zdroje, formát, úpravy) / Konfigurace / Dotazy /
                   #   Vizualizace / Závěr / Prohlášení o použití AI / Zdroje
  results/         # exportované saved objects (NDJSON) + obrázky vizualizací
    HOWTO.md       # popis tvorby vizualizací
    README.md      # popis jednotlivých vizualizací a výsledků
README.md          # základní info o adresáři
.env.example       # v obou částech; samotný .env NENÍ v repu
.gitignore         # obsahuje minimálně .env
```

## Obhajoba
Písemný test, 10 otázek k vlastnímu řešení (obě části): architektura, konfigurace, datové toky, zabezpečení, chování při výpadku, data, dotazy, vizualizace. **Každá hodnota v konfiguraci musí mít zdůvodnění.** Odpovědi musí vycházet z konkrétního řešení (názvy služeb, polí, indexů). Bez prokázání porozumění práce neuznána.

## Hodnocení (přehled)
- **Povinné, ale 0 b** (bez nich práce není úplná): společné Docker požadavky, HOWTO + check.sh, popis compose, Python analýza, Úvod/Závěr/Další specifika, Prohlášení o AI, zdroje.
- **1. část (25 b)**: architektura schéma 0–2,5 · specifika konfigurace 0–10 · případ užití 0–1 · výhody/nevýhody 0–1 · CAP/PACELC 0–0,5 · dotazy 0–10 (15× max 0,5 = max 7,5; z toho cluster dotazy max 2,5).
- **2. část (25 b)**: Data 0–5 · import 0–2 · načtení do indexu 0–2 · dotazy 6× 0–3 (2 b za dotazy + 1 b hloubka/ES\|QL) · vizualizace 0–8 (heatmapa max 2, grafy max 4×1, ostatní max 3×0,5, dashboard 0,5) · popis 0–5.
