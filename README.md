# Semestrální projekt – NoSQL databáze a Elastic Stack

| | |
|---|---|
| Jméno a příjmení | Monika Douchová |
| Kód studenta | I2500776 |
| Studijní program | Aplikovaná informatika|
| Předmět (název a zkratka) | NoSQL databáze (KIKM/KNOSQ) |
| Akademický rok | 2026/2027 |
| Zvolená NoSQL databáze | MongoDB |
| Téma 1. části | E-shop: zákazníci, objednávky a položky objednávek |
| Téma 2. části | Letecká doprava v USA: zpoždění a storna letů |

Repozitář obsahuje obě části semestrální práce. Každá část je samostatný projekt
Docker Compose, spustitelný jediným příkazem `docker compose up -d` po `cp .env.example .env`.

| Adresář | Obsah | Dokumentace |
|---|---|---|
| [`1 - NoSQL technologie/`](1%20-%20NoSQL%20technologie/) | MongoDB 8.2 sharded cluster (3 shardy × replica set po 3 uzlech, config server RS, mongos) nad daty e-shopu; 15 dotazů | [README](1%20-%20NoSQL%20technologie/README.md), [HOWTO](1%20-%20NoSQL%20technologie/HOWTO.md), [queries.txt](1%20-%20NoSQL%20technologie/queries.txt) |
| [`2 - Elastic Stack/`](2%20-%20Elastic%20Stack/) | Elasticsearch, Logstash, Kibana 9.5 – letecká doprava v USA (BTS, OurAirports, OpenFlights), 6 pipeline, 8 dotazů (Query DSL + ES\|QL), dashboard s 9 vizualizacemi | [README](2%20-%20Elastic%20Stack/README.md), [HOWTO](2%20-%20Elastic%20Stack/HOWTO.md), [queries.txt](2%20-%20Elastic%20Stack/elk/queries/queries.txt), [vizualizace](2%20-%20Elastic%20Stack/results/README.md) |

Soubory `.env` nejsou součástí repozitáře (viz `.gitignore`); každá část má vzor
`.env.example` se zkušebními hodnotami.

Prohlášení o použití AI a zdroje jsou v README každé části.
