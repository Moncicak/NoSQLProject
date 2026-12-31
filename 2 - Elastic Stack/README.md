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

Druhá část se věnuje letecké dopravě v USA. Zajímalo mě, jak často mají lety zpoždění nebo se
ruší, proč k tomu dochází a jestli je v tom rozdíl mezi zimou a létem. Proto pracuji
s lety z ledna a července 2025. Doplňují je údaje o letištích a jejich drahách
a o dopravcích a jejich linkách.

Data do Elasticsearch nahrává Logstash, dotazuji se jazyky Query DSL a ES|QL
a výsledky zobrazuji v Kibaně. Práce popisuje, odkud data jsou a jak jsem je upravila
(kapitola 2), nastavení celého Elastic Stacku (kapitoly 3–5), 8 dotazů (kapitola 6)
a dashboard s 9 vizualizacemi (kapitola 7).

Elasticsearch, Logstash i Kibana jsou ve stejné verzi 9.5.5. Používám oficiální obrazy
z Docker Hubu `elasticsearch:9.5.5`, `logstash:9.5.5` a `kibana:9.5.5`.

Některé věci jsem do práce nezahrnula:

- **Víc uzlů Elasticsearch.** Na tento objem dat stačí jeden. Další by potřeboval víc paměti
  a šifrovanou komunikaci mezi uzly.
- **HTTPS.** Služby komunikují ve vnitřní síti Dockeru a port 9200 slouží jen pro přístup
  z vlastního počítače.
- **Průběžný import.** Data se už nemění, stačí je nahrát jednou.
- **Všechny lety.** Pracuji s 10% vzorkem, důvod je v kapitole 2.4.

## 2. Data

### 2.1 Zdroje a licence

| Kolekce (index) | Soubor | Záznamů | Zdroj | Licence |
|---|---|---|---|---|
| **flights** | `data/flights_2025_01.csv` | 53 975 | US Bureau of Transportation Statistics (BTS) – *Reporting Carrier On-Time Performance (1987–present)*, leden 2025 | Public domain (dílo vlády USA) |
| | `data/flights_2025_07.csv` | 63 143 | BTS, červenec 2025 | Public domain |
| **airports** | `data/airports.csv` | 86 343 | OurAirports (David Megginson) | Public domain (The Unlicense) |
| | `data/runways.csv` | 48 411 | OurAirports | Public domain |
| **airlines** | `data/airlines.csv` | 6 161 | OpenFlights | Open Database License (ODbL) 1.0 |
| | `data/routes.csv` | 67 663 | OpenFlights (stav 2014) | ODbL 1.0 |

Dohromady jde o 3 kolekce po 2 souborech.

### 2.2 Co lze z dat zjistit

Z dat se dá vyčíst, jak spolehliví jsou jednotliví dopravci, letiště a časy odletu a jak se liší
zima a léto. U zpoždění je uvedeno 5 možných příčin a u zrušených letů 4 důvody. Je vidět
i to, jak se zpoždění během dne přenáší z jednoho letu na další. Data o letištích
obsahují polohu a parametry drah. Linky ukazují, odkud se dalo létat do nejvíce míst,
ale jen podle stavu z roku 2014.

Kolekce se dají propojit přes kódy letišť a dopravců. V notebooku jsem ověřila, kolik
záznamů má v druhé kolekci protějšek:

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

Data připravuje skript [`data/prepare_data.py`](data/prepare_data.py). Stáhne je z pevně
daných adres, tedy z konkrétních commitů repozitářů OurAirports a OpenFlights
a z konkrétních měsíčních archivů BTS. Zkontroluje je pomocí SHA-256 a vytvoří 6 souborů CSV,
každý pod 10 MB. Hotové soubory jsou v repozitáři, skript se proto při startu nespouští
a slouží jen k tomu, aby šla příprava zopakovat.

1. **Výběr sloupců.** Ze 109 sloupců BTS jsem nechala 34 a sjednotila jejich názvy do
   snake_case. U OurAirports jsem vynechala odkazy a klíčová slova. OpenFlights používá
   soubory `.dat` bez hlavičky, kde `\N` znamená chybějící hodnotu, a ty se převádějí na
   běžné CSV.
2. **Vzorek letů.** Za oba měsíce je letů 1,17 milionu. Samotný červenec by i po výběru
   sloupců měl 110 MB a na GitHub se vejde nejvýš 100 MB. Z každého měsíce proto beru náhodných
   10 % s pevným seedem 42. Poměry mezi dopravci, letišti a časy zůstaly zachované
   a import trvá jen desítky sekund.
3. **Čištění.** Při kontrole se našlo několik chyb:
   - tři dopravci měli v OpenFlights zastaralé jméno, podle BTS je teď MQ Envoy Air, OH PSA
     Airlines a YX Republic Airways;
   - 72 dopravců mělo posunuté sloupce, protože čárka v názvu (např. „Alaska Airlines, Inc.“)
     rozdělila jméno na dvě pole;
   - letiště KPBI má v OurAirports už nový kód `DJT`, v roce 2025 ale platil `PBI`, který je
     i v datech o letech;
   - nulové a záporné rozměry drah jsem nahradila prázdnou hodnotou;
   - pole `active` obsahuje už jen Y nebo N;
   - povrch dráhy byl zapsaný různě (ASP, ASPH, Asphalt, CON, TURF…), proto přibylo pole
     `surface_category` s jednotnými názvy.
4. **Úpravy v Logstashi.** Ten převádí typy, skládá polohu letiště a čas odletu a doplňuje stav
   letu, hlavní příčinu zpoždění, trasu a jméno dopravce (kapitola 3.4).

Pozor je potřeba dát na hodnotu `NA`. V těchto datech znamená Severní Ameriku nebo Namibii,
ne chybějící údaj, a musí zůstat jako text.

### 2.5 Analýza v Pythonu

Analýza je i s výstupy v notebooku [`data/analyza_dat.ipynb`](data/analyza_dat.ipynb),
verze knihoven v [`data/requirements.txt`](data/requirements.txt). U každého souboru
jsou počty a typy sloupců, chybějící hodnoty, statistiky, četnosti a grafy. Hlavní
zjištění:

- **Chybějící hodnoty** nejsou chyba. Časy a zpoždění nemá 3 232 zrušených a 411
  odkloněných letů. Příčina zpoždění se uvádí až od 15 minut, takže chybí u 81,7 % letů
  v lednu a 71,8 % v červenci. Kód IATA má jen 10,5 % letišť, protože ho
  dostávají hlavně ta s obchodní dopravou.
- **Zpoždění** aspoň 15 minut mělo v červenci 29,1 % letů, v lednu 19,0 %. Během dne se to
  zhoršuje, z 8,2 % odletů v 5 hodin ráno na 37,8 % v 19 hodin. Nejhůř vychází Frontier (30,3 %)
  a JetBlue (30,1 %), nejlépe Hawaiian (17,1 %).
- **Rušení** má nejčastěji na svědomí počasí, 1 396 letů v lednu a 1 058 v červenci.
  V červenci ale výrazně přibylo letů zrušených kvůli řízení provozu, ze 40 na 301.
- **Dráhy** mají nejčastěji travnatý (16 498) nebo asfaltový povrch (15 777). Mezi
  zeměmi jsou velké rozdíly, v Rusku je 65,7 % drah betonových a v Argentině 66,8 %
  travnatých.
- **Linky** z roku 2014 se s trasami z roku 2025 shodují jen z 39,5 %. Beru je proto jako
  historické srovnání, ne jako platný seznam.

Několik nedostatků v datech zůstalo. Jednopísmenné kódy povrchu, hlavně z Austrálie, spadají
do kategorie `other`. U 373 linek je místo kódu IATA kód ICAO. Dva dopravci se dvěma
čárkami v názvu mají sloupce pořád částečně posunuté, v datech o letech se ale nevyskytují.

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

Logstash si svůj stav (sincedb) ukládá do volume `logstash-data`, ne do složky v projektu.
Složka by totiž přežila i `docker compose down -v`. Logstash by si pak myslel, že soubory
už načetl, a do prázdných indexů by nic nenahrál.

### 3.2 Indexy: 1 kolekce = 1 index

| Index | Soubory (pipeline) | Dokumentů | Rozlišení typu záznamu |
|---|---|---|---|
| `flights` | flights-2025-01, flights-2025-07 | 117 118 | (jeden typ) |
| `airports` | airports, runways | 134 754 | `record_type`: airport / runway |
| `airlines` | airlines, routes | 73 824 | `record_type`: airline / route |

Každý index má vlastní composable šablonu (`elk/logstash/template/*.json`) s poli
`index_patterns`, `priority`, `template.settings` a `template.mappings`. Používají ji obě
pipeline dané kolekce.

Společné nastavení šablon:

- `number_of_shards: 1`. Indexy mají 10–42 MB, přitom doporučená velikost jednoho shardu je
  10–50 GB. Víc shardů by jen zabíralo paměť a dotazy by se zbytečně dělily. S jedním
  shardem jsou navíc agregace `terms` přesné.
- `number_of_replicas: 1`. Nastavení počítá s druhým uzlem, na kterém by kopie chránila
  data při výpadku. S jedním uzlem zůstávají repliky nepřidělené a cluster je ve stavu
  yellow (kapitola 5).
- `refresh_interval: 5s`. Výchozí je 1 s. Delší interval zrychlí import a u dat, která se
  nemění, ničemu nevadí.
- `dynamic: strict`. Dokument s polem, které v šabloně není, se odmítne. Díky tomu se při
  vývoji ukázalo, že Logstash přidává `@timestamp` i k letištím a dopravcům (kapitola 3.4).

Index `airports` má navíc `index.mode: lookup`, aby se dal v ES|QL připojit přes
`LOOKUP JOIN` (Q8). V tomto režimu musí mít právě jeden primární shard. Počet replik v jeho
šabloně není, platí tedy výchozí 1.

Indexy `airports` a `airlines` používají pro názvy vlastní analyzér `name_folding`, který
převádí text na malá písmena a odstraňuje diakritiku. „São Paulo“ se uloží jako „sao paulo“
a najde se i bez háčků a čárek (Q3).

### 3.3 Mapování polí

Kódy a kategorie (`airline`, `origin`, `status`, `iata_code`, `type`…) jsou typu `keyword`,
protože se podle nich přesně filtruje, řadí a agreguje. Názvy a města jsou `text` s podpolem
`keyword`: v textu se vyhledává, podpole slouží k agregacím. U názvů letišť a dopravců se do
podpole neukládají hodnoty delší než 256 znaků (`ignore_above`).

U čísel jsem vybírala nejmenší typ, do kterého se hodnoty vejdou:

- `byte`: den v týdnu, hodina, počet mezipřistání;
- `short`: časy ve tvaru HHMM a minuty letu;
- `integer`: zpoždění (až 2 203 min, může být i záporné), vzdálenost, rozměry drah;
- `long`: id z OurAirports;
- `float`: kurz dráhy.

Příznaky jako `cancelled`, `diverted`, `dep_delayed_15`, `lighted` nebo `active` jsou
`boolean`, Logstash je převádí z 0/1, Y/N a yes/no. Typ `date` mají `@timestamp`
(plánovaný odlet) a `flight_date` ve formátu `yyyy-MM-dd`. Poloha letiště `location` je
`geo_point` složený z `latitude_deg` a `longitude_deg`.

Index `flights` má 42 polí:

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

Index `airports`:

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

Index `airlines`:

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

Každý soubor má svou pipeline v `elk/logstash/pipeline/` a všechny jsou zapsané
v `elk/logstash/config/pipelines.yml`. Běží souběžně a dat je málo, proto každé stačí
jeden worker (`pipeline.workers: 1`). Dávka je nastavená na 1 000 událostí, aby se do
Elasticsearch posílalo méně větších požadavků. Na začátku každého souboru `.conf` je
komentář s popisem vstupních řádků a sloupců.

Vstup čte plugin `file`:

- `mode => "read"` přečte soubor jednou od začátku do konce. Výchozí režim čeká na nové
  řádky, což se hodí pro logy.
- `sincedb_path` ukazuje do volume `logstash-data`. Logstash si tam pamatuje, co už
  přečetl, a po restartu nezačíná znovu.
- `file_completed_action => "log"` jen zapíše, že je soubor hotový. Ve výchozím nastavení by
  ho Logstash smazal, a data jsou připojená pouze pro čtení.

Použité filtry:

| Filtr | Použití |
|---|---|
| `csv` | parsování řádku podle `columns`; `skip_header` přeskočí hlavičku, `skip_empty_columns` vynechá prázdná pole (v dokumentu nebude pole místo prázdného řetězce); `convert` převede čísla |
| `mutate` | `convert` boolean (0/1, Y/N, yes/no – csv filtr umí jen true/false), `rename`, `add_field` (`route`, `location` „lat,lon“, `record_type`), `split` (typy letadel na pole), `remove_field` |
| `ruby` (flights) | z HHMM spočítá hodinu odletu a řetězec plánovaného odletu (2400 = půlnoc), `month`, `status` a `main_delay_cause` (příčina s nejvíce minutami) |
| `date` (flights) | `@timestamp` = plánovaný odlet, `timezone => "UTC"` (viz níže) |
| `translate` (flights) | kód zrušení → důvod; kód dopravce → jméno (14 dopravců) |
| `fingerprint` (routes) | SHA1 z obsahu linky jako `_id` (linka nemá vlastní identifikátor) |

BTS uvádí časy v místním čase letiště a časové pásmo nepřidává. Ukládám je beze změny jako
UTC a stejně je nastavené i zobrazení v Kibaně (`uiSettings.overrides.dateFormat:tz`
v `kibana.yml`). Grafy tak ukazují hodinu, kdy se na letišti opravdu odlétalo. Pro
převod na skutečné UTC by bylo potřeba znát pásmo každého letiště a hodiny v grafech by se
posunuly.

Logstash přidává ke každému záznamu `@timestamp` s časem importu. U letišť, drah, dopravců
a linek nemá smysl a šablona by takový dokument odmítla, proto ho pipeline odstraňuje.

Výstup do Elasticsearch:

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

Zabezpečení je zapnuté (`xpack.security.enabled: true`) a bez přihlášení vrací
Elasticsearch chybu `401`. Hesla jsou jen v souboru `.env`.

Uživatele `elastic` založí Elasticsearch při prvním startu s heslem z `ELASTIC_PASSWORD`.
Zbytek nastaví jednorázová služba `es-setup` (`elk/setup/setup.sh`). Potvrdí heslo
uživatele `elastic`, nastaví heslo uživateli `kibana_system`, pod kterým se přihlašuje
Kibana, a vytvoří roli `logstash_writer`:

```json
{ "cluster": ["monitor", "manage_index_templates"],
  "indices": [{ "names": ["flights","airports","airlines"],
                "privileges": ["create_index","index","view_index_metadata"] }] }
```

Logstash má vlastní účet `${LOGSTASH_WRITER_USER}` s touto rolí. Smí jen vytvořit tři dané
indexy a zapisovat do nich. Číst ani mazat data nemůže a do jiného indexu nezapíše, postup
ověření je v HOWTO. Oprávnění `manage_index_templates` potřebuje k nahrání šablon
a `monitor` ke zjištění verze clusteru při startu.

Nastavení `action.auto_create_index: "flights,airports,airlines,.*"` brání tomu, aby
překlep v názvu založil nový index. Kibana šifruje uložené objekty klíčem z `.env`
(`xpack.encryptedSavedObjects.encryptionKey`).

TLS nepoužívám, protože Elasticsearch běží na jediném uzlu a s žádným dalším nekomunikuje.
S dalšími uzly by bylo nutné a `es-setup` by musel vytvořit certifikáty nástrojem
`elasticsearch-certutil`.

### 3.6 Paměť

| Služba | Halda JVM | Limit kontejneru | Naměřeno | Zdůvodnění |
|---|---|---|---|---|
| elasticsearch | `ES_HEAP=1g` (`-Xms1g -Xmx1g`) | 2 GB | ~1,7 GB | Halda ≤ 50 % paměti kontejneru, zbytek pro Lucene a souborovou cache; ~80 MB indexů se vejde do paměti. Xms = Xmx, aby se halda za běhu nezvětšovala. |
| logstash | `LS_HEAP=512m` | 1,5 GB | 1,3–1,5 GB (bez OOM) | 6 malých pipeline s dávkou 1 000 událostí se vejde do 512 MB haldy. Zbytek tvoří JRuby, metaspace a buffery mimo haldu. S limitem 1 GB Logstash opakovaně narážel na hranici (`memory.events max`), proto 1,5 GB. |
| kibana | (Node.js) | 1,5 GB | ~1,3 GB | Kibana 9 při startu vytváří systémové indexy a pluginy. S 1 GB byla těsně u limitu. |

Limity dávají dohromady 5 GB a skutečná spotřeba je asi 4,3 GB, takže řešení běží i na
počítači s 16 GB RAM. S první částí by součet limitů byl 18 GB, i když obě dohromady
využijí asi 8 GB. Na počítači s 16 GB je proto lepší spouštět je po jedné.

## 4. Popis docker-compose.yml

Soubor je napsaný podle Compose Specification a projekt se jmenuje `elk-flights`. Heslo
`ELASTIC_PASSWORD` sdílejí služby přes kotvu `x-es-env`.

### 4.1 Služby

| Služba | Obraz | Účel |
|---|---|---|
| `elasticsearch` | `elasticsearch:${STACK_VERSION}` (9.5.5) | úložiště a vyhledávání, 1 uzel |
| `es-setup` | `elasticsearch:9.5.5` | jednorázově: hesla, role a uživatel Logstashe (`elk/setup/setup.sh`) |
| `logstash` | `logstash:9.5.5` | import 6 CSV přes 6 pipeline |
| `kibana` | `kibana:9.5.5` | vizualizace, Dev Tools |
| `kibana-setup` | `kibana:9.5.5` | jednorázově: import dashboardu z `results/dashboard.ndjson` (`elk/setup/kibana-setup.sh`) |

Všechny obrazy jsou oficiální. Jednorázové služby používají stejné obrazy jako
Elasticsearch a Kibana, protože v nich už je `curl` i `bash`. Nic dalšího se tak nestahuje.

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

Služby jsou v jedné síti typu bridge s názvem `elk` a oslovují se jménem, například
`http://elasticsearch:9200` a `http://kibana:5601`.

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

Logstash a Kibana čekají na dokončení `es-setup`, protože bez hesel a uživatelů by se
nepřihlásily. Samotný `es-setup` opakovaně zjišťuje stav přes `_cluster/health`
a pokračuje, až je Elasticsearch připravený. Pevně daná čekání v řešení nejsou.

### 4.7 Inicializační skripty a idempotence

| Skript | Co dělá | Idempotence |
|---|---|---|
| `elk/setup/setup.sh` (es-setup) | nastaví 2 hesla, roli a uživatele | `POST _password`, `PUT role/user` na stejné hodnoty lze opakovat |
| Logstash pipeline | import 6 CSV | sincedb (soubor se po restartu nečte znovu) + deterministické `_id` (případné opakované čtení dokument přepíše) |
| `manage_template` | instalace 3 šablon | `template_overwrite` přepíše stejnou šablonu |
| `elk/setup/kibana-setup.sh` (kibana-setup) | import 13 uložených objektů (3 data views, 9 vizualizací Lens, dashboard) | `_import?overwrite=true` – objekty mají pevná ID |

Po opakovaném `docker compose up -d` i po restartu Logstashe zůstalo v indexech 325 696
dokumentů.

## 5. Rozložení dat v indexech

Stav po importu na čistém prostředí:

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

Všechny tři indexy mají jeden primární shard a nastavenou jednu repliku. Počty dokumentů
odpovídají součtu řádků v souborech, u letů například 53 975 + 63 143 = 117 118. Hodnota
`docs.deleted 0` znamená, že se nic nenahrálo dvakrát. Velikosti `store.size`
a `pri.store.size` jsou stejné, protože repliky zatím nikde neleží.

Primární shardy běží na jediném uzlu `es01`, repliky jsou `UNASSIGNED`. Elasticsearch totiž
nikdy nedá kopii na stejný uzel jako originál, při výpadku by k ničemu nebyla.
Potvrzuje to i `GET _cluster/allocation/explain`, kde je jako důvod pravidlo `same_shard`
(*a copy of this shard is already allocated to this node*).

Na uzlu je celkem 56 shardů. Tři jsou moje, zbylých 53 patří systémovým indexům, které mají
`auto_expand_replicas`, a na jednom uzlu proto repliku nechtějí. Indexy zabírají 79,8 MB
a disk je plný z 12 %, tedy hluboko pod hranicemi 85, 90 a 95 %. Tři nepřidělené repliky jsou
v posledním řádku výpisu.

Cluster je kvůli nim ve stavu `yellow`: data jsou dostupná, jen nemají zálohu. Do `green` by se
dostal přidáním druhého uzlu, kterému by se repliky samy přidělily, ale mezi uzly by pak
muselo být TLS. Druhá možnost je nastavit `number_of_replicas: 0` a smířit se
s jedinou kopií. Repliku jsem nechala nastavenou, protože při rozšíření o další uzel už se
v konfiguraci indexů nebude muset nic měnit.

## 6. Dotazy

Všech 8 dotazů je v souboru [elk/queries/queries.txt](elk/queries/queries.txt) a dají se
vložit přímo do konzole Dev Tools. U každého je zadání, příkaz, výstup, vysvětlení
a interpretace.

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

Dashboard „Letecká doprava USA – zpoždění a storna (leden a červenec 2025)“ obsahuje
9 vizualizací a každá je jiného typu. Uložený je v `results/dashboard.ndjson` a při startu
se nahraje sám.

![Dashboard](results/img/dashboard.png)

| # | Typ | Druh | Název |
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

Všechny jsou typu Lens, starší editory jsem nepotřebovala. Co která ukazuje a jak ji číst, popisuje
[results/README.md](results/README.md). Postup vytvoření a exportu je
v [results/HOWTO.md](results/HOWTO.md).

## 8. Závěr

Celé řešení se spustí jedním příkazem. Asi za 80 s je nastavené zabezpečení, nahraných
6 souborů s 325 696 dokumenty a v Kibaně připravený dashboard. Opakované spuštění data
nezdvojí.

V červenci se létalo výrazně hůř než v lednu, průměrné zpoždění příletu bylo 17,4 minuty
proti 3,5. Během dne se zpoždění nabaluje: ranní červencové odlety měly průměrně 6 minut,
večerní 41. Nejvíc minut (39 %) má na svědomí letadlo, které přiletělo pozdě už
z předchozího letu. Lety se ruší hlavně kvůli počasí (76 %) a zrušené lety se soustředí do
několika zimních dnů. Mezi dopravci je velký rozdíl, Hawaiian měl včas
81,6 % letů, PSA jen 66,4 %.

Z technických věcí se nejvíc osvědčilo přísné mapování. Odhalilo pole `@timestamp`, které
v datech nemělo být, i špatný převod hodnot 0/1 na boolean. Zajímavý byl také
`LOOKUP JOIN` v ES|QL, protože umožní spojit dvě kolekce přímo v dotazu.

Výsledky mají svá omezení. Vycházejí ze dvou měsíců a z desetiny letů a data o linkách jsou
z roku 2014. V provozu by bylo potřeba přidat další uzly s TLS, nahrávat nové měsíce
průběžně a převádět časy podle pásma letiště. S daty za celý rok by šlo sledovat i sezónní
vývoj.

## 9. Prohlášení o použití AI
- **Nástroj:** Claude Code (Anthropic), modely Claude Opus 5.5 (`claude-opus-5-5`)
  a Claude Opus 5.6 (`claude-opus-5-6`), CLI v terminálu.
- **K čemu byl použit:**
  - výběr a stažení datových sad, skript `prepare_data.py`, notebook s analýzou,
  - `docker-compose.yml`, konfigurace ES/Logstash/Kibany, index šablony, pipeline, setup skripty,
  - návrh dotazů a jejich vysvětlení, vytvoření dashboardu (skript `results/build_dashboard.py`),
  - lokální testování (čisté spuštění, idempotence, snímky dashboardu),
  - návrh textu dokumentace,
- **Co bylo potřeba opravit / ověřit:**
  - analýza v notebooku odhalila chyby v datech (posunuté sloupce dopravců, změněný kód
    letiště PBI, nulové rozměry drah) → doplněno čištění v `prepare_data.py`;
  - striktní mapování odmítlo číselníková data kvůli `@timestamp` přidanému Logstashem
    → pole odstraněno v pipeline;
  - csv filtr nepřevedl hodnoty 0/1 na boolean (dráhy se neimportovaly) → převod přes `mutate`;
  - API pro nastavení Kibany není v 9.x dostupné → časové pásmo přes `uiSettings.overrides`;
  - paměťové limity Logstashe a Kibany (1 GB) byly příliš těsné → 1,5 GB;
  - do commitu se omylem dostala surová data (`data/raw`) → opraven `.gitignore`, commit přepsán před odesláním;
- Všechny výstupy dotazů a údaje v dokumentaci pocházejí ze skutečného běhu.
  Za správnost odpovídá autorka.

## 10. Zdroje a nástroje

Abecedně:

- Bureau of Transportation Statistics – Reporting Carrier On-Time Performance (1987–present). https://www.transtats.bts.gov/
- Claude Code (Anthropic), modely Claude Opus 5.5 a 5.6 – viz Prohlášení o použití AI.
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
