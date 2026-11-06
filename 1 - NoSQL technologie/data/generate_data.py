#!/usr/bin/env python3
"""
Generátor syntetických dat pro 1. část (MongoDB) — e-shop / marketplace.

Vytváří tři propojené CSV soubory:
  - customers.csv     (zákazníci)
  - orders.csv        (objednávky, FK customer_id -> customers)
  - order_items.csv   (položky objednávek, FK order_id -> orders)

Data jsou generována ZÁMĚRNĚ tak, aby ilustrovala volbu shard key:
  - customer_id            ... vysoká kardinalita, rovnoměrné rozdělení (dobrý kandidát, hashed)
  - customer_state         ... nízká kardinalita a silně nevyvážená frekvence (SP dominuje)
                               -> ukázka "špatného" klíče (jumbo chunks / hotspot)
  - order_purchase_ts      ... monotónně rostoucí v čase
                               -> ukázka monotónního klíče (zápisový hotspot na jednom chunku)

Aby měly analytické dotazy interpretační hodnotu, obsahují data realistické závislosti
(inspirované veřejným datasetem Olist):
  - objednávka vzniká až PO registraci zákazníka; část zákazníků je věrná (víc objednávek),
  - objem objednávek roste v čase a má sezónnost (Black Friday v listopadu, Vánoce),
  - cena závisí na kategorii, doprava na vzdálenosti (stát / region prodejce vs. zákazníka)
    a na objemnosti kategorie,
  - doba doručení závisí na regionu zákazníka a na mezistátní dopravě (sever/severovýchod
    má víc zpoždění),
  - boleto (platba převodem) se schvaluje pomaleji a častěji končí stornem,
  - počet splátek roste s hodnotou objednávky (jen u platební karty),
  - některé kategorie se kupují společně (baby + toys, electronics + computers_accessories ...).

Determinismus: pevné seedy (random, numpy, Faker) => při každém spuštění identické soubory.
Spuštění:  python generate_data.py
"""
from __future__ import annotations

import bisect
import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from faker import Faker

# ---------------------------------------------------------------------------
# Konfigurace a determinismus
# ---------------------------------------------------------------------------
SEED = 42
N_CUSTOMERS = 15_000
N_ORDERS = 50_000
N_SELLERS = 800
N_PRODUCTS = 3_000
OUT_DIR = Path(__file__).resolve().parent

random.seed(SEED)
np.random.seed(SEED)
fake = Faker("pt_BR")          # brazilský marketplace (jména, města)
Faker.seed(SEED)

# Brazilské státy s NEVYVÁŽENOU pravděpodobností (SP silně dominuje).
# Slouží jako ukázka nízkokardinálního a frekvenčně nevyváženého kandidáta na shard key.
STATES = ["SP", "RJ", "MG", "RS", "PR", "SC", "BA", "DF", "GO", "ES", "PE", "CE"]
STATE_WEIGHTS = np.array([42, 13, 11, 6, 6, 5, 4, 3, 3, 2, 3, 2], dtype=float)
STATE_WEIGHTS /= STATE_WEIGHTS.sum()

# Makroregiony Brazílie – vzdálenost prodejce a zákazníka určuje cenu i dobu dopravy.
REGION = {"SP": "SE", "RJ": "SE", "MG": "SE", "ES": "SE",
          "RS": "S", "PR": "S", "SC": "S",
          "DF": "CO", "GO": "CO",
          "BA": "NE", "PE": "NE", "CE": "NE"}
# základní doba doručení (dny) podle regionu zákazníka – logistika je soustředěna v SE
REGION_BASE_DAYS = {"SE": 7, "S": 10, "CO": 12, "NE": 16}

ORDER_STATUS_OTHER = ["shipped", "invoiced", "processing", "unavailable"]

PAYMENT_TYPES = ["credit_card", "boleto", "voucher", "debit_card"]
PAYMENT_W = np.array([0.74, 0.19, 0.05, 0.02])

CATEGORIES = [
    "bed_bath_table", "health_beauty", "sports_leisure", "furniture_decor",
    "computers_accessories", "housewares", "watches_gifts", "telephony",
    "garden_tools", "auto", "toys", "cool_stuff", "perfumery", "baby",
    "electronics", "stationery", "fashion_bags", "pet_shop", "office_furniture",
    "construction_tools",
]
CATEGORY_W = np.random.dirichlet(np.ones(len(CATEGORIES)) * 2.0)  # mírně nevyvážené

# průměrná cena produktu v kategorii (BRL)
CATEGORY_PRICE = {
    "bed_bath_table": 95, "health_beauty": 70, "sports_leisure": 110, "furniture_decor": 140,
    "computers_accessories": 180, "housewares": 75, "watches_gifts": 210, "telephony": 150,
    "garden_tools": 120, "auto": 130, "toys": 85, "cool_stuff": 160, "perfumery": 90,
    "baby": 100, "electronics": 260, "stationery": 40, "fashion_bags": 80,
    "pet_shop": 60, "office_furniture": 280, "construction_tools": 150,
}
# objemné kategorie => dražší doprava
BULKY = {"furniture_decor": 1.6, "office_furniture": 2.0, "construction_tools": 1.4,
         "garden_tools": 1.3, "bed_bath_table": 1.2}
# kategorie, které se často kupují společně (pro 2. a další položku objednávky)
COMPLEMENTS = {
    "baby": ["toys"], "toys": ["baby"],
    "electronics": ["computers_accessories", "telephony"],
    "computers_accessories": ["electronics"], "telephony": ["electronics"],
    "bed_bath_table": ["furniture_decor", "housewares"],
    "furniture_decor": ["bed_bath_table", "housewares"],
    "garden_tools": ["construction_tools"], "construction_tools": ["garden_tools"],
    "perfumery": ["health_beauty"], "health_beauty": ["perfumery"],
    "pet_shop": ["housewares"],
}

REG_START = datetime(2021, 1, 1)                 # zákazníci se registrují už před obdobím objednávek
START_DATE = datetime(2023, 1, 1, 0, 0, 0)
END_DATE = datetime(2024, 12, 31, 23, 59, 59)
N_DAYS = (END_DATE.date() - START_DATE.date()).days + 1


def rid(prefix: str, n: int, width: int = 8) -> str:
    return f"{prefix}{n:0{width}d}"


def fmt(d: datetime) -> str:
    return d.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# 1) Zákazníci  (registrace 2021–2024, přibývají rychleji v pozdějších letech)
# ---------------------------------------------------------------------------
def generate_customers() -> list[dict]:
    print(f"Generuji {N_CUSTOMERS} zákazníků ...")
    customers = []
    states = np.random.choice(STATES, size=N_CUSTOMERS, p=STATE_WEIGHTS)
    reg_span = int((END_DATE - REG_START).total_seconds())
    # beta(1.6, 1) => víc registrací ke konci období (rostoucí e-shop)
    reg_offsets = (np.random.beta(1.6, 1.0, size=N_CUSTOMERS) * reg_span).astype(int)
    for i in range(N_CUSTOMERS):
        reg = REG_START + timedelta(seconds=int(reg_offsets[i]))
        customers.append({
            "customer_id": rid("C", i + 1),
            "customer_unique_id": rid("U", i + 1),
            "customer_name": fake.name(),
            "customer_email": f"user{i + 1}@{fake.free_email_domain()}",
            "customer_city": fake.city(),
            "customer_state": states[i],
            "customer_zip_prefix": f"{np.random.randint(1000, 99999):05d}",
            "registration_date": fmt(reg),
        })
    return customers


# ---------------------------------------------------------------------------
# 2) Časy objednávek: trend + sezónnost, seřazené vzestupně (monotónní)
# ---------------------------------------------------------------------------
def purchase_times() -> np.ndarray:
    days = np.arange(N_DAYS)
    dates = [START_DATE + timedelta(days=int(d)) for d in days]
    trend = 1.0 + 0.8 * days / N_DAYS                       # +80 % za 2 roky
    season = np.array([
        {1: 0.85, 2: 0.85, 11: 1.45, 12: 1.25}.get(d.month, 1.0) for d in dates])
    black_friday = np.array([2.5 if d.month == 11 and 22 <= d.day <= 29 else 1.0 for d in dates])
    w = trend * season * black_friday
    day_idx = np.random.choice(days, size=N_ORDERS, p=w / w.sum())
    secs = day_idx * 86400 + np.random.randint(0, 86400, size=N_ORDERS)
    return np.sort(secs)


# ---------------------------------------------------------------------------
# 3) Objednávky + položky (generují se společně – doručení závisí na položkách)
# ---------------------------------------------------------------------------
def generate_orders_items(customers: list[dict]) -> tuple[list[dict], list[dict]]:
    print(f"Generuji {N_ORDERS} objednávek a jejich položky ...")

    # zákazníci seřazení podle registrace + "věrnostní" váha (lognormální => pár velmi aktivních)
    cust_sorted = sorted(customers, key=lambda c: c["registration_date"])
    reg_times = [datetime.strptime(c["registration_date"], "%Y-%m-%d %H:%M:%S")
                 for c in cust_sorted]
    loyalty = np.random.lognormal(mean=0.0, sigma=0.75, size=len(cust_sorted))
    cum_loyalty = np.cumsum(loyalty)

    # prodejci a produkty
    seller_ids = [rid("S", n, 5) for n in range(1, N_SELLERS + 1)]
    seller_state = {s: np.random.choice(STATES, p=STATE_WEIGHTS) for s in seller_ids}
    sellers_in_state: dict[str, list[str]] = {}
    for s, st in seller_state.items():
        sellers_in_state.setdefault(st, []).append(s)
    product_ids = [rid("P", n, 6) for n in range(1, N_PRODUCTS + 1)]
    product_cat = {p: np.random.choice(CATEGORIES, p=CATEGORY_W) for p in product_ids}
    product_price = {p: round(CATEGORY_PRICE[product_cat[p]] * float(np.random.lognormal(0, 0.45)), 2)
                     for p in product_ids}
    products_in_cat: dict[str, list[str]] = {}
    for p, c in product_cat.items():
        products_in_cat.setdefault(c, []).append(p)

    orders, items = [], []
    for i, sec in enumerate(purchase_times()):
        purchase = START_DATE + timedelta(seconds=int(sec))

        # zákazník registrovaný PŘED nákupem, vážený věrností
        k = bisect.bisect_right(reg_times, purchase)
        if k == 0:
            k = 1
        cust = cust_sorted[int(np.searchsorted(cum_loyalty[:k], np.random.random() * cum_loyalty[k - 1]))]
        c_state = cust["customer_state"]
        c_region = REGION[c_state]

        # --- položky ---
        n_items = int(np.random.choice([1, 2, 3, 4, 5], p=[0.55, 0.26, 0.11, 0.05, 0.03]))
        total, max_dist = 0.0, 0
        first_cat = None
        for j in range(1, n_items + 1):
            if first_cat and first_cat in COMPLEMENTS and random.random() < 0.45:
                cat = random.choice(COMPLEMENTS[first_cat])
                pid = random.choice(products_in_cat[cat])
            else:
                pid = random.choice(product_ids)
            first_cat = first_cat or product_cat[pid]

            # 35 % nákupů od lokálního prodejce (stejný stát), jinak libovolný
            if random.random() < 0.35 and sellers_in_state.get(c_state):
                sid = random.choice(sellers_in_state[c_state])
            else:
                sid = random.choice(seller_ids)
            s_state = seller_state[sid]
            dist = 0 if s_state == c_state else (1 if REGION[s_state] == c_region else 2)
            max_dist = max(max_dist, dist)

            price = round(max(5.0, product_price[pid] * float(np.random.uniform(0.9, 1.1))), 2)
            freight = (float(np.random.gamma(2.0, 4.5)) + 4.0) * (1.0, 1.5, 2.3)[dist]
            freight = round(freight * BULKY.get(product_cat[pid], 1.0), 2)
            total += price + freight
            items.append({
                "order_id": rid("O", i + 1),
                "order_item_id": j,
                "product_id": pid,
                "product_category": product_cat[pid],
                "seller_id": sid,
                "seller_state": s_state,
                "price": price,
                "freight_value": freight,
            })
        total = round(total, 2)

        # --- platba ---
        pay = str(np.random.choice(PAYMENT_TYPES, p=PAYMENT_W))
        if pay == "credit_card":
            inst = int(np.clip(np.random.poisson(total / 90) + 1, 1, 12))
        else:
            inst = 1

        # --- stav: boleto častěji storno (nezaplaceno), čerstvé objednávky ještě nedoručené ---
        age_days = (END_DATE - purchase).days
        r = random.random()
        cancel_p = 0.09 if pay == "boleto" else 0.025
        if r < cancel_p:
            status = "canceled"
        elif age_days < 30 and r < 0.75:
            status = random.choice(["shipped", "invoiced", "processing"])
        elif r < cancel_p + 0.07:
            status = str(np.random.choice(ORDER_STATUS_OTHER, p=[0.45, 0.2, 0.2, 0.15]))
        else:
            status = "delivered"

        # --- časy ---
        if pay == "boleto":
            approved = purchase + timedelta(hours=float(np.random.uniform(20, 72)))
        else:
            approved = purchase + timedelta(minutes=float(np.random.uniform(5, 90)))
        approved_str = "" if (status == "canceled" and pay == "boleto") else fmt(approved)

        base = REGION_BASE_DAYS[c_region] + (0, 3, 6)[max_dist]
        est_delivery = purchase + timedelta(days=base + 12)         # odhad s rezervou
        delivered_str = ""
        if status == "delivered":
            # zpoždění roste se vzdáleností; v listopadu/prosinci přetížená logistika
            peak = 4 if purchase.month in (11, 12) else 0
            actual = base + float(np.random.gamma(2.0, 2.0 + max_dist)) + peak
            delivered_str = fmt(purchase + timedelta(days=actual))

        orders.append({
            "order_id": rid("O", i + 1),
            "customer_id": cust["customer_id"],
            "customer_state": c_state,  # denormalizováno (usnadní shard key demo)
            "order_status": status,
            "order_purchase_timestamp": fmt(purchase),
            "order_approved_at": approved_str,
            "order_delivered_customer_date": delivered_str,
            "order_estimated_delivery_date": fmt(est_delivery),
            "payment_type": pay,
            "payment_installments": inst,
            "payment_value": total,
        })
    return orders, items


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    size_mb = path.stat().st_size / 1_048_576
    print(f"  -> {path.name}: {len(rows):,} řádků, {size_mb:.1f} MB")


def main() -> None:
    customers = generate_customers()
    orders, items = generate_orders_items(customers)

    write_csv(OUT_DIR / "customers.csv", customers)
    write_csv(OUT_DIR / "orders.csv", orders)
    write_csv(OUT_DIR / "order_items.csv", items)
    print("Hotovo. Seed =", SEED)


if __name__ == "__main__":
    main()
