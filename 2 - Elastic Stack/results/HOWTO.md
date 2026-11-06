# HOWTO – tvorba vizualizací a export dashboardu

Popis jednotlivých vizualizací a jejich interpretace je v [README.md](README.md).

## Obsah adresáře `results/`

| Soubor | Účel |
|---|---|
| `dashboard.ndjson` | export uložených objektů (3 data views, 9 vizualizací Lens, 1 dashboard) – při startu ho importuje služba `kibana-setup` |
| `build_dashboard.py` | skript, který objekty vytvoří přes API Kibany a vyexportuje do `dashboard.ndjson` (reprodukovatelná výchozí podoba) |
| `img/` | snímky dashboardu a jednotlivých vizualizací |

## 1. Data views

Pro každý index jeden data view s pevným ID. Vizualizace na data view odkazují přes ID,
takže import na jiném počítači funguje bez úprav.

| ID | Index | Časové pole |
|---|---|---|
| `dv-flights` | `flights` | `@timestamp` (plánovaný odlet) |
| `dv-airports` | `airports` | – (číselník bez času) |
| `dv-airlines` | `airlines` | – |

V Kibaně: *Stack Management → Data Views → Create data view*, index pattern podle
tabulky, u `flights` zvolit časové pole `@timestamp`.

## 2. Tvorba vizualizací v Lens

Obecný postup:

1. *Dashboards → Letecká doprava USA… → Edit → Add panel → Create visualization*
   (otevře editor Lens).
2. Vlevo zvolit data view, nahoře typ vizualizace.
3. Pole přetáhnout do os nebo skupin. Kliknutím na dimenzi se nastaví funkce
   (*Top values*, *Average*, *Count*…), počet hodnot, řazení a vlastní popisek.
4. U vizualizací nad částí dat zadat filtr do řádku KQL nad grafem (uloží se
   s vizualizací).
5. *Save and return* a umístit panel v dashboardu.

Konkrétní nastavení:

| # | Typ (Lens) | Data view, filtr | Dimenze a metriky |
|---|---|---|---|
| 1 | Metric | flights | Primary metric: Average `arr_delay` (1 des. místo); Secondary metric: Count; Break down by: Top values `month` (2, abecedně) |
| 2 | Donut | flights, `cancelled : true` | Slice by: Top values `cancellation_reason` (4); Metric: Count; Values: percentage |
| 3 | Tag cloud | airlines, `record_type : "route"` | Tags: Top values `equipment` (30); Metric: Count |
| 4 | Heat map | flights | Horizontal axis: Top values `dep_time_blk` (19, abecedně); Vertical axis: Top values `airline_name` (14, podle metriky); Cell value: Average `arr_delay` |
| 5 | Bar horizontal percentage | flights | Vertical axis: Top values `airline_name` (14); Horizontal axis: Count; Breakdown: Top values `status` (4) |
| 6 | Line | flights | Horizontal axis: Top values `dep_hour` (24, abecedně = podle hodnoty); Vertical axis: Average `dep_delay`; Breakdown: Top values `month` |
| 7 | Area stacked | flights | Horizontal axis: Top values `dep_hour` (24); Vertical axis: Sum `carrier_delay`, Sum `late_aircraft_delay`, Sum `nas_delay`, Sum `weather_delay`, Sum `security_delay` (vlastní české popisky) |
| 8 | Table | flights | Rows: Top values `route` (10); Metrics: Count, Average `arr_delay`, Average `distance`, Count s *Filter by* `cancelled : true` (v *Advanced* vypnuto *Treat empty as null*) |
| 9 | Treemap | airports, `record_type : "airport" and scheduled_service : true` | Group by: Top values `continent` (7), Top values `type` (5); Metric: Count |

Všechny vizualizace jsou v editoru Lens. Žádná nepotřebuje legacy editor (TSVB,
Aggregation based), protože odvozená pole (`status`, `dep_hour`, `month`, `route`,
`main_delay_cause`, `airline_name`) připravuje Logstash a v Lens tak stačí běžné funkce.

**Dashboard:**

- rozložení v mřížce o 48 sloupcích: nahoře 3 malé přehledy, pod nimi heatmapa přes
  celou šířku, dále dvojice grafů a treemapa;
- časový rozsah 1. 1. 2025 – 1. 8. 2025 uložen s dashboardem (*Store time with dashboard*);
- titulky panelů jsou názvy vizualizací.

## 3. Reprodukovatelné vytvoření skriptem

Výchozí podobu dashboardu vytvoří skript `build_dashboard.py` (Kibana musí běžet):

```bash
cd "2 - Elastic Stack"
set -a; source .env; set +a
python3 results/build_dashboard.py
```

Skript postupuje takto:

1. založí data views (`POST /api/data_views/data_view`, `override: true`);
2. vytvoří 9 objektů typu `lens` a dashboard s pevnými ID
   (`POST /api/saved_objects/_bulk_create?overwrite=true`). Stav vizualizace (sloupce
   datasource `formBased`, typ a nastavení vizualizace) odpovídá tomu, co Lens ukládá
   při ručním vytvoření;
3. vyexportuje dashboard se všemi závislostmi do `results/dashboard.ndjson`
   (`POST /api/saved_objects/_export`, `includeReferencesDeep: true`).

## 4. Export po ručních úpravách

Po úpravách v Kibaně je potřeba export aktualizovat, aby se změny při startu naimportovaly.

**Přes Kibanu:**

1. *Stack Management → Saved objects*;
2. označit dashboard „Letecká doprava USA…“ → *Export*, zapnout *Include related objects*;
3. stažený soubor uložit jako `results/dashboard.ndjson`.

**Přes API:**

```bash
curl -s -u "elastic:$ELASTIC_PASSWORD" -H 'kbn-xsrf: export' -H 'Content-Type: application/json' \
  -X POST localhost:5601/api/saved_objects/_export \
  -d '{"objects":[{"type":"dashboard","id":"dash-flights"}],"includeReferencesDeep":true,"excludeExportDetails":true}' \
  > results/dashboard.ndjson
```

Import při startu provádí `elk/setup/kibana-setup.sh` přes
`POST /api/saved_objects/_import?overwrite=true`. Objekty se stejným ID se přepíšou,
nic se nezdvojí.

## 5. Snímky

Snímky v `img/` jsou pořízené z běžící Kibany headless prohlížečem (Playwright +
Chromium): přihlášení, otevření dashboardu, snímek celé stránky a každého panelu
(prvek `[data-test-subj="embeddablePanel"]`). Ručně je lze pořídit běžným snímkem obrazovky (export do PNG/PDF přes Reporting
vyžaduje placenou licenci, v licenci basic není).
