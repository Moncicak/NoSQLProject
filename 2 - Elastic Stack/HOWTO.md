# HOWTO – nasazení 2. části (Elastic Stack)

Popis řešení je v [README.md](README.md), dotazy v [elk/queries/queries.txt](elk/queries/queries.txt).

## Požadavky

| | Minimum | Otestováno |
|---|---|---|
| Platforma | x86_64 (Linux, Windows/macOS s Docker Desktop) | Fedora 43, jádro Linux 7.0.10, x86_64, 16 CPU |
| RAM | **16 GB** (limity kontejnerů celkem 5 GB, skutečně ~4,3 GB) | 60 GB |
| Docker | Docker Engine 24+ s Compose v2 | Docker 29.5.2, Compose 5.0.2 |
| Disk | ~7 GB (obrazy ES 2,5 GB + Kibana 2,4 GB + Logstash 1,5 GB; data ~100 MB) | |
| Volné porty | 9200 (Elasticsearch), 5601 (Kibana) – lze změnit v `.env` | |

Na Linuxu Elastic doporučuje `vm.max_map_count` alespoň 262144 (Lucene mapuje soubory
indexu do paměti). Při `discovery.type: single-node` se startovní kontroly nevynucují,
takže ES nastartuje i s nižší hodnotou; na testovacím stroji je 1048576.

```bash
sysctl vm.max_map_count                       # zjištění
sudo sysctl -w vm.max_map_count=262144        # nastavení (do restartu)
```

ARM64 nebyl testován; oficiální obrazy Elastic existují i pro arm64.

## Spuštění

```bash
git clone git@github.com:Moncicak/NoSQLProject.git
cd "NoSQLProject/2 - Elastic Stack"
cp .env.example .env          # jediná příprava; hesla lze v .env změnit
docker compose up -d
```

Vše ostatní proběhne samo:

1. Elasticsearch nastartuje.
2. `es-setup` nastaví hesla, roli a uživatele Logstashe.
3. Logstash nainstaluje šablony a importuje 6 CSV.
4. `kibana-setup` naimportuje dashboard.

Na doběhnutí služeb lze počkat:

```bash
docker compose up -d --wait   # vrátí se, až jsou služby healthy a jednorázové služby doběhly
```

### Orientační doba startu

| Situace | Doba |
|---|---|
| První spuštění – stažení obrazů | podle připojení (~6,4 GB) |
| První spuštění – start služeb (obrazy stažené) | **~65 s** do `healthy` |
| Import dat (běží souběžně se startem Kibany) | **~80 s** od `docker compose up` do posledního dokumentu |
| Opakované `docker compose up -d` (data ve volumes) | ~10 s (nic se neimportuje znovu) |

## Jak poznám, že běží správně

Pro příkazy níže si načti hesla z `.env` do shellu:

```bash
set -a; source .env; set +a
```

### 1. Stav kontejnerů

```bash
docker compose ps -a --format '{{.Name}}\t{{.Status}}'
```

Očekávaný výstup:

```
elasticsearch   Up … (healthy)
es-setup        Exited (0) …
kibana          Up … (healthy)
kibana-setup    Exited (0) …
logstash        Up … (healthy)
```

### 2. Log jednorázových služeb

```bash
docker compose logs es-setup kibana-setup
```

Očekávaný výstup (zkráceně):

```
es-setup      | [es-setup] POST /_security/user/elastic/_password -> HTTP 200
es-setup      | [es-setup] POST /_security/user/kibana_system/_password -> HTTP 200
es-setup      | [es-setup] PUT /_security/role/logstash_writer -> HTTP 200
es-setup      | [es-setup] PUT /_security/user/logstash_writer -> HTTP 200
es-setup      | [es-setup] zabezpečení nastaveno – hotovo.
kibana-setup  | [kibana-setup] import dashboard.ndjson: OK ("successCount":13)
kibana-setup  | [kibana-setup] hotovo.
```

### 3. Indexy a počty dokumentů (po dokončení importu, ~80 s od startu)

```bash
curl -s -u "elastic:$ELASTIC_PASSWORD" 'localhost:9200/_cat/indices/flights,airports,airlines?v&s=index&h=index,health,pri,rep,docs.count'
```

Očekávaný výstup:

```
index    health pri rep docs.count
airlines yellow   1   1      73824
airports yellow   1   1     134754
flights  yellow   1   1     117118
```

- `airlines` = 6 161 dopravců + 67 663 linek, `airports` = 86 343 letišť + 48 411 drah,
  `flights` = 53 975 + 63 143 letů.
- Stav `yellow` je na jednom uzlu správný: repliky nemají kam se přidělit (README, kapitola 5).
- Dokud import běží, počty rostou.
- V logu Logstashe nesmí být chyby zápisu:
  `docker compose logs logstash | grep -c "Could not index"` → `0`.

### 4. Šablony a rozložení shardů

```bash
curl -s -u "elastic:$ELASTIC_PASSWORD" 'localhost:9200/_cat/templates?v&s=name' | grep -E '^(name|flights|airports|airlines) '
curl -s -u "elastic:$ELASTIC_PASSWORD" 'localhost:9200/_cat/shards/flights,airports,airlines?v&s=index'
curl -s -u "elastic:$ELASTIC_PASSWORD" 'localhost:9200/_cat/allocation?v'
```

Očekávaný výstup:

- 3 composable šablony `airlines`, `airports`, `flights` s `index_patterns` [airlines],
  [airports], [flights] a prioritou 200 (u composable šablon se ve sloupci `order`
  zobrazuje priorita);
- u každého indexu primární shard `p STARTED` na uzlu `es01` a replika `r UNASSIGNED`;
- v alokaci 1 uzel a řádek `UNASSIGNED 3`.

### 5. Zabezpečení

Bez přihlášení Elasticsearch odmítne požadavek:

```bash
curl -s localhost:9200
```

Očekávaný výstup: `"missing authentication credentials for REST request [/]"` (HTTP 401).

Uživatel Logstashe smí jen zapisovat do svých indexů, nesmí číst, mazat ani psát jinam:

```bash
W="$LOGSTASH_WRITER_USER:$LOGSTASH_WRITER_PASSWORD"
curl -s -u "$W" 'localhost:9200/flights/_search?size=0' | grep -o 'is unauthorized[^,]*'
curl -s -u "$W" -X DELETE 'localhost:9200/flights' | grep -o 'is unauthorized[^,]*'
curl -s -u "$W" -X POST 'localhost:9200/jiny-index/_doc' -H 'Content-Type: application/json' -d '{"a":1}' | grep -o 'is unauthorized[^,]*'
```

Očekávaný výstup: třikrát `is unauthorized for user [logstash_writer] …`.

### 6. Kibana, dashboard a dotazy

1. Otevřít http://localhost:5601 a přihlásit se jako `elastic` s heslem `ELASTIC_PASSWORD`
   z `.env`.
2. **Dashboard:** menu → Dashboards → *Letecká doprava USA – zpoždění a storna (leden
   a červenec 2025)*. Má se zobrazit 9 vizualizací s časovým rozsahem
   1. 1. 2025 – 1. 8. 2025 (uložený s dashboardem). Pokud by se po úpravě rozsahu
   zobrazovalo „No results“, je potřeba vrátit rozsah na leden–červenec 2025.
3. **Dotazy:** menu → Dev Tools → Console. Vložit blok z `elk/queries/queries.txt`
   (řádky začínající `#` jsou komentáře) a spustit (Ctrl+Enter). Výsledek má odpovídat
   výstupu uvedenému pod dotazem.

Stejné dotazy lze spustit i z příkazové řádky, např. ES|QL dotaz 7:

```bash
curl -s -u "elastic:$ELASTIC_PASSWORD" -H 'Content-Type: application/json' \
  'localhost:9200/_query?format=txt' \
  -d '{"query":"FROM flights | STATS n = COUNT(*) BY month | SORT month"}'
```

Očekávaný výstup: `53975 | 2025-01` a `63143 | 2025-07`.

## Opakované spuštění a idempotence

```bash
docker compose up -d
docker compose restart logstash
curl -s -u "elastic:$ELASTIC_PASSWORD" 'localhost:9200/_cat/count/flights,airports,airlines?h=count'
```

Očekávaný výstup: `325696`. Počet se nezmění: sincedb brání opětovnému čtení souborů
a dokumenty mají deterministické `_id`.

## Zastavení a úklid

```bash
docker compose stop            # zastaví, data zůstanou
docker compose down            # odstraní kontejnery a síť, volumes (indexy, sincedb) zůstanou
docker compose down -v         # odstraní i volumes – další start proběhne od nuly
```

Ověření čistého startu: `docker compose down -v && docker compose up -d --wait`.

## Řešení problémů

| Příznak | Příčina / řešení |
|---|---|
| Logstash nebo Kibana je `unhealthy`, `docker inspect … OOMKilled=true` | Nedostatek paměti – zvýšit `LS_MEM_LIMIT` / `KIBANA_MEM_LIMIT` v `.env`. |
| Indexy jsou prázdné a Logstash nic nečte | Sincedb je ve volume `logstash-data`: pokud byly indexy smazány ručně, ale volume ne, Logstash soubory považuje za přečtené – `docker compose down -v` a start znovu. |
| `bind: address already in use` | Port 9200 nebo 5601 je obsazený – změnit `ES_PORT` / `KIBANA_PORT` v `.env`. |
| Po změně hesel v `.env` se Kibana nepřihlásí | Heslo `elastic` se při prvním startu uloží do indexu; `es-setup` ho při dalším startu nastaví podle `.env` jen s původním heslem. Nejjednodušší je `docker compose down -v`. |
| `Permission denied` u bind mountů (Fedora, RHEL) | SELinux – mounty mají `:z`; ověřit, že Docker běží s podporou SELinux. |
