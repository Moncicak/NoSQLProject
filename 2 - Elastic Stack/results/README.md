# Vizualizace – dashboard „Letecká doprava USA“

Dashboard **„Letecká doprava USA – zpoždění a storna (leden a červenec 2025)“**
(`results/dashboard.ndjson`, id `dash-flights`) obsahuje 9 vizualizací vytvořených
v editoru **Lens**, každou jiného typu. Při `docker compose up -d` ho automaticky
naimportuje služba `kibana-setup`. Postup tvorby a exportu je v [HOWTO.md](HOWTO.md).

![Dashboard](img/dashboard.png)

| # | Typ | Započtení dle zadání | Index |
|---|---|---|---|
| 1 | Metric | ostatní | flights |
| 2 | Donut | graf | flights |
| 3 | Tag cloud | ostatní | airlines |
| 4 | **Heatmap** | heatmapa (kategorie × kategorie × metrika) | flights |
| 5 | Bar – 100 % stacked, horizontální | graf | flights |
| 6 | Line | graf | flights |
| 7 | Area – stacked | graf | flights |
| 8 | Table | ostatní | flights |
| 9 | Treemap | graf | airports |

Grafů je 5 (zadání požaduje ≥ 4) a heatmapa je navíc. Dashboard má uložený časový
rozsah 1. 1.–1. 8. 2025, který pokrývá oba měsíce. Indexy `airports` a `airlines`
nemají časové pole, takže je časový filtr neovlivňuje.

Časy jsou místní časy letišť (Kibana zobrazuje v UTC, viz README, kapitola 3.4).
Data letů jsou 10% vzorek, absolutní počty jsou tedy desetinou skutečnosti, podíly a
průměry odpovídají celku.

Ve všech vizualizacích se pracuje s poli, která připravila pipeline Logstashe:
`status`, `main_delay_cause`, `dep_hour`, `month`, `route`, `airline_name`,
`cancellation_reason`. Díky tomu stačí běžné agregace Lens bez vzorců a skriptů.

---

## 1. Lety a průměrné zpoždění příletu podle měsíce (Metric)

![Metric](img/1-metric-mesice.png)

- **Co znázorňuje:**
  - dvě dlaždice, leden a červenec 2025;
  - hlavní hodnota je průměrné zpoždění příletu v minutách, vedlejší počet letů ve vzorku.
- **Jak jí rozumím:**
  - v lednu přiletí let v průměru 3,5 min po plánu, v červenci 17,4 min;
  - červenec má o 17 % víc letů (63 143 proti 53 975);
  - léto je pro spolehlivost výrazně horší než zima. Je to dáno vyšším provozem (plnější
    sítě, méně rezerv) a letními bouřkami. Lednová zimní storna se v průměru zpoždění
    neprojeví, protože zrušené lety zpoždění nemají.
- **Jak jsem k ní dospěla:** jako úvodní přehled dashboardu, který ukazuje dva
  srovnávané měsíce a jejich základní rozdíl.
- **Práce s daty:**
  - Lens typ Metric;
  - primary metric `Average(arr_delay)`, secondary metric `Count`;
  - *Break down by* `Top values of month` (2 hodnoty, abecedně);
  - pole `month` dopočítává Logstash z `flight_date`.

## 2. Důvody zrušení letů (Donut)

![Donut](img/2-donut-duvody-zruseni.png)

- **Co znázorňuje:** podíl důvodů zrušení letů za oba měsíce (3 232 zrušených letů ve
  vzorku).
- **Jak jí rozumím:**
  - počasí (weather) způsobilo 75,9 % zrušení, dopravce (carrier, např. technika nebo
    posádka) 13,5 % a řízení letového provozu (national_air_system) 10,6 %;
  - bezpečnostní důvody jsou zanedbatelné (0,03 %);
  - rušení letů tedy dopravce většinou neovlivní.
  - V notebooku je vidět, že NAS výrazně přibývá v létě (40 → 301), počasí dominuje v zimě.
- **Jak jsem k ní dospěla:** BTS rozlišuje 4 důvody zrušení. Jde o části celku, proto
  koláč/donut; čtyři kategorie jsou pro tento typ ideální počet.
- **Práce s daty:**
  - filtr vizualizace (KQL) `cancelled : true`;
  - *Slice by* `Top values of cancellation_reason` (4), metrika `Count`, zobrazení v procentech;
  - textový důvod vznikl v Logstashi filtrem `translate` z kódu A–D.

## 3. Nejčastější typy letadel na linkách (Tag cloud)

![Tag cloud](img/3-tagcloud-letadla.png)

- **Co znázorňuje:**
  - 30 nejčastějších typů letadel (kód IATA) na linkách z OpenFlights (stav 2014);
  - velikost písma odpovídá počtu linek, na kterých se typ používá.
- **Jak jí rozumím:**
  - síti dominují úzkotrupé letouny pro krátké a střední tratě: Airbus A320 (`320`,
    15 514 linek), Boeing 737-800 (`738`, 10 406), A319 (`319`, 7 885), A321 (`321`, 3 677);
  - širokotrupé (`77W` = Boeing 777-300ER, `333` = A330-300) a regionální (`CRJ`, `E90`,
    `AT7` = ATR 72, `DH4` = Dash 8-400) letouny jsou méně časté;
  - starší typy (`M88`, `733`) ukazují, že data jsou z roku 2014.
- **Jak jsem k ní dospěla:** typy letadel jsou krátké kódy s velmi nerovnoměrnou
  četností. Tag cloud rychle ukáže dominantní typy a zároveň představí kolekci `airlines`.
- **Práce s daty:**
  - index `airlines`, filtr `record_type : "route"`;
  - *Tags* `Top values of equipment` (30), metrika `Count`;
  - pole `equipment` je pole hodnot: Logstash rozdělil text „320 738“ (`mutate split`),
    takže linka s více typy se započítá u každého typu.

## 4. Průměrné zpoždění příletu: dopravce × časové okno odletu (Heatmap)

![Heatmap](img/4-heatmap-dopravce-hodina.png)

- **Co znázorňuje:** heatmapa **kategorie × kategorie × metrika**:
  - osa X: hodinový blok plánovaného odletu (`dep_time_blk`, 19 bloků, 0001–0559 … 2300–2359);
  - osa Y: 14 dopravců;
  - barva buňky: průměrné zpoždění příletu v minutách (modrá = dřív nebo včas,
    červená ≥ 48 min).
- **Jak jí rozumím:**
  - **Zleva doprava** barvy přecházejí z modré do bílé a červené. Ranní lety přilétají
    dřív, než je plán, odpolední a večerní mají zpoždění. Zpoždění se během dne
    nabaluje (letadlo letí za den několik letů za sebou).
  - **Odshora dolů** se dopravci liší. Nejhorší buňky mají:
    - Allegiant Air ve 22–23 h (62,5 min) a 21–22 h (55,6 min),
    - PSA Airlines v 19–20 h (46,4 min),
    - Frontier v 18–19 h (41,6 min).

    Nízkonákladoví dopravci s napjatými oběhy letadel mají večer nejmenší rezervu.
  - Krajní buňky (noční bloky, malé dopravce) stojí na menším počtu letů a jsou méně
    spolehlivé.
- **Jak jsem k ní dospěla:**
  - z dotazů Q2 a Q4 vyplynulo, že spolehlivost závisí na dopravci i na hodině;
  - heatmapa ukáže obě dimenze najednou a odhalí kombinace (konkrétní dopravce
    v konkrétní hodině), které by z jednorozměrných grafů vidět nebyly;
  - `dep_time_blk` je kategorie z BTS, ne spojitý čas.
- **Práce s daty:**
  - *Horizontal axis* `Top values of dep_time_blk` (19, abecedně = chronologicky);
  - *Vertical axis* `Top values of airline_name` (14);
  - *Cell value* `Average(arr_delay)`;
  - zrušené lety pole `arr_delay` nemají, do průměru se tedy nezapočítají.

## 5. Stav letů podle dopravce – podíl (Bar, 100 % stacked)

![Bar](img/5-bar-stav-dopravce.png)

- **Co znázorňuje:** pro každého dopravce poměr letů včas (`on_time`), zpožděných
  ≥ 15 min (`delayed`), zrušených (`cancelled`) a odkloněných (`diverted`).
  Dopravci jsou seřazeni podle počtu letů.
- **Jak jí rozumím:**
  - Včas přiletí nejvíc letů u Hawaiian (81,6 %), Delty (75,7 %) a Spirit (75,5 %).
  - Nejhorší jsou PSA Airlines (66,4 %), Frontier (67,4 %) a JetBlue (67,5 %).
  - Regionální dopravci PSA a Republic mají viditelně větší podíl zrušených letů
    (tmavší modrý segment). Notebook uvádí 8,4 % a 7,1 %. Regionální lety se při
    problémech ruší jako první, aby se uvolnila kapacita pro velké hlavní linky.
- **Jak jsem k ní dospěla:** absolutní počty letů se mezi dopravci liší desetinásobně
  (Southwest 22 tis., Hawaiian 1,3 tis.). Srovnání má smysl jen v podílech, proto
  100% skládaný sloupcový graf.
- **Práce s daty:**
  - *Vertical axis* `Top values of airline_name` (14, podle počtu);
  - *Horizontal axis* `Count`;
  - *Breakdown* `Top values of status` (4);
  - typ *Bar horizontal percentage*;
  - pole `status` určuje Logstash (ruby filtr): zrušen → odkloněn → `arr_delay ≥ 15` → včas.

## 6. Zpoždění odletu podle hodiny plánovaného odletu (Line)

![Line](img/6-line-zpozdeni-hodina.png)

- **Co znázorňuje:** průměrné zpoždění odletu v minutách podle hodiny plánovaného
  odletu (0–23, místní čas), dvě čáry – leden a červenec.
- **Jak jí rozumím:**
  - **Červenec:** zpoždění během dne roste téměř lineárně, z 5,6 min v 6 h na 40,9 min
    v 19 h, pak mírně klesá.
  - **Leden:** stejný trend, ale mnohem plošší (3,5 → 12,9 min).
  - Rozdíl mezi měsíci tedy vzniká hlavně odpoledne a večer, kdy se v létě nabaluje
    zpoždění z bouřek a přetížení.
  - Výkyvy mezi 0 a 3 h jsou šum: odletů v té době je ve vzorku jen 106 (leden) a
    178 (červenec), takže jeden velmi zpožděný let změní průměr o desítky minut.
- **Jak jsem k ní dospěla:**
  - hodina dne je uspořádaná veličina a čára dobře ukazuje trend;
  - dvě čáry v jednom grafu přímo srovnají sezóny;
  - navazuje na dotaz Q4 (percentily podle hodin).
- **Práce s daty:**
  - *Horizontal axis* `Top values of dep_hour` (24, řazení podle hodnoty);
  - *Vertical axis* `Average(dep_delay)`;
  - *Breakdown* `Top values of month`;
  - `dep_hour` počítá Logstash z `crs_dep_time` (HHMM → hodina).

## 7. Minuty zpoždění podle příčiny během dne (Area, stacked)

![Area](img/7-area-priciny.png)

- **Co znázorňuje:** součet minut zpoždění příletu podle 5 příčin BTS (dopravce,
  zpožděné letadlo, řízení letového provozu NAS, počasí, bezpečnost) podle hodiny
  plánovaného odletu. Vrstvy jsou naskládané, výška křivky = celkové minuty zpoždění.
- **Jak jí rozumím:**
  - Celkové minuty zpoždění kulminují mezi 17. a 19. hodinou.
  - Ráno tvoří zpoždění hlavně dopravce (spodní vrstva). Od poledne nejrychleji roste
    vrstva **zpožděné letadlo** (`late_aircraft_delay`), za celé období tvoří 39,2 %
    všech minut zpoždění, dopravce 32,0 %, NAS 20,8 %, počasí 7,8 %.
  - Je to přímý důkaz řetězení zpoždění: večerní lety nejsou zpožděné samy o sobě,
    ale proto, že letadlo přiletělo pozdě z předchozího letu.
- **Jak jsem k ní dospěla:**
  - po zjištění z heatmapy a čárového grafu, že zpoždění během dne roste, bylo
    potřeba ukázat proč;
  - skládaný plošný graf ukáže celek i podíl jednotlivých příčin v čase.
- **Práce s daty:**
  - *Horizontal axis* `Top values of dep_hour` (24);
  - 5 metrik `Sum(carrier_delay)`, `Sum(late_aircraft_delay)`, `Sum(nas_delay)`,
    `Sum(weather_delay)`, `Sum(security_delay)`;
  - typ *Area stacked*;
  - pole příčin jsou vyplněná jen u letů zpožděných ≥ 15 min a jejich součet se rovná
    `arr_delay` (ověřeno v notebooku), takže součty jsou konzistentní.

## 8. Nejvytíženější trasy (Table)

![Table](img/8-table-trasy.png)

- **Co znázorňuje:** 10 tras s nejvíce lety ve vzorku. U každé počet letů, průměrné
  zpoždění příletu, vzdálenost v mílích a počet zrušených letů.
- **Jak jí rozumím:**
  - Nejvytíženější je kyvadlová linka **Chicago O'Hare – New York LaGuardia** (204 a 198
    letů); ta má zároveň nejhorší průměrné zpoždění (20,6 a 18,9 min) a nejvíc storen
    (7 a 11). Obě letiště patří mezi nejpřetíženější (srov. Q8: ORD nejdelší pojíždění).
  - Kalifornská linka SFO–LAX (188) má zpoždění 10,9 min; v opačném směru jen 3,0 min.
  - Havajské meziostrovní linky (OGG–HNL, HNL–OGG, LIH–HNL) jsou krátké (~100 mil) a
    spolehlivé (3,9–7,5 min).
  - Jediná dálková linka v top 10 je LAX–JFK (2 475 mil).
- **Jak jsem k ní dospěla:** přesná čísla pro konkrétní trasy se lépe čtou v tabulce
  než v grafu; tabulka doplňuje grafy o detail.
- **Práce s daty:**
  - *Rows* `Top values of route` (10, podle počtu);
  - metriky `Count`, `Average(arr_delay)`, `Average(distance)`;
  - `Count` s filtrem `cancelled : true` (volba *Filter by* u metriky), u které je
    vypnuto „prázdné jako null“, aby se nula zobrazila jako 0;
  - pole `route` („ORD-LGA“) vytvořil Logstash spojením `origin` a `dest`.

## 9. Letiště s pravidelnou dopravou podle kontinentu a typu (Treemap)

![Treemap](img/9-treemap-letiste.png)

- **Co znázorňuje:**
  - počet letišť s pravidelnou dopravou (OurAirports, `scheduled_service = true`);
  - hierarchie kontinent → typ letiště; plocha obdélníku odpovídá počtu.
- **Jak jí rozumím:**
  - Nejvíce letišť s pravidelnou dopravou má Asie (1 313) a Severní Amerika (1 290),
    pak Evropa (600), Oceánie (393), Afrika (388) a Jižní Amerika (352).
    Treemapa zobrazuje 5 nejčastějších typů v každém kontinentu, proto má Asie v grafu
    1 308 a Severní Amerika 1 288 (několik letišť jiného typu se nezobrazí).
  - Struktura se liší:
    - v Severní Americe je mezi nimi poměrně hodně malých letišť (296) i vodních
      základen (80);
    - v Evropě je téměř stejně velkých (253) jako středních (255) letišť;
    - Asie má nejvíc velkých letišť (416).
  - Kontext pro lety v USA: data letů pokrývají jen ~350 letišť jediné země, celosvětově
    jich pravidelnou dopravu má přes 4 300.
- **Jak jsem k ní dospěla:** hierarchická data (část celku ve dvou úrovních) se nejlépe
  ukážou v treemapě; zároveň představuje kolekci `airports`.
- **Práce s daty:**
  - index `airports`, filtr `record_type : "airport" and scheduled_service : true`;
  - *Group by* `Top values of continent` (7) a `Top values of type` (5);
  - metrika `Count`;
  - hodnotu `NA` (Severní Amerika) bylo nutné zachovat jako text, ne jako chybějící
    hodnotu (README, kapitola 2.4).
