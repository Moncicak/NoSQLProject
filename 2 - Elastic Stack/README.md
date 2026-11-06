# 2. část – Elastic Stack: letecká doprava v USA

Postup spuštění a ověření je v [HOWTO.md](HOWTO.md), dotazy v [elk/queries/queries.txt](elk/queries/queries.txt),
vizualizace v [results/README.md](results/README.md).

## Obsah

1. [Úvod](#1-úvod)
2. [Data](#2-data)
3. [Konfigurace Elastic Stacku](#3-konfigurace-elastic-stacku)
4. [Popis docker-compose.yml](#4-popis-docker-composeyml)
5. [Rozložení dat v indexech](#5-rozložení-dat-v-indexech)
6. [Dotazy](#6-dotazy)
7. [Vizualizace](#7-vizualizace)
8. [Závěr](#8-závěr)
9. [Prohlášení o použití AI](#9-prohlášení-o-použití-ai)
10. [Zdroje a nástroje](#10-zdroje-a-nástroje)

---

## 1. Úvod

Tematickým celkem je **letecká doprava v USA**: spolehlivost letů (zpoždění a zrušení)
v lednu a červenci 2025, doplněná o číselník letišť a drah a o dopravce a jejich linky.
Data se importují do Elasticsearch přes Logstash, dotazují v Query DSL a ES|QL a
vizualizují v Kibaně.

Čtenář se dozví:

- odkud data pocházejí, jak byla vyčištěna a co z nich lze zjistit (kapitola 2 a notebook),
- jak je nastaven Elasticsearch, Logstash a Kibana: šablony indexů, pipeline,
  zabezpečení, paměť (kapitoly 3–5),
- 8 dotazů od filtrování po pipeline agregace, fulltext a ES|QL s `LOOKUP JOIN` (kapitola 6),
- dashboard s 9 vizualizacemi (kapitola 7).

Verze: **Elasticsearch, Logstash a Kibana 9.5.5** (všechny stejné; pravidlo verzí
povoluje 9.2–9.5, použita nejnovější). Obrazy jsou oficiální z Docker Hubu:
`elasticsearch:9.5.5`, `logstash:9.5.5`, `kibana:9.5.5`.

**Co součástí není:**

- **Víc uzlů Elasticsearch** – zadání povoluje 1 uzel a druhý uzel by nepřinesl body
  navíc; vyžadoval by TLS mezi uzly a víc paměti.
- **HTTPS** – na 1 uzlu je volitelné. Komunikace jde přes interní Docker síť a
  port 9200 je určen pro lokální přístup.
- **Průběžný (streamovaný) import** – data jsou statická, import je jednorázový.
- **Plná data BTS** – byl použit 10% vzorek (kapitola 2.3).

## 2. Data

### 2.1 Zdroje a licence

| Kolekce (index) | Soubor | Záznamů | Zdroj | Licence |
|---|---|---|---|---|
| **flights** | `data/flights_2025_01.csv` | 53 975 | US Bureau of Transportation Statistics (BTS) – *Reporting Carrier On-Time Performance (1987–present)*, leden 2025 | Public domain (dílo vlády USA) |
| | `data/flights_2025_07.csv` | 63 143 | dtto, červenec 2025 | Public domain |
| **airports** | `data/airports.csv` | 86 343 | OurAirports (David Megginson) | Public domain (The Unlicense) |
| | `data/runways.csv` | 48 411 | OurAirports | Public domain |
| **airlines** | `data/airlines.csv` | 6 161 | OpenFlights | Open Database License (ODbL) 1.0 |
| | `data/routes.csv` | 67 663 | OpenFlights (stav 2014) | ODbL 1.0 |

Všech 6 souborů má ≥ 5 000 záznamů (zadání vyžaduje alespoň 2). Celkem 3 kolekce
po 2 souborech.

### 2.2 Co lze z dat zjistit

- Jak spolehliví jsou jednotliví dopravci, letiště a časy odletu; jak se liší zima a léto.
- Proč lety mají zpoždění (5 příčin podle BTS) a proč se ruší (4 důvody).
- Jak se zpoždění během dne řetězí (zpožděné letadlo zpozdí další let).
- Kde leží letiště a jaké mají dráhy (geo data, povrchy, délky) – pro mapy a kontext.
- Jak vypadala síť linek a které uzly mají nejvíc destinací (historicky, 2014).

**Propojení kolekcí** (ověřeno v notebooku):

| Vazba | Společný identifikátor | Pokrytí |
|---|---|---|
| flights → airports | `origin`, `dest` = `airports.iata_code` | 100 % |
| flights → airlines | `airline` = `airlines.iata` (aktivní dopravci) | 100 % |
| routes → airports | `src`, `dst` = `airports.iata_code` | 99,0 % |
| routes → airlines | `airline` = `airlines.iata` / `icao` | 98,7 % / 99,3 % |
| runways → airports (uvnitř kolekce) | `airport_ident` = `airports.ident` | 100 % |

### 2.3 Datové soubory, sloupce a typy

Formát je CSV v UTF-8 s hlavičkou a oddělovačem čárka. Texty obsahující čárku jsou
v uvozovkách. Prázdná hodnota znamená, že údaj chybí. Podrobný popis sloupců je v
komentářích pipeline (`elk/logstash/pipeline/*.conf`) a mapování v kapitole 3.3.

- **Lety (BTS)** – 34 sloupců:
  - datum, den v týdnu,
  - dopravce (kód IATA), imatrikulace letadla, číslo letu,
  - letiště odletu a příletu (kód IATA, město, stát),
  - plánované a skutečné časy odletu a příletu (HHMM, místní čas, bez úvodních nul),
  - zpoždění v minutách (záporné = dřív), příznaky zpoždění ≥ 15 min,
  - pojíždění (taxi out/in), zrušení a jeho kód (A dopravce, B počasí, C NAS = řízení
    letového provozu, D bezpečnost), odklonění,
  - plánovaná a skutečná doba letu, vzdálenost v mílích,
  - 5 příčin zpoždění v minutách (vyplněné jen u zpoždění ≥ 15 min; jejich součet = zpoždění příletu).

  Integritní omezení: kombinace datum + dopravce + číslo letu + letiště + plánovaný
  čas je jedinečná (použito jako `_id`).
- **Letiště (OurAirports)**:
  - `id` (jedinečné), `ident` (jedinečný kód ICAO nebo lokální kód),
  - `type` (`large_airport`, `medium_airport`, `small_airport`, `heliport`, `closed` …),
  - název, souřadnice WGS84, nadmořská výška ve stopách,
  - kontinent, země a region (ISO), obec,
  - příznak pravidelné dopravy, kódy ICAO, IATA a GPS.
- **Dráhy (OurAirports)**: `id`, odkaz na letiště (`airport_ref` = `airports.id`,
  `airport_ident` = `airports.ident`), délka a šířka (ft), povrch (volný text) a
  normalizovaná kategorie, osvětlení, uzavření, označení konců (např. 09/27), kurz.
- **Dopravci (OpenFlights)**: `airline_id` (jedinečné), název, alias, kód IATA (2 znaky),
  kód ICAO (3 znaky), volací znak, země, aktivní (Y/N).
- **Linky (OpenFlights)**: dopravce (kód a id), letiště odletu a příletu (kód a id),
  codeshare, počet mezipřistání, typy letadel (seznam oddělený mezerou).

### 2.4 Příprava dat pro ELK

Skript [`data/prepare_data.py`](data/prepare_data.py) stáhne zdroje z **pevných URL**:
konkrétní commit repozitářů OurAirports a OpenFlights a konkrétní měsíční archiv BTS.
Pak ověří **SHA-256** a vytvoří 6 CSV. Výsledné soubory jsou v repozitáři (každý pod
10 MB); skript slouží k reprodukci přípravy, při startu se nespouští. Kroky:

1. **Výběr a přejmenování sloupců:**
   - BTS má 109 sloupců, převzato 34 a přejmenováno do snake_case;
   - z OurAirports se vynechávají odkazy a klíčová slova;
   - formát OpenFlights `.dat` (bez hlavičky, `\N` = chybí) se převádí na CSV s hlavičkou.
2. **Vzorek letů:** 10 % každého měsíce s pevným seedem 42. Plná data mají 1,17 milionu
   letů a červencový soubor by po výběru sloupců měl 110 MB, tedy nad limitem
   GitHubu 100 MB. Vzorek zachovává rozložení (dopravci, letiště, časy) a import trvá
   desítky sekund.
3. **Čištění:**
   - zastaralá jména 3 dopravců z OpenFlights (2014) aktualizována podle BTS: MQ → Envoy Air,
     OH → PSA Airlines, YX → Republic Airways;
   - 72 řádků dopravců s posunutými sloupci opraveno – jméno s čárkou bylo ve zdroji
     rozděleno do dvou polí (např. „Alaska Airlines, Inc.“);
   - letiště KPBI dostalo kód IATA `PBI` platný v roce 2025 (OurAirports už uvádí nový kód `DJT`);
   - nulové a záporné rozměry drah jsou nahrazeny prázdnou hodnotou;
   - `active` sjednoceno na Y/N;
   - volný text povrchu dráhy (ASP, ASPH, Asphalt, CON, TURF…) normalizován do `surface_category`.
4. **Transformace v Logstashi** (kapitola 3.4): typy, boolean příznaky, `geo_point`,
   čas odletu jako `@timestamp`, odvozená pole (stav letu, hlavní příčina zpoždění,
   trasa) a obohacení o jméno dopravce.

Pozor na hodnotu `NA`: znamená Severní Ameriku (kontinent) a Namibii (země). Nesmí se
brát jako chybějící hodnota – pandas i Logstash ji ponechávají jako text.

### 2.5 Analýza v Pythonu

Notebook [`data/analyza_dat.ipynb`](data/analyza_dat.ipynb) (s výstupy) a knihovny
s verzemi v [`data/requirements.txt`](data/requirements.txt). Pro každý soubor obsahuje
počty a typy, chybějící hodnoty s vysvětlením, statistiky, četnosti a grafy, k tomu
ověření propojitelnosti kolekcí. Shrnutí:

- **Chybějící hodnoty mají věcný důvod:**
  - časy a zpoždění chybí u 3 232 zrušených a 411 odkloněných letů,
  - příčiny zpoždění chybí u letů zpožděných méně než 15 min (81,7 % v lednu, 71,8 % v červenci),
  - `iata_code` má jen 10,5 % letišť – kód IATA dostávají letiště s obchodní dopravou.
- **Zpoždění:**
  - v červenci je zpožděno ≥ 15 min 29,1 % letů, v lednu 19,0 %;
  - podíl zpožděných odletů roste během dne z 8,2 % (5 h) na 37,8 % (19 h);
  - nejhorší dopravci jsou Frontier (30,3 %) a JetBlue (30,1 %), nejlepší Hawaiian (17,1 %).
- **Rušení:** převládá počasí (1 396 v lednu, 1 058 v červenci). V červenci výrazně
  přibývá rušení kvůli řízení letového provozu (40 → 301).
- **Dráhy:** nejčastější povrch je tráva (16 498) a asfalt (15 777); mezi zeměmi jsou
  velké rozdíly (Rusko 65,7 % beton, Argentina 66,8 % tráva).
- **Linky (2014)** se s trasami BTS 2025 shodují jen z 39,5 %. Slouží jako historický
  kontext, ne jako aktuální číselník.
- **Známá omezení:**
  - jednopísmenné kódy povrchů drah (hlavně Austrálie) spadají do `other`;
  - 373 linek má místo kódu IATA kód ICAO dopravce;
  - 2 řádky dopravců se jménem se dvěma čárkami zůstaly částečně posunuté (nejsou to dopravci z BTS).

## 3. Konfigurace Elastic Stacku

### 3.1 Adresářová struktura

```
2 - Elastic Stack/
  docker-compose.yml, .env.example
  data/                         CSV soubory, prepare_data.py, notebook, requirements.txt
  elk/elasticsearch/config/elasticsearch.yml
  elk/kibana/config/kibana.yml
  elk/logstash/config/logstash.yml, pipelines.yml
  elk/logstash/pipeline/        6 × .conf (1 soubor = 1 pipeline)
  elk/logstash/template/        3 × composable index template (.json)
  elk/setup/                    setup.sh (zabezpečení), kibana-setup.sh (import dashboardu)
  elk/queries/queries.txt       dotazy ve formátu Dev Tools
  results/                      dashboard.ndjson, snímky, popis vizualizací
```

Adresář `elk/logstash/data` z doporučené struktury není: sincedb a stav Logstashe jsou
v pojmenovaném volume `logstash-data`. Bind mount by přežil `docker compose down -v`,
takže by Logstash po smazání indexů data znovu nenačetl.

### 3.2 Indexy: 1 kolekce = 1 index

| Index | Soubory (pipeline) | Dokumentů | Rozlišení typu záznamu |
|---|---|---|---|
| `flights` | flights-2025-01, flights-2025-07 | 117 118 | (jeden typ) |
| `airports` | airports, runways | 134 754 | `record_type`: airport / runway |
| `airlines` | airlines, routes | 73 824 | `record_type`: airline / route |

Každý index má vlastní **composable index template** (`elk/logstash/template/*.json`,
formát `index_patterns` + `priority` + `template.settings` + `template.mappings`). Šablonu
sdílí obě pipeline kolekce. Legacy `_template` se nepoužívá.

**Společná nastavení:**

- `number_of_shards: 1`: indexy mají 10–42 MB, doporučená velikost shardu je 10–50 GB.
  Víc shardů by jen přidalo režii (každý shard je samostatný Lucene index s vlastní
  pamětí a soubory) a dotazy by se zbytečně rozdělovaly. Jeden shard dává i přesné
  `terms` agregace (bez `doc_count_error`).
- `number_of_replicas: 1`: řešení je připravené na druhý uzel, na kterém by replika
  zajistila dostupnost při výpadku. Na 1 uzlu zůstávají repliky `UNASSIGNED` a cluster
  je **yellow** (kapitola 5).
- `refresh_interval: 5s`: méně častý refresh než výchozí 1 s urychlí import (méně malých
  segmentů); data jsou statická, okamžitá viditelnost není potřeba.
- `dynamic: strict`: dokument s polem, které šablona nezná, se odmítne. Chrání to před
  překlepy a nechtěnými poli. Při vývoji takto vyšlo najevo, že Logstash přidává
  `@timestamp` i k číselníkům (kapitola 3.4).

**Specifika:**

- `airports`: **`index.mode: lookup`**. Index je pravou stranou ES|QL `LOOKUP JOIN`
  (dotaz Q8): index v tomto režimu musí mít právě 1 primární shard, aby ho šlo celý
  připojit ke každému řádku levé strany. Počet replik se nenastavuje, platí výchozí 1
  (na 1 uzlu `UNASSIGNED`, stejně jako u ostatních indexů).
- `airports`, `airlines`: vlastní **analyzér `name_folding`** (tokenizér standard +
  `lowercase` + `asciifolding`) pro názvy. „São Paulo“ se indexuje jako „sao paulo“,
  takže fulltext funguje i bez diakritiky (Q3).

### 3.3 Mapování polí

**Typy polí a důvody:**

- **`keyword`**: kódy a kategorie (`airline`, `origin`, `status`, `iata_code`, `type`…).
  Slouží k přesnému filtrování, agregacím a řazení.
- **`text`** + podpole **`keyword`**: názvy a města (`name`, `origin_city`,
  `municipality`). Fulltext jde na `text`, agregace na `.keyword`; u názvů letišť a dopravců
  `ignore_above: 256`
  nevytváří keyword z extrémně dlouhých hodnot.
- **Číselné typy podle rozsahu:**
  - `byte`: den v týdnu, hodina, mezipřistání;
  - `short`: časy HHMM a minuty letu;
  - `integer`: zpoždění (až 2 203 min, záporná), vzdálenost, rozměry drah;
  - `long`: id OurAirports;
  - `float`: kurz dráhy.
- **`boolean`**: příznaky (`cancelled`, `diverted`, `dep_delayed_15`, `lighted`, `active`…).
  Převádějí se v Logstashi z 0/1, Y/N, yes/no.
- **`date`**: `@timestamp` (plánovaný odlet) a `flight_date` (formát `yyyy-MM-dd`).
- **`geo_point`**: `location` letiště (z `latitude_deg`, `longitude_deg`).

**`flights`** (42 polí):

| Pole | Typ | Obsah |
|---|---|---|
| `@timestamp` | date | plánovaný odlet (místní čas letiště, uložený jako UTC) |
| `flight_date` | date | datum letu |
| `month` | keyword | `2025-01` / `2025-07` (odvozeno) |
| `day_of_week`, `dep_hour` | byte | den v týdnu 1–7, hodina plánovaného odletu (odvozeno) |
| `airline`, `airline_name` | keyword | kód dopravce, jméno (obohaceno v Logstashi) |
| `tail_number`, `flight_number` | keyword | imatrikulace, číslo letu |
| `origin`, `dest`, `route` | keyword | letiště IATA, trasa `ORD-LGA` (odvozeno) |
| `origin_city`, `dest_city` | text + keyword | město („Chicago, IL“) |
| `origin_state`, `dest_state` | keyword | stát USA |
| `crs_dep_time`, `dep_time`, `crs_arr_time`, `arr_time` | short | čas HHMM |
| `dep_delay`, `arr_delay` | integer | zpoždění v minutách (záporné = dřív) |
| `dep_delayed_15`, `arr_delayed_15` | boolean | zpoždění ≥ 15 min |
| `dep_time_blk` | keyword | hodinový blok odletu („0600-0659“) |
| `taxi_out`, `taxi_in`, `crs_elapsed_time`, `actual_elapsed_time`, `air_time` | short | minuty |
| `distance` | integer | vzdálenost v mílích |
| `cancelled`, `diverted` | boolean | zrušen, odkloněn |
| `cancellation_code`, `cancellation_reason` | keyword | kód A–D, text (carrier, weather, national_air_system, security) |
| `status` | keyword | on_time / delayed / cancelled / diverted (odvozeno) |
| `carrier_delay`, `weather_delay`, `nas_delay`, `security_delay`, `late_aircraft_delay` | integer | minuty zpoždění podle příčiny |
| `main_delay_cause` | keyword | příčina s nejvíce minutami (odvozeno) |

**`airports`**:

| Pole | Typ | Záznam |
|---|---|---|
| `record_type` | keyword | oba |
| `id` | long | oba (id letiště / dráhy) |
| `ident`, `type`, `continent`, `iso_country`, `iso_region`, `icao_code`, `iata_code`, `gps_code` | keyword | letiště |
| `name`, `municipality` | text (`name_folding`) + keyword | letiště |
| `location` | geo_point | letiště |
| `elevation_ft` | integer | letiště |
| `scheduled_service` | boolean | letiště |
| `airport_ref` | long | dráha |
| `airport_ident`, `surface`, `surface_category`, `le_ident`, `he_ident` | keyword | dráha |
| `length_ft`, `width_ft` | integer | dráha |
| `lighted`, `closed` | boolean | dráha |
| `le_heading_deg` | float | dráha |

**`airlines`**:

| Pole | Typ | Záznam |
|---|---|---|
| `record_type` | keyword | oba |
| `airline_id` | integer | oba |
| `name`, `callsign` | text (`name_folding`) + keyword | dopravce |
| `alias` | text (`name_folding`) | dopravce |
| `iata`, `icao`, `country` | keyword | dopravce |
| `active` | boolean | dopravce |
| `airline`, `src`, `dst`, `route` | keyword | linka |
| `src_id`, `dst_id` | integer | linka |
| `codeshare` | boolean | linka |
| `stops` | byte | linka |
| `equipment` | keyword (pole hodnot) | linka |

### 3.4 Logstash: pipeline

Každý soubor má vlastní pipeline (`elk/logstash/pipeline/<soubor>.conf`) registrovanou
v `elk/logstash/config/pipelines.yml`. Všechny mají `pipeline.workers: 1` (6 pipeline
běží souběžně, data jsou malá) a `pipeline.batch.size: 1000` (méně, větších bulk
požadavků). Každý `.conf` začíná komentářem s popisem příchozí zprávy a sloupců.

**Input – `file`:**

- `mode => "read"`: soubor se přečte jednou celý (ne sledování konce jako u logů).
- `sincedb_path` ve volume `logstash-data`: Logstash si pamatuje přečtené soubory a po
  restartu je nenačte znovu.
- `file_completed_action => "log"`: zdroj je připojený jen pro čtení, proto se nemaže,
  jen zapíše do logu.

**Filtry:**

| Filtr | Použití |
|---|---|
| `csv` | parsování řádku podle `columns`; `skip_header` přeskočí hlavičku, `skip_empty_columns` vynechá prázdná pole (v dokumentu nebude pole místo prázdného řetězce); `convert` převede čísla |
| `mutate` | `convert` boolean (0/1, Y/N, yes/no – csv filtr umí jen true/false), `rename`, `add_field` (`route`, `location` „lat,lon“, `record_type`), `split` (typy letadel na pole), `remove_field` |
| `ruby` (flights) | z HHMM spočítá hodinu odletu a řetězec plánovaného odletu (2400 = půlnoc), `month`, `status` a `main_delay_cause` (příčina s nejvíce minutami) |
| `date` (flights) | `@timestamp` = plánovaný odlet, `timezone => "UTC"` (viz níže) |
| `translate` (flights) | kód zrušení → důvod; kód dopravce → jméno (14 dopravců) |
| `fingerprint` (routes) | SHA1 z obsahu linky jako `_id` (linka nemá vlastní identifikátor) |

**Čas letu:** BTS uvádí místní čas letiště bez časového pásma. Čas se ukládá „jak je“
(jako UTC) a Kibana má v `kibana.yml` nastaveno zobrazení v UTC
(`uiSettings.overrides.dateFormat:tz`). Hodinové grafy tak ukazují místní hodiny odletu.
Převod na skutečné UTC by vyžadoval pásmo každého letiště a při čtení by se
posunuly hodiny.

**`@timestamp` u číselníků:** Logstash přidá každé události `@timestamp` (čas importu).
U letišť, drah, dopravců a linek nemá význam a striktní mapování by dokument odmítlo,
proto se v pipeline odstraňuje.

**Output – `elasticsearch`:**

```ruby
elasticsearch {
  hosts => ["http://elasticsearch:9200"]
  user => "${LOGSTASH_WRITER_USER}"  password => "${LOGSTASH_WRITER_PASSWORD}"
  index => "flights"
  document_id => "%{[@metadata][doc_id]}"
  data_stream => false        ilm_enabled => false
  manage_template => true
  template_api => "composable"
  template => "/usr/share/logstash/template/flights.json"
  template_name => "flights"
  template_overwrite => true
}
```

| Volba | Význam |
|---|---|
| `manage_template => true` | Logstash při startu pipeline nainstaluje šablonu do ES, ještě před prvním zápisem. Index tak vznikne už s naším mapováním. |
| `template` | cesta k JSON souboru se šablonou (v kontejneru, připojeno z `elk/logstash/template`) |
| `template_name` | jméno šablony v ES (`GET _index_template/flights`) |
| `template_overwrite => true` | existující šablona se stejným jménem se přepíše. Změna v repu se tak projeví; obě pipeline kolekce instalují stejný soubor, takže přepsání nic nemění. |
| `template_api => "composable"` | použije `_index_template` (composable), ne zastaralé `_template` |
| `data_stream => false`, `ilm_enabled => false` | zápis do obyčejného indexu se zadaným jménem; ne data stream ani ILM politika (data nejsou časová řada logů a nerotují se) |
| `document_id` | deterministické `_id` (let: datum_dopravce+číslo_letiště_čas; letiště `airport-<id>`; dráha `runway-<id>`; dopravce `airline-<id>`; linka SHA1). Opakovaný import dokument přepíše, nezdvojí. |

### 3.5 Zabezpečení

- `xpack.security.enabled: true`: autentizace i autorizace jsou zapnuté. Bez přihlášení
  ES vrací `401`.
- **Hesla** jsou jen v `.env`. Elasticsearch při prvním startu převezme `ELASTIC_PASSWORD`
  jako heslo uživatele `elastic`. Jednorázová služba **`es-setup`** (`elk/setup/setup.sh`)
  pak nastaví:
  - heslo uživatele `elastic` (znovu, idempotentně),
  - heslo uživatele `kibana_system` (Kibana se jím přihlašuje k ES),
  - roli **`logstash_writer`**:
    ```json
    { "cluster": ["monitor", "manage_index_templates"],
      "indices": [{ "names": ["flights","airports","airlines"],
                    "privileges": ["create_index","index","view_index_metadata"] }] }
    ```
    `manage_index_templates` je nutné kvůli `manage_template => true`, `monitor` pro
    kontrolu verze clusteru při startu výstupu. Na indexy jen vytvoření a zápis
    dokumentů, ne mazání ani čtení dat;
  - uživatele **`${LOGSTASH_WRITER_USER}`** s touto rolí. Logstash do jiného indexu
    zapsat nemůže (ověřeno v HOWTO).
- `action.auto_create_index: "flights,airports,airlines,.*"`: překlep v názvu indexu
  v pipeline nevytvoří nový index.
- **TLS:** na 1 uzlu se nepoužívá, transportní vrstva nekomunikuje s dalším uzlem.
  HTTP je bez TLS (volitelné). Při rozšíření na víc uzlů by `es-setup` musel
  vygenerovat certifikáty (`elasticsearch-certutil`).
- Kibana má šifrovací klíč uložených objektů z `.env`
  (`xpack.encryptedSavedObjects.encryptionKey`).

### 3.6 Paměť

| Služba | Halda JVM | Limit kontejneru | Naměřeno | Zdůvodnění |
|---|---|---|---|---|
| elasticsearch | `ES_HEAP=1g` (`-Xms1g -Xmx1g`) | 2 GB | ~1,7 GB | Halda ≤ 50 % paměti kontejneru, zbytek pro Lucene a souborovou cache; ~80 MB indexů se vejde do paměti. Xms = Xmx, aby se halda za běhu nezvětšovala. |
| logstash | `LS_HEAP=512m` | 1,5 GB | 1,3–1,5 GB (bez OOM) | 6 malých pipeline s dávkou 1 000 událostí se vejde do 512 MB haldy. Zbytek tvoří JRuby, metaspace a buffery mimo haldu. S limitem 1 GB Logstash opakovaně narážel na hranici (`memory.events max`), proto 1,5 GB. |
| kibana | (Node.js) | 1,5 GB | ~1,3 GB | Kibana 9 při startu vytváří systémové indexy a pluginy. S 1 GB byla těsně u limitu. |

Součet limitů je 5 GB, skutečná spotřeba ~4,3 GB, řešení tedy běží na stroji s 16 GB RAM.
Se současně spuštěnou 1. částí by součet limitů byl 18 GB (skutečná spotřeba obou
částí ~8 GB); na 16 GB stroji je proto vhodné části spouštět postupně.

## 4. Popis docker-compose.yml

Compose Specification (bez `version`), projekt `elk-flights`. Kotva `x-es-env`
sdílí proměnnou `ELASTIC_PASSWORD`.

### 4.1 Služby

| Služba | Obraz | Účel |
|---|---|---|
| `elasticsearch` | `elasticsearch:${STACK_VERSION}` (9.5.5) | úložiště a vyhledávání, 1 uzel |
| `es-setup` | `elasticsearch:9.5.5` | jednorázově: hesla, role a uživatel Logstashe (`elk/setup/setup.sh`) |
| `logstash` | `logstash:9.5.5` | import 6 CSV přes 6 pipeline |
| `kibana` | `kibana:9.5.5` | vizualizace, Dev Tools |
| `kibana-setup` | `kibana:9.5.5` | jednorázově: import dashboardu z `results/dashboard.ndjson` (`elk/setup/kibana-setup.sh`) |

Obrazy jsou oficiální (Docker Official Images); jednorázové služby používají
obrazy, které už v řešení jsou a obsahují `curl` a `bash`, takže se nic dalšího nestahuje.

### 4.2 Porty

| Služba | Host | Kontejner | Poznámka |
|---|---|---|---|
| elasticsearch | `${ES_PORT}` (9200) | 9200 | REST API (curl, nástroje); transport 9300 jen interně |
| kibana | `${KIBANA_PORT}` (5601) | 5601 | webové rozhraní |
| logstash | – | 9600 | API jen interně (healthcheck) |

### 4.3 Volumes

| Volume | Typ | Cesta v kontejneru | Přežije restart / `down` |
|---|---|---|---|
| `es-data` | pojmenovaný | `/usr/share/elasticsearch/data` | ano (smaže jen `down -v`) |
| `logstash-data` | pojmenovaný | `/usr/share/logstash/data` (sincedb) | ano |
| `kibana-data` | pojmenovaný | `/usr/share/kibana/data` | ano (uložené objekty jsou v ES) |
| `elk/*/config/*.yml` | bind (ro) | konfigurační soubory | soubory v repu |
| `elk/logstash/pipeline`, `template` | bind (ro) | `/usr/share/logstash/pipeline`, `/template` | soubory v repu |
| `./data` | bind (ro) | `/usr/share/logstash/input` | soubory v repu |
| `elk/setup`, `./results` | bind (ro) | `/setup`, `/results` | soubory v repu |

### 4.4 Proměnné prostředí (`.env`)

| Proměnná | Význam | Použito |
|---|---|---|
| `STACK_VERSION` | verze ES, Logstash a Kibany | všechny obrazy |
| `ELASTIC_PASSWORD` | heslo superuživatele `elastic` | ES (bootstrap), es-setup, healthchecky, kibana-setup |
| `KIBANA_SYSTEM_PASSWORD` | heslo `kibana_system` | es-setup, Kibana (`kibana.yml`) |
| `LOGSTASH_WRITER_USER`, `LOGSTASH_WRITER_PASSWORD` | uživatel Logstashe | es-setup, pipeline (`${…}`) |
| `KIBANA_ENCRYPTION_KEY` | klíč pro šifrované uložené objekty | Kibana |
| `ES_HEAP`, `LS_HEAP` | velikost haldy JVM | `ES_JAVA_OPTS`, `LS_JAVA_OPTS` |
| `ES_MEM_LIMIT`, `LS_MEM_LIMIT`, `KIBANA_MEM_LIMIT` | paměťové limity | `deploy.resources.limits.memory` |
| `ES_PORT`, `KIBANA_PORT` | porty na hostiteli | `ports` |

### 4.5 Síť

Jedna bridge síť **`elk`**; služby se adresují jménem (`http://elasticsearch:9200`,
`http://kibana:5601`).

### 4.6 Závislosti, pořadí startu a healthchecky

```
elasticsearch ──healthy──► es-setup ──completed──► logstash (healthy)
                                    └─completed──► kibana ──healthy──► kibana-setup
```

| Služba | Healthcheck | interval / timeout / retries / start_period |
|---|---|---|
| elasticsearch | `_cluster/health` s přihlášením, stav green nebo yellow (yellow je na 1 uzlu očekávaný) | 10 s / 5 s / 30 / 30 s |
| logstash | API `/_node/pipelines` vrací všech 6 pipeline | 10 s / 5 s / 30 / 40 s |
| kibana | `/api/status` s přihlášením vrací `"level":"available"` | 10 s / 5 s / 30 / 60 s |

`es-setup` navíc aktivně čeká na `_cluster/health` (smyčka nad podmínkou, ne pevný
`sleep`). Logstash i Kibana startují až po `es-setup`, protože bez hesla `kibana_system`
a uživatele Logstashe by se nepřihlásily.

### 4.7 Inicializační skripty a idempotence

| Skript | Co dělá | Idempotence |
|---|---|---|
| `elk/setup/setup.sh` (es-setup) | nastaví 2 hesla, roli a uživatele | `POST _password`, `PUT role/user` na stejné hodnoty lze opakovat |
| Logstash pipeline | import 6 CSV | sincedb (soubor se po restartu nečte znovu) + deterministické `_id` (případné opakované čtení dokument přepíše) |
| `manage_template` | instalace 3 šablon | `template_overwrite` přepíše stejnou šablonu |
| `elk/setup/kibana-setup.sh` (kibana-setup) | import 13 uložených objektů (3 data views, 9 vizualizací Lens, dashboard) | `_import?overwrite=true` – objekty mají pevná ID |

Ověřeno: opakované `docker compose up -d` i restart Logstashe ponechá 325 696 dokumentů.

## 5. Rozložení dat v indexech

Po importu (čisté spuštění):

```
GET _cat/indices/flights,airports,airlines?v&s=index
health status index    uuid                   pri rep docs.count docs.deleted store.size pri.store.size dataset.size
yellow open   airlines fFsKctmOQPeEiGqayFQSvg   1   1      73824            0     10.2mb         10.2mb       10.2mb
yellow open   airports gdZ8BnxLSbuV7Rhxt2am5Q   1   1     134754            0     23.4mb         23.4mb       23.4mb
yellow open   flights  018cW4bJR66uBzg7TPJW_Q   1   1     117118            0     41.9mb         41.9mb       41.9mb

GET _cat/shards/flights,airports,airlines?v&s=index
index    shard prirep state        docs  store dataset ip         node
airlines 0     p      STARTED     73824 10.2mb  10.2mb 172.26.0.2 es01
airlines 0     r      UNASSIGNED
airports 0     p      STARTED    134754 23.4mb  23.4mb 172.26.0.2 es01
airports 0     r      UNASSIGNED
flights  0     p      STARTED    117118 41.9mb  41.9mb 172.26.0.2 es01
flights  0     r      UNASSIGNED

GET _cat/allocation?v
shards shards.undesired write_load.forecast disk.indices.forecast disk.indices disk.used disk.avail disk.total disk.percent host       ip         node       node.role
    56                0                 0.0                79.8mb       79.8mb   240.5gb      1.6tb      1.8tb           12 172.26.0.2 172.26.0.2 es01       cdfhilmrstw
     3                                                                                                                                            UNASSIGNED
```

Interpretace:

- **`_cat/indices`:**
  - 3 indexy s 1 primárním shardem (`pri 1`) a nastavenou 1 replikou (`rep 1`);
  - počty dokumentů odpovídají součtu souborů kolekce (53 975 + 63 143 = 117 118 atd.);
  - `docs.deleted 0`: opakované spuštění nic nepřepsalo ani nezdvojilo;
  - `store.size` = `pri.store.size`, protože repliky neexistují.
- **`_cat/shards`:** každý primární shard (`p`) je `STARTED` na jediném uzlu `es01`;
  každá replika (`r`) je **`UNASSIGNED`**. Elasticsearch nikdy nedá repliku na stejný
  uzel jako primární shard, protože by při výpadku uzlu nic nechránila. Potvrzuje to
  `GET _cluster/allocation/explain` (rozhodovací pravidlo `same_shard`: *a copy of this
  shard is already allocated to this node*).
- **`_cat/allocation`:**
  - uzel `es01` nese 56 shardů: 3 naše primární a 53 systémových indexů (Kibana,
    bezpečnost, …), které mají `auto_expand_replicas`, takže replika se na 1 uzlu nevyžaduje;
  - indexy zabírají 79,8 MB, disk je zaplněn z 12 % (pod prahy 85/90/95 %);
  - řádek `UNASSIGNED 3` jsou 3 nepřidělené repliky.
- **Stav clusteru je `yellow`:** všechna data jsou dostupná (všechny primární shardy
  aktivní), ale chybí redundance. **Pro `green`** jsou dvě možnosti: přidat druhý uzel
  (repliky se na něj automaticky přidělí; vyžadovalo by TLS na transportní vrstvě),
  nebo nastavit `number_of_replicas: 0` (`PUT flights/_settings`) a přijmout, že data
  jsou jen v jedné kopii. Zvolili jsme repliku 1 a stav yellow, protože konfigurace
  odpovídá produkčnímu nasazení s více uzly a změnou počtu uzlů se nemusí nic měnit.

## 6. Dotazy

8 dotazů je v [elk/queries/queries.txt](elk/queries/queries.txt) ve formátu konzole
Dev Tools. U každého je zadání, příkaz, výstup, vysvětlení a interpretace.

| # | Index | Otázka | Prvky |
|---|---|---|---|
| 1 | flights | Nejvíce zpožděné odpolední lety z ORD v červenci a jejich příčiny | **bool/filter** (term, range), must_not, **sort**, terms + avg, track_total_hits |
| 2 | flights | Spolehlivost dopravců celkem a po měsících | terms, filter, avg, date_histogram, **bucket_script**, **bucket_sort** (pipeline) |
| 3 | airports | Hledání letiště podle chybně napsaného názvu | **fulltext match s fuzziness**, analyzér asciifolding, **wildcard**, filter, sort podle _score |
| 4 | flights | Rozložení zpoždění a vývoj během dne | **range** agregace, histogram, **percentiles** |
| 5 | flights | Dny s nejvíce storny v lednu | date_histogram, **cumulative_sum**, **derivative**, **bucket_selector** |
| 6 | airlines | Největší letecké uzly podle počtu destinací | **cardinality**, řazení podle sub-agregace, terms nad polem, bucket_script |
| 7 | flights | **ES\|QL**: spolehlivost dopravců – srovnání s Q2 | `WHERE`, `EVAL`, `CASE`, `STATS … BY`, `SORT`, `KEEP` |
| 8 | flights + airports | **ES\|QL LOOKUP JOIN**: nejhorší letiště a jejich údaje | `STATS … BY`, `WHERE` po STATS, `LOOKUP JOIN` |

## 7. Vizualizace

Dashboard **„Letecká doprava USA – zpoždění a storna (leden a červenec 2025)“** má
9 vizualizací Lens, každou jiného typu. Při startu se importuje automaticky
(`results/dashboard.ndjson`).

![Dashboard](results/img/dashboard.png)

| # | Typ | Kategorie dle zadání | Název |
|---|---|---|---|
| 1 | Metric | ostatní | Lety a průměrné zpoždění příletu podle měsíce |
| 2 | Donut (koláč) | graf | Důvody zrušení letů |
| 3 | Tag cloud | ostatní | Nejčastější typy letadel na linkách |
| 4 | **Heatmap** | heatmapa (kategorie × kategorie × metrika) | Průměrné zpoždění příletu: dopravce × časové okno odletu |
| 5 | Bar (100 % stacked, horizontální) | graf | Stav letů podle dopravce (podíl) |
| 6 | Line | graf | Zpoždění odletu podle hodiny plánovaného odletu |
| 7 | Area (stacked) | graf | Minuty zpoždění podle příčiny během dne |
| 8 | Table | ostatní | Nejvytíženější trasy |
| 9 | Treemap | graf | Letiště s pravidelnou dopravou podle kontinentu a typu |

Všechny vizualizace jsou vytvořené v editoru **Lens**, legacy editory se nepoužívají.
Popis každé vizualizace (co znázorňuje, jak ji číst, jak vznikla, jak se pracovalo
s daty) je v [results/README.md](results/README.md), postup tvorby a exportu v
[results/HOWTO.md](results/HOWTO.md).

## 8. Závěr

Řešení se spustí jedním příkazem. Za ~80 s nastaví zabezpečení, nainstaluje 3
composable šablony, naimportuje 6 souborů (325 696 dokumentů) přes 6 pipeline
Logstashe a naimportuje dashboard. Opakované spuštění nic nezdvojí.

Z dat vyplývá:

- léto je pro spolehlivost letů výrazně horší než zima: průměrné zpoždění příletu
  17,4 min v červenci proti 3,5 min v lednu;
- zpoždění se během dne řetězí: večerní odlety v červenci mají průměrné zpoždění 41 min,
  ranní 6 min;
- hlavní příčinou je zpožděné letadlo z předchozího letu (39 % minut zpoždění);
- rušení letů způsobuje hlavně počasí (76 %) a soustřeďuje se do několika zimních dnů.

Mezi dopravci jsou rozdíly až 13 procentních bodů (Hawaiian 81,6 % letů včas,
PSA 66,4 %).

Technicky se ukázala hodnota striktního mapování: odhalilo nechtěné pole `@timestamp`
a chybný převod boolean. Režim indexu `lookup` umožnil propojit kolekce přímo v ES|QL.
Pro produkční nasazení by bylo potřeba víc uzlů s TLS (stav green), průběžný import
nových měsíců a převod místních časů na UTC podle časového pásma letiště.

## 9. Prohlášení o použití AI

> **TODO – doplnit a upravit autorkou.** Text níže je návrh podle skutečného průběhu
> práce; musí odpovídat tomu, co jsi s AI opravdu dělala a co jsi opravovala.

- **Nástroj:** Claude Code (Anthropic), model Claude Opus 5.5 (`claude-opus-5-5`),
  CLI v terminálu, listopad 2026.
- **K čemu byl použit:**
  - výběr a stažení datových sad, skript `prepare_data.py`, notebook s analýzou,
  - `docker-compose.yml`, konfigurace ES/Logstash/Kibany, index šablony, pipeline, setup skripty,
  - návrh dotazů a jejich vysvětlení, vytvoření dashboardu (skript `results/build_dashboard.py`),
  - lokální testování (čisté spuštění, idempotence, snímky dashboardu),
  - návrh textu dokumentace.
- **Co bylo potřeba opravit / ověřit:**
  - analýza v notebooku odhalila chyby v datech (posunuté sloupce dopravců, změněný kód
    letiště PBI, nulové rozměry drah) → doplněno čištění v `prepare_data.py`;
  - striktní mapování odmítlo číselníková data kvůli `@timestamp` přidanému Logstashem
    → pole odstraněno v pipeline;
  - csv filtr nepřevedl hodnoty 0/1 na boolean (dráhy se neimportovaly) → převod přes `mutate`;
  - API pro nastavení Kibany není v 9.x dostupné → časové pásmo přes `uiSettings.overrides`;
  - paměťové limity Logstashe a Kibany (1 GB) byly příliš těsné → 1,5 GB;
  - do commitu se omylem dostala surová data (`data/raw`) → opraven `.gitignore`, commit přepsán před odesláním;
  - _(doplnit vlastní opravy, úpravy vizualizací a ověření)_.
- Všechny výstupy dotazů a údaje v dokumentaci pocházejí ze skutečného běhu.
  Za správnost odpovídá autorka.

## 10. Zdroje a nástroje

Abecedně:

- Bureau of Transportation Statistics – Reporting Carrier On-Time Performance (1987–present). https://www.transtats.bts.gov/
- Claude Code (Anthropic), model Claude Opus 5.5 – viz Prohlášení o použití AI.
- Docker Compose – Compose Specification. https://docs.docker.com/reference/compose-file/
- Docker Hub – oficiální obrazy `elasticsearch`, `logstash`, `kibana`. https://hub.docker.com/
- Elastic – Elasticsearch Guide: Aggregations, Query DSL, Index templates, Index modules (index.mode lookup), Security. https://www.elastic.co/docs/
- Elastic – ES|QL reference (STATS, EVAL, LOOKUP JOIN). https://www.elastic.co/docs/reference/query-languages/esql
- Elastic – Kibana Guide: Lens, Dashboards, Saved Objects API. https://www.elastic.co/docs/
- Elastic – Logstash Reference: file input, csv, mutate, ruby, date, translate, fingerprint filters, elasticsearch output. https://www.elastic.co/docs/reference/logstash
- Jupyter Notebook. https://jupyter.org/
- Matplotlib. https://matplotlib.org/
- NumPy. https://numpy.org/
- OpenFlights – Airline and Route data (ODbL). https://openflights.org/data
- OurAirports – open data (public domain). https://ourairports.com/data/
- pandas. https://pandas.pydata.org/
- Playwright – headless prohlížeč pro snímky dashboardu. https://playwright.dev/
- seaborn. https://seaborn.pydata.org/
