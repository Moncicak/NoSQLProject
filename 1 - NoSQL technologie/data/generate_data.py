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

Determinismus: pevné seedy (random, numpy, Faker) => při každém spuštění identické soubory.
Spuštění:  python generate_data.py
"""
from __future__ import annotations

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

ORDER_STATUS = ["delivered", "shipped", "canceled", "invoiced", "processing", "unavailable"]
ORDER_STATUS_W = np.array([0.83, 0.06, 0.04, 0.03, 0.03, 0.01])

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

START_DATE = datetime(2023, 1, 1, 0, 0, 0)
END_DATE = datetime(2024, 12, 31, 23, 59, 59)
TOTAL_SECONDS = int((END_DATE - START_DATE).total_seconds())


def rid(prefix: str, n: int, width: int = 8) -> str:
    return f"{prefix}{n:0{width}d}"


# ---------------------------------------------------------------------------
# 1) Zákazníci
# ---------------------------------------------------------------------------
def generate_customers() -> list[dict]:
    print(f"Generuji {N_CUSTOMERS} zákazníků ...")
    customers = []
    states = np.random.choice(STATES, size=N_CUSTOMERS, p=STATE_WEIGHTS)
    for i in range(N_CUSTOMERS):
        reg = START_DATE + timedelta(seconds=int(np.random.randint(0, TOTAL_SECONDS)))
        customers.append({
            "customer_id": rid("C", i + 1),
            "customer_unique_id": rid("U", i + 1),
            "customer_name": fake.name(),
            "customer_email": f"user{i + 1}@{fake.free_email_domain()}",
            "customer_city": fake.city(),
            "customer_state": states[i],
            "customer_zip_prefix": f"{np.random.randint(1000, 99999):05d}",
            "registration_date": reg.strftime("%Y-%m-%d %H:%M:%S"),
        })
    return customers


# ---------------------------------------------------------------------------
# 2) Objednávky  (časově vzestupně -> monotónní timestamp)
# ---------------------------------------------------------------------------
def generate_orders(customers: list[dict]) -> list[dict]:
    print(f"Generuji {N_ORDERS} objednávek ...")
    # rovnoměrné přiřazení zákazníků (vysoká kardinalita, uniformní)
    cust_ids = [c["customer_id"] for c in customers]
    cust_state = {c["customer_id"]: c["customer_state"] for c in customers}

    # timestampy vzestupně (monotónní) — seřazený náhodný výběr sekund
    secs = np.sort(np.random.randint(0, TOTAL_SECONDS, size=N_ORDERS))

    orders = []
    for i in range(N_ORDERS):
        cid = random.choice(cust_ids)
        purchase = START_DATE + timedelta(seconds=int(secs[i]))
        status = np.random.choice(ORDER_STATUS, p=ORDER_STATUS_W)

        approved = purchase + timedelta(minutes=int(np.random.randint(5, 720)))
        est_delivery = purchase + timedelta(days=int(np.random.randint(7, 35)))
        if status == "delivered":
            delivered = purchase + timedelta(days=int(np.random.randint(2, 40)))
            delivered_str = delivered.strftime("%Y-%m-%d %H:%M:%S")
        else:
            delivered_str = ""

        orders.append({
            "order_id": rid("O", i + 1),
            "customer_id": cid,
            "customer_state": cust_state[cid],  # denormalizováno (usnadní shard key demo)
            "order_status": status,
            "order_purchase_timestamp": purchase.strftime("%Y-%m-%d %H:%M:%S"),
            "order_approved_at": approved.strftime("%Y-%m-%d %H:%M:%S"),
            "order_delivered_customer_date": delivered_str,
            "order_estimated_delivery_date": est_delivery.strftime("%Y-%m-%d %H:%M:%S"),
            "payment_type": np.random.choice(PAYMENT_TYPES, p=PAYMENT_W),
            "payment_installments": int(np.random.choice([1, 2, 3, 4, 5, 6, 10, 12],
                                                          p=[.45, .15, .12, .08, .06, .05, .05, .04])),
            # payment_value doplníme po vygenerování položek (součet + doprava)
            "payment_value": 0.0,
        })
    return orders


# ---------------------------------------------------------------------------
# 3) Položky objednávek
# ---------------------------------------------------------------------------
def generate_items(orders: list[dict]) -> list[dict]:
    print("Generuji položky objednávek ...")
    seller_ids = [rid("S", n, 5) for n in range(1, 801)]     # 800 prodejců
    seller_state = {s: np.random.choice(STATES, p=STATE_WEIGHTS) for s in seller_ids}
    product_ids = [rid("P", n, 6) for n in range(1, 3001)]   # 3000 produktů
    product_cat = {p: np.random.choice(CATEGORIES, p=CATEGORY_W) for p in product_ids}

    items = []
    # počet položek na objednávku: většinou 1–2, občas víc
    n_items = np.random.choice([1, 2, 3, 4, 5], size=len(orders),
                               p=[0.55, 0.26, 0.11, 0.05, 0.03])
    for order, k in zip(orders, n_items):
        total = 0.0
        for j in range(1, int(k) + 1):
            pid = random.choice(product_ids)
            sid = random.choice(seller_ids)
            price = round(float(np.random.gamma(2.2, 45.0)) + 5.0, 2)
            freight = round(float(np.random.gamma(1.6, 9.0)) + 3.0, 2)
            total += price + freight
            items.append({
                "order_id": order["order_id"],
                "order_item_id": j,
                "product_id": pid,
                "product_category": product_cat[pid],
                "seller_id": sid,
                "seller_state": seller_state[sid],
                "price": price,
                "freight_value": freight,
            })
        order["payment_value"] = round(total, 2)
    return items


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    size_mb = path.stat().st_size / 1_048_576
    print(f"  -> {path.name}: {len(rows):,} řádků, {size_mb:.1f} MB")


def main() -> None:
    customers = generate_customers()
    orders = generate_orders(customers)
    items = generate_items(orders)   # doplní i payment_value do orders

    write_csv(OUT_DIR / "customers.csv", customers)
    write_csv(OUT_DIR / "orders.csv", orders)
    write_csv(OUT_DIR / "order_items.csv", items)
    print("Hotovo. Seed =", SEED)


if __name__ == "__main__":
    main()
