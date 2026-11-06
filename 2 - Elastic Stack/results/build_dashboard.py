#!/usr/bin/env python3
"""
Vytvoří v běžící Kibaně data views, 9 vizualizací Lens a dashboard „Letecká doprava USA“
přes Saved Objects API a vyexportuje je do results/dashboard.ndjson (ten se při startu
importuje službou kibana-setup).

Použití (z adresáře "2 - Elastic Stack", Kibana musí běžet):
    set -a; . ./.env; set +a; python3 results/build_dashboard.py

Skript slouží k reprodukovatelnému vytvoření výchozí podoby dashboardu; finální úpravy
lze udělat v Kibaně a dashboard znovu vyexportovat (viz results/HOWTO.md).
"""
import base64
import json
import os
import urllib.request
from pathlib import Path

KB = os.environ.get("KIBANA_URL", "http://localhost:5601")
AUTH = "Basic " + base64.b64encode(f"elastic:{os.environ['ELASTIC_PASSWORD']}".encode()).decode()
OUT = Path(__file__).resolve().parent / "dashboard.ndjson"


def api(method, path, body=None, raw=False):
    req = urllib.request.Request(KB + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": AUTH, "kbn-xsrf": "build",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        data = r.read().decode()
    return data if raw else json.loads(data)


# ---------------------------------------------------------------- data views
DATA_VIEWS = [
    {"id": "dv-flights", "title": "flights", "name": "Lety (flights)", "timeFieldName": "@timestamp"},
    {"id": "dv-airports", "title": "airports", "name": "Letiště a dráhy (airports)"},
    {"id": "dv-airlines", "title": "airlines", "name": "Dopravci a linky (airlines)"},
]

# ---------------------------------------------------------------- pomocníci pro sloupce Lens
def terms(label, field, size, order_col=None, alphabetical=False, dtype="string"):
    order = {"type": "alphabetical", "fallback": False} if alphabetical else {"type": "column", "columnId": order_col}
    return {"label": label, "customLabel": True, "dataType": dtype, "operationType": "terms",
            "scale": "ordinal", "sourceField": field, "isBucketed": True,
            "params": {"size": size, "orderBy": order, "orderDirection": "asc" if alphabetical else "desc",
                       "otherBucket": False, "missingBucket": False, "parentFormat": {"id": "terms"},
                       "include": [], "exclude": [], "includeIsRegex": False, "excludeIsRegex": False}}


def count(label, kql=None, empty_as_null=True):
    c = {"label": label, "customLabel": True, "dataType": "number", "operationType": "count",
         "isBucketed": False, "scale": "ratio", "sourceField": "___records___",
         "params": {"emptyAsNull": empty_as_null}}
    if kql:
        c["filter"] = {"query": kql, "language": "kuery"}
    return c


def metric(op, label, field, decimals=1):
    return {"label": label, "customLabel": True, "dataType": "number", "operationType": op,
            "isBucketed": False, "scale": "ratio", "sourceField": field,
            "params": {"emptyAsNull": True, "format": {"id": "number", "params": {"decimals": decimals}}}}


def lens(vid, title, description, vis_type, dv, columns, order, visualization, kql=""):
    layer = "layer1"
    return {
        "type": "lens", "id": vid,
        "attributes": {
            "title": title, "description": description, "visualizationType": vis_type,
            "state": {
                "datasourceStates": {"formBased": {"layers": {layer: {
                    "columns": columns, "columnOrder": order, "incompleteColumns": {}, "sampling": 1}}}},
                "visualization": visualization,
                "query": {"query": kql, "language": "kuery"},
                "filters": [], "internalReferences": [], "adHocDataViews": {},
            },
        },
        "references": [{"type": "index-pattern", "id": dv, "name": f"indexpattern-datasource-layer-{layer}"}],
    }


def xy(series_type, x, ys, split=None, extra=None):
    v = {"legend": {"isVisible": True, "position": "right"}, "valueLabels": "hide",
         "preferredSeriesType": series_type, "fittingFunction": "Linear",
         "axisTitlesVisibilitySettings": {"x": True, "yLeft": True, "yRight": True},
         "layers": [{"layerId": "layer1", "layerType": "data", "seriesType": series_type,
                     "xAccessor": x, "accessors": ys, "position": "top", "showGridlines": False}]}
    if split:
        v["layers"][0]["splitAccessor"] = split
    if extra:
        v.update(extra)
    return v


L = []  # vizualizace

# 1) Metric – počet letů a průměrné zpoždění příletu po měsících
L.append(lens("vis-metric-months", "Lety a průměrné zpoždění příletu podle měsíce",
              "Počet letů ve vzorku a průměrné zpoždění příletu (min) v lednu a červenci 2025.",
              "lnsMetric", "dv-flights",
              {"m": metric("average", "Průměrné zpoždění příletu (min)", "arr_delay"),
               "s": count("Počet letů"),
               "b": terms("Měsíc", "month", 2, alphabetical=True)},
              ["b", "m", "s"],
              {"layerId": "layer1", "layerType": "data", "metricAccessor": "m",
               "secondaryMetricAccessor": "s", "breakdownByAccessor": "b"}))

# 2) Line – medián/průměr zpoždění odletu podle hodiny, leden vs. červenec
L.append(lens("vis-line-hour", "Zpoždění odletu podle hodiny plánovaného odletu",
              "Průměrné zpoždění odletu (min) podle hodiny plánovaného odletu (místní čas), zvlášť leden a červenec.",
              "lnsXY", "dv-flights",
              {"x": terms("Hodina odletu", "dep_hour", 24, alphabetical=True, dtype="number"),
               "y": metric("average", "Průměrné zpoždění odletu (min)", "dep_delay"),
               "s": terms("Měsíc", "month", 2, alphabetical=True)},
              ["x", "s", "y"], xy("line", "x", ["y"], "s",
                                  {"yTitle": "Průměrné zpoždění odletu (min)", "xTitle": "Hodina plánovaného odletu"})))

# 3) Bar 100 % – stav letů podle dopravce
L.append(lens("vis-bar-airline-status", "Stav letů podle dopravce (podíl)",
              "Podíl letů včas / zpožděných ≥ 15 min / zrušených / odkloněných pro každého dopravce.",
              "lnsXY", "dv-flights",
              {"x": terms("Dopravce", "airline_name", 14, order_col="c"),
               "c": count("Počet letů"),
               "s": terms("Stav letu", "status", 4, order_col="c")},
              ["x", "s", "c"], xy("bar_horizontal_percentage_stacked", "x", ["c"], "s",
                                 {"yTitle": "Podíl letů dopravce", "xTitle": "Dopravce"})))

# 4) Area stacked – minuty zpoždění podle příčiny a hodiny
causes = [("carrier_delay", "Dopravce"), ("late_aircraft_delay", "Zpožděné letadlo"),
          ("nas_delay", "Řízení letového provozu (NAS)"), ("weather_delay", "Počasí"),
          ("security_delay", "Bezpečnost")]
cols = {"x": terms("Hodina odletu", "dep_hour", 24, alphabetical=True, dtype="number")}
for i, (f, lbl) in enumerate(causes):
    cols[f"y{i}"] = metric("sum", lbl, f, 0)
L.append(lens("vis-area-causes", "Minuty zpoždění podle příčiny během dne",
              "Součet minut zpoždění příletu rozdělený podle příčiny (BTS) a hodiny plánovaného odletu.",
              "lnsXY", "dv-flights", cols, list(cols),
              xy("area_stacked", "x", [f"y{i}" for i in range(len(causes))], None,
                 {"yTitle": "Minuty zpoždění příletu (součet)", "xTitle": "Hodina plánovaného odletu"})))

# 5) Donut – důvody zrušení
L.append(lens("vis-donut-cancel", "Důvody zrušení letů",
              "Podíl důvodů zrušení letů (carrier, weather, national_air_system, security), leden a červenec 2025 dohromady.",
              "lnsPie", "dv-flights",
              {"g": terms("Důvod zrušení", "cancellation_reason", 4, order_col="c"),
               "c": count("Zrušené lety")},
              ["g", "c"],
              {"shape": "donut", "layers": [{"layerId": "layer1", "layerType": "data",
                                             "primaryGroups": ["g"], "metrics": ["c"],
                                             "numberDisplay": "percent", "categoryDisplay": "default",
                                             "legendDisplay": "default", "nestedLegend": False}]},
              kql="cancelled : true"))

# 6) Heatmap – dopravce × časové okno odletu × průměrné zpoždění příletu
L.append(lens("vis-heatmap-airline-hour", "Průměrné zpoždění příletu: dopravce × časové okno odletu",
              "Heatmapa (kategorie × kategorie × metrika): průměrné zpoždění příletu v minutách podle dopravce a hodinového bloku plánovaného odletu.",
              "lnsHeatmap", "dv-flights",
              {"x": terms("Blok odletu", "dep_time_blk", 19, alphabetical=True),
               "y": terms("Dopravce", "airline_name", 14, order_col="v"),
               "v": metric("average", "Průměrné zpoždění příletu (min)", "arr_delay")},
              ["x", "y", "v"],
              {"shape": "heatmap", "layerId": "layer1", "layerType": "data",
               "xAccessor": "x", "yAccessor": "y", "valueAccessor": "v",
               "legend": {"isVisible": True, "position": "right", "type": "heatmap_legend"},
               "gridConfig": {"type": "heatmap_grid", "isCellLabelVisible": False,
                              "isYAxisLabelVisible": True, "isXAxisLabelVisible": True,
                              "isYAxisTitleVisible": True, "isXAxisTitleVisible": True}}))

# 7) Treemap – letiště s pravidelnou dopravou podle kontinentu a typu (kolekce airports)
L.append(lens("vis-treemap-airports", "Letiště s pravidelnou dopravou podle kontinentu a typu",
              "Počet letišť s pravidelnou dopravou (OurAirports) podle kontinentu a velikosti letiště.",
              "lnsPie", "dv-airports",
              {"g1": terms("Kontinent", "continent", 7, order_col="c"),
               "g2": terms("Typ letiště", "type", 5, order_col="c"),
               "c": count("Počet letišť")},
              ["g1", "g2", "c"],
              {"shape": "treemap", "layers": [{"layerId": "layer1", "layerType": "data",
                                               "primaryGroups": ["g1", "g2"], "metrics": ["c"],
                                               "numberDisplay": "value", "categoryDisplay": "default",
                                               "legendDisplay": "default", "nestedLegend": False}]},
              kql="record_type : \"airport\" and scheduled_service : true"))

# 8) Table – nejvytíženější trasy
L.append(lens("vis-table-routes", "Nejvytíženější trasy",
              "10 tras s nejvíce lety ve vzorku: počet letů, průměrné zpoždění příletu, vzdálenost a počet zrušení.",
              "lnsDatatable", "dv-flights",
              {"r": terms("Trasa", "route", 10, order_col="c"),
               "c": count("Lety"),
               "d": metric("average", "Průměrné zpoždění příletu (min)", "arr_delay"),
               "km": metric("average", "Vzdálenost (mil)", "distance", 0),
               "x": count("Zrušeno", "cancelled : true", empty_as_null=False)},
              ["r", "c", "d", "km", "x"],
              {"layerId": "layer1", "layerType": "data",
               "columns": [{"columnId": c} for c in ["r", "c", "d", "km", "x"]]}))

# 9) Tag cloud – typy letadel na linkách (kolekce airlines)
L.append(lens("vis-tagcloud-equipment", "Nejčastější typy letadel na linkách",
              "Typy letadel (kód IATA, např. 320 = Airbus A320, 738 = Boeing 737-800) podle počtu linek (OpenFlights, stav 2014).",
              "lnsTagcloud", "dv-airlines",
              {"t": terms("Typ letadla", "equipment", 30, order_col="v"),
               "v": count("Počet linek")},
              ["t", "v"],
              {"layerId": "layer1", "tagAccessor": "t", "valueAccessor": "v", "maxFontSize": 64,
               "minFontSize": 14, "orientation": "single", "showLabel": True},
              kql="record_type : \"route\""))

# ---------------------------------------------------------------- dashboard
GRID = {  # id: (x, y, w, h) v mřížce 48 sloupců
    "vis-metric-months": (0, 0, 16, 10), "vis-donut-cancel": (16, 0, 16, 10),
    "vis-tagcloud-equipment": (32, 0, 16, 10),
    "vis-heatmap-airline-hour": (0, 10, 48, 16),
    "vis-bar-airline-status": (0, 26, 24, 15), "vis-line-hour": (24, 26, 24, 15),
    "vis-area-causes": (0, 41, 24, 18), "vis-table-routes": (24, 41, 24, 18),
    "vis-treemap-airports": (0, 59, 48, 14),
}
panels, refs = [], []
for i, (vid, (x, y, w, h)) in enumerate(GRID.items()):
    pid = f"p{i+1}"
    panels.append({"type": "lens", "panelIndex": pid, "gridData": {"x": x, "y": y, "w": w, "h": h, "i": pid},
                   "embeddableConfig": {"enhancements": {}}, "panelRefName": f"panel_{pid}"})
    refs.append({"name": f"{pid}:panel_{pid}", "type": "lens", "id": vid})
DASH = {
    "type": "dashboard", "id": "dash-flights",
    "attributes": {
        "title": "Letecká doprava USA – zpoždění a storna (leden a červenec 2025)",
        "description": "Spolehlivost letů v USA (10% vzorek BTS) doplněná o letiště (OurAirports) a linky (OpenFlights).",
        "timeRestore": True, "timeFrom": "2025-01-01T00:00:00.000Z", "timeTo": "2025-08-01T00:00:00.000Z",
        "refreshInterval": {"pause": True, "value": 0},
        "panelsJSON": json.dumps(panels),
        "optionsJSON": json.dumps({"useMargins": True, "syncColors": True, "syncCursor": True,
                                   "syncTooltips": False, "hidePanelTitles": False}),
        "kibanaSavedObjectMeta": {"searchSourceJSON": json.dumps(
            {"query": {"query": "", "language": "kuery"}, "filter": []})},
    },
    "references": refs,
}

if __name__ == "__main__":
    for dv in DATA_VIEWS:
        body = {"data_view": {k: v for k, v in dv.items()}, "override": True}
        api("POST", "/api/data_views/data_view", body)
        print("data view", dv["id"])
    res = api("POST", "/api/saved_objects/_bulk_create?overwrite=true", L + [DASH])
    for o in res["saved_objects"]:
        print(o["type"], o["id"], "CHYBA " + json.dumps(o["error"]) if "error" in o else "OK")
    ndjson = api("POST", "/api/saved_objects/_export",
                 {"objects": [{"type": "dashboard", "id": "dash-flights"}],
                  "includeReferencesDeep": True, "excludeExportDetails": True}, raw=True)
    OUT.write_text(ndjson if ndjson.endswith("\n") else ndjson + "\n")
    print(f"export -> {OUT} ({len(ndjson.splitlines())} objektů)")
