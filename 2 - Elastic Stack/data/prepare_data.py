#!/usr/bin/env python3
"""
Příprava dat pro 2. část (Elastic Stack) – letecká doprava v USA.

Stáhne zdrojová data z PEVNÝCH URL (konkrétní commit / konkrétní měsíc), ověří
kontrolní součty SHA-256, data vyčistí a uloží 6 CSV souborů do adresáře data/:

  kolekce flights   (index flights)
    flights_2025_01.csv   lety USA leden 2025   – 10% vzorek BTS On-Time Performance
    flights_2025_07.csv   lety USA červenec 2025 – 10% vzorek BTS On-Time Performance
  kolekce airports  (index airports)
    airports.csv          letiště světa (OurAirports)
    runways.csv           vzletové a přistávací dráhy (OurAirports)
  kolekce airlines  (index airlines)
    airlines.csv          letecké společnosti (OpenFlights)
    routes.csv            pravidelné linky (OpenFlights, stav 2014)

Propojení kolekcí:
  flights.origin / flights.dest  ↔ airports.iata_code   (kód letiště IATA)
  flights.airline                ↔ airlines.iata         (kód dopravce IATA)
  routes.src / routes.dst        ↔ airports.iata_code
  runways.airport_ident          ↔ airports.ident        (uvnitř kolekce airports)

Determinismus: vzorek letů se vybírá s pevným seedem (42); stejné vstupy => stejné výstupy.
Stažené soubory se ukládají do data/raw/ (není v gitu). Výsledná CSV jsou v repozitáři,
skript tedy slouží k dokumentaci a reprodukci přípravy, ne ke spuštění při startu.

Spuštění:  python prepare_data.py
"""
from __future__ import annotations

import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

SEED = 42
SAMPLE_FRAC = 0.10
DATA = Path(__file__).resolve().parent
RAW = DATA / "raw"

OURAIRPORTS = "https://raw.githubusercontent.com/davidmegginson/ourairports-data/c483a76d30ee903114b777bf099de0fae1761294"
OPENFLIGHTS = "https://raw.githubusercontent.com/jpatokal/openflights/463cdfe5d1a0f72dde87ad7c4abe16cd5ac638f5/data"
BTS = "https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_{}.zip"

# název souboru v raw/ -> zdrojová URL
SOURCES = {
    "airports.csv":   f"{OURAIRPORTS}/airports.csv",
    "runways.csv":    f"{OURAIRPORTS}/runways.csv",
    "airlines.dat":   f"{OPENFLIGHTS}/airlines.dat",
    "routes.dat":     f"{OPENFLIGHTS}/routes.dat",
    "bts_2025_1.zip": BTS.format("2025_1"),
    "bts_2025_7.zip": BTS.format("2025_7"),
}
# SHA-256 stažených souborů (stav 2026-11-06). Neshoda = zdroj se změnil -> skript skončí.
CHECKSUMS = {
    "airports.csv":   "e2e65a3ddaf76170c0e2c373cb8b68597bdf3b59d243c4d6db454d48498ba6d7",
    "runways.csv":    "b0bac6ad2a802eba770d57b3e42c191c888f3d334e42780f3d12ff5930650d07",
    "airlines.dat":   "39be1a432e8b04ebc12860c29281c974a9cb52169c82b2456a835d66ab1548a1",
    "routes.dat":     "bd373706238134f619c624c606dccc74c05c2582a977c489c81de501735f2390",
    "bts_2025_1.zip": "868387dcedaef1b8d8392e608e642219fde50d594c3cf2094aec858167629ccf",
    "bts_2025_7.zip": "74309a3a734d5104b4c212390c06eb3acacff15124b9cea49ba7d69a609a0d19",
}

# Sloupce BTS, které přebíráme, a jejich nové názvy (snake_case).
BTS_COLUMNS = {
    "FlightDate": "flight_date", "DayOfWeek": "day_of_week",
    "Reporting_Airline": "airline", "Tail_Number": "tail_number",
    "Flight_Number_Reporting_Airline": "flight_number",
    "Origin": "origin", "OriginCityName": "origin_city", "OriginState": "origin_state",
    "Dest": "dest", "DestCityName": "dest_city", "DestState": "dest_state",
    "CRSDepTime": "crs_dep_time", "DepTime": "dep_time", "DepDelay": "dep_delay",
    "DepDel15": "dep_del15", "DepTimeBlk": "dep_time_blk", "TaxiOut": "taxi_out",
    "TaxiIn": "taxi_in", "CRSArrTime": "crs_arr_time", "ArrTime": "arr_time",
    "ArrDelay": "arr_delay", "ArrDel15": "arr_del15", "Cancelled": "cancelled",
    "CancellationCode": "cancellation_code", "Diverted": "diverted",
    "CRSElapsedTime": "crs_elapsed_time", "ActualElapsedTime": "actual_elapsed_time",
    "AirTime": "air_time", "Distance": "distance",
    "CarrierDelay": "carrier_delay", "WeatherDelay": "weather_delay", "NASDelay": "nas_delay",
    "SecurityDelay": "security_delay", "LateAircraftDelay": "late_aircraft_delay",
}
# celočíselné sloupce (BTS je ukládá jako float, např. "656.0")
BTS_INT = ["dep_time", "dep_delay", "dep_del15", "taxi_out", "taxi_in", "arr_time", "arr_delay",
           "arr_del15", "cancelled", "diverted", "crs_elapsed_time", "actual_elapsed_time",
           "air_time", "distance", "carrier_delay", "weather_delay", "nas_delay",
           "security_delay", "late_aircraft_delay"]

# OpenFlights je z roku 2014: 3 z 14 dopravců v datech BTS 2025 mají zastaralé jméno.
# Opraveno podle jmen dopravců v BTS (číselník L_UNIQUE_CARRIERS).
AIRLINE_NAME_FIX = {
    "MQ": "Envoy Air",           # dříve American Eagle Airlines (přejmenováno 2014)
    "OH": "PSA Airlines",        # kód OH dříve Comair (zanikl 2012), nyní PSA Airlines
    "YX": "Republic Airways",    # kód YX dříve Midwest Airlines, nyní Republic Airways
}

# OurAirports (stav 2026) uvádí u letiště KPBI (West Palm Beach) nový kód IATA "DJT";
# lety BTS z roku 2025 používají původní "PBI". Pro propojení s lety se použije kód
# platný v roce 2025.
AIRPORT_IATA_FIX = {"KPBI": "PBI"}

# Normalizace povrchu dráhy (OurAirports má volný text: ASP, ASPH, Asphalt, CON, CONC, …).
# Jednopísmenné kódy (G, X, N, C, S…) nejsou jednoznačné, proto spadnou do "other".
SURFACE_RULES = [
    ("asphalt",  ("ASP", "BIT", "TAR", "BLACKTOP", "PEM")),
    ("concrete", ("CON", "PEM-CON", "CEMENT")),
    ("gravel",   ("GRV", "GRAV", "GVL", "COR", "COP")),
    ("grass",    ("TURF", "GRS", "GRASS", "GRE")),
    ("dirt",     ("DIRT", "DRT", "SOIL", "CLAY", "SAN", "LAT", "EARTH")),
    ("water",    ("WATER", "WTR", "WAT")),
    ("snow_ice", ("SNOW", "ICE")),
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(name: str) -> Path:
    url = SOURCES[name]
    path = RAW / name
    if not path.exists():
        print(f"stahuji {url}")
        RAW.mkdir(exist_ok=True)
        with urllib.request.urlopen(url, timeout=600) as r:   # noqa: S310 (pevné URL)
            path.write_bytes(r.read())
    digest = sha256(path)
    expected = CHECKSUMS.get(name)
    if expected and digest != expected:
        sys.exit(f"CHYBA: {name} má SHA-256 {digest}, očekáváno {expected}")
    print(f"  {name}: sha256 {digest}{' OK' if expected else ' (nekontrolováno)'}")
    return path


def surface_category(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        return "unknown"
    s = raw.upper()
    if s.startswith("UNK"):
        return "unknown"
    for cat, keys in SURFACE_RULES:
        if any(s.startswith(k) or k in s.split("-") for k in keys):
            return cat
    return "other"


def flights(month: str, out: str) -> None:
    with zipfile.ZipFile(fetch(f"bts_{month}.zip")) as z:
        csv_name = next(n for n in z.namelist() if n.endswith(".csv"))
        with z.open(csv_name) as f:
            df = pd.read_csv(f, usecols=list(BTS_COLUMNS), low_memory=False)
    df = df.rename(columns=BTS_COLUMNS)
    df = df.sample(frac=SAMPLE_FRAC, random_state=SEED)
    df = df.sort_values(["flight_date", "crs_dep_time", "airline", "flight_number"])
    for c in BTS_INT:
        df[c] = df[c].astype("Int64")       # nullable int: prázdné zůstane prázdné
    df.to_csv(DATA / out, index=False)
    print(f"  -> {out}: {len(df)} letů")


def airports() -> None:
    df = pd.read_csv(fetch("airports.csv"), keep_default_na=False, na_values=[""])
    keep = ["id", "ident", "type", "name", "latitude_deg", "longitude_deg", "elevation_ft",
            "continent", "iso_country", "iso_region", "municipality", "scheduled_service",
            "icao_code", "iata_code", "gps_code"]
    df = df[keep]
    df["elevation_ft"] = df["elevation_ft"].astype("Int64")
    for ident, code in AIRPORT_IATA_FIX.items():
        df.loc[df["ident"] == ident, "iata_code"] = code
    df.to_csv(DATA / "airports.csv", index=False)
    print(f"  -> airports.csv: {len(df)} letišť")


def runways() -> None:
    df = pd.read_csv(fetch("runways.csv"), keep_default_na=False, na_values=[""])
    keep = ["id", "airport_ref", "airport_ident", "length_ft", "width_ft", "surface",
            "lighted", "closed", "le_ident", "he_ident", "le_heading_degT"]
    df = df[keep].rename(columns={"le_heading_degT": "le_heading_deg"})
    df.insert(df.columns.get_loc("surface") + 1, "surface_category", df["surface"].map(surface_category))
    for c in ["length_ft", "width_ft"]:
        df[c] = df[c].astype("Int64")
        df[c] = df[c].where(df[c] > 0)          # 0 a záporné hodnoty = chybný údaj -> prázdné
    df.to_csv(DATA / "runways.csv", index=False)
    print(f"  -> runways.csv: {len(df)} drah")


def airlines() -> None:
    cols = ["airline_id", "name", "alias", "iata", "icao", "callsign", "country", "active"]
    df = pd.read_csv(fetch("airlines.dat"), header=None, names=cols,
                     na_values=["\\N", ""], keep_default_na=False)
    df = df[df["airline_id"] > 0]                                 # -1 = "Unknown"
    # Chyba ve zdroji: jméno s čárkou ("Alaska Airlines, Inc.") bylo rozděleno do dvou
    # polí, zbytek jména (" Inc.") skončil ve callsign a volací znak v country.
    # Poznají se podle úvodní mezery v callsign -> slepit jméno a posunout pole zpět.
    shifted = df["callsign"].str.startswith(" ", na=False)
    df.loc[shifted, "name"] = df.loc[shifted, "name"] + "," + df.loc[shifted, "callsign"]
    df.loc[shifted, "callsign"] = df.loc[shifted, "country"]
    df.loc[shifted, "country"] = pd.NA
    print(f"  airlines: opraveno {shifted.sum()} posunutých řádků")
    df["active"] = df["active"].str.upper()                       # jeden řádek má "n"
    df["iata"] = df["iata"].where(df["iata"].str.fullmatch(r"[A-Z0-9]{2}", na=False))
    df["icao"] = df["icao"].where(df["icao"].str.fullmatch(r"[A-Z]{3}", na=False))
    # aktivní řádek s kódem, který se vyskytuje v BTS, dostane aktuální jméno
    for code, name in AIRLINE_NAME_FIX.items():
        m = (df["iata"] == code) & (df["active"] == "Y")
        df.loc[m, "name"] = name
    df.to_csv(DATA / "airlines.csv", index=False)
    print(f"  -> airlines.csv: {len(df)} společností")


def routes() -> None:
    cols = ["airline", "airline_id", "src", "src_id", "dst", "dst_id", "codeshare", "stops", "equipment"]
    df = pd.read_csv(fetch("routes.dat"), header=None, names=cols,
                     na_values=["\\N", ""], keep_default_na=False, dtype=str)
    df["codeshare"] = df["codeshare"].eq("Y")
    df.to_csv(DATA / "routes.csv", index=False)
    print(f"  -> routes.csv: {len(df)} linek")


if __name__ == "__main__":
    flights("2025_1", "flights_2025_01.csv")
    flights("2025_7", "flights_2025_07.csv")
    airports()
    runways()
    airlines()
    routes()
