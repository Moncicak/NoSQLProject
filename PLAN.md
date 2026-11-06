# Plán práce — Semestrální projekt (NoSQL + Elastic Stack)

> Termín: **03.01.2027**. Start: 2026-09-26. Máme ~3 měsíce → času dost, když nenecháme vše na konec.
> Prostředí: Docker 29.6 + Compose v5, Python 3.14, 60 GB RAM, x86_64. Řešení stavíme přímo v `/home/monika/Skola/Semestralka_NoSQL_ELK/` a lokálně testujeme.

## Jak spolupracujeme (rozdělení práce)

**Claude (já):**
- Píšu `docker-compose.yml`, konfigurační soubory, init skripty, Logstash pipelines, index šablony, dotazy, Python notebooky, veškerou dokumentaci (README/HOWTO).
- Lokálně to spouštím a ladím — healthchecky, idempotence, `down -v && up -d`.
- Ke každému bloku napíšu „proč to tak je" (kvůli obhajobě).

**Ty:**
- Rozhoduješ / schvaluješ: volba NoSQL DB, datové sady, drobná nastavení.
- Klikáš v **Kibana Lens** vizualizace (GUI — připravím ti přesný recept + případně předpřipravený dashboard k importu, ale finální podobu si projedeš a exportuješ ty).
- Nakreslíš / schválíš **draw.io** schéma architektury (dodám ti hotový `.drawio` k otevření a exportu do PNG).
- **Rozumíš řešení** — po každém bloku krátký „check porozumění", ať test ustojíš.

**Klíčové pravidlo obhajoby:** každá hodnota v konfiguraci musí mít zdůvodnění. Proto ke každé volbě rovnou píšu odůvodnění do README a projedeme je spolu.

---

## Fáze 0 — Rozhodnutí a kostra repozitáře  ✅
- [x] Vybrat NoSQL databázi pro 1. část → **MongoDB**.
- [x] Vybrat datové sady: **část 1** e-shop (customers/orders/order_items, generováno seedem) · **část 2** letecká doprava (flights/airports/airlines) — téma potvrzeno, data se stáhnou ve fázi 2.
- [x] Založit `git init` + předepsanou adresářovou strukturu obou částí.
- [x] `.gitignore` (min. `.env`) hotov. [ ] vzory `.env.example`, volba verzí obrazů — při stavbě compose.

## Fáze 1 — Část 1: NoSQL databáze (25 b)  ✅ (zbývá revize autorkou)
- [x] **1a** Data do `data/` + Python analýza v Jupyter notebooku (Pandas) + `requirements.txt`. ✅
- [x] **1b** `docker-compose.yml`: cluster ≥3 uzly, healthchecky, `depends_on` podmínky, limity paměti (+ heap u JVM), `.env`.
- [x] **1c** Init služby (idempotentní): inicializace clusteru/replikace, uživatelé + zabezpečení, sharding/partitioning, import dat.
- [x] **1d** `scripts/check.sh` — stav clusteru + počty záznamů na uzlech, spustitelný v kontejneru.
- [x] **1e** `queries.txt`: **15 netriviálních navazujících dotazů** (vč. **3** cluster/výpadek/konzistence + **povinný dotaz dle DB**), každý se zadáním, příkazem, výstupem, vysvětlením, interpretací.
- [x] **1f** `README.md` (Úvod, Architektura, Případ užití, Výhody/nevýhody, **CAP+PACELC s měřením**, Další specifika, Dataset, Závěr, Prohlášení o AI, Zdroje) + `HOWTO.md` + draw.io schéma.
- [x] **1g** Ověření čistého běhu `docker compose down -v && docker compose up -d`.

## Fáze 2 — Část 2: Elastic Stack (25 b)  ✅ (zbývá revize autorkou)
- [x] **2a** Data do `data/` (6 souborů / 3 kolekce, propojitelné) + Python analýza + `requirements.txt`.
- [x] **2b** `docker-compose.yml`: Elasticsearch + Kibana + Logstash + **setup služba** (hesla `elastic`/`kibana_system` z `.env`, role+uživatel pro Logstash, TLS jen při víc uzlech), healthchecky, heap limity.
- [x] **2c** Composable index templates (`elk/logstash/template/*.json`) + Logstash pipelines (`elk/logstash/pipeline/*.conf`, 1 soubor = 1 pipeline) + `pipelines.yml`; output s `template`/`template_name`/`template_overwrite`/`manage_template`.
- [x] **2d** Ověření rozložení: `GET _cat/indices?v`, `_cat/shards?v`, `_cat/allocation?v` + interpretace (yellow/UNASSIGNED na 1 uzlu).
- [x] **2e** `elk/queries/queries.txt`: **≥5 Query DSL** (filtr, třídění, wildcard, ≥2 pokročilé) + **≥1 ES|QL** s porovnáním.
- [x] **2f** **Dashboard v Kibaně, ≥8 vizualizací** (Lens; ≥4 grafy různých typů + 1 heatmapa kat×kat×metrika) → export NDJSON do `results/` + jednorázová služba pro **auto-import** dashboardu.
- [x] **2g** `README.md` (Úvod, Data, Konfigurace, Dotazy, Vizualizace, Závěr, AI, Zdroje) + `HOWTO.md` + `results/README.md` + `results/HOWTO.md`.
- [x] **2h** Ověření čistého běhu `docker compose down -v && docker compose up -d`.

## Fáze 3 — Kompletace a příprava na obhajobu  ⟵ *tady jsme*
- [ ] Prohlášení o použití AI v obou README (co, jak, co jsem opravoval).
- [ ] Zdroje a nástroje abecedně v obou částech.
- [ ] Finální čistý běh obou částí + kontrola limitu 100 MB/soubor.
- [ ] **Příprava na test**: projít každou konfig hodnotu a každý dotaz — „proč právě takto / co při výpadku / jak bych to změnil".

---

## Otevřené otázky / rozhodnutí
- **Volba DB (část 1):** MongoDB **8.2.12** (8.3.x a 8.0.x nenastartují na jádře ≥ 6.19, SERVER-121912).
- **Datové sady:** _čeká._ Navrhnu konkrétní kandidáty po volbě DB a témat.
- **Git remote:** `git@github.com:Moncicak/NoSQLProject.git` (privátní), větev `main`.
- **Část 2 – k revizi autorkou:** Prohlášení o AI v README (TODO), projít dashboard v Kibaně (případně upravit a znovu exportovat).
- **Část 1 – k revizi autorkou:** sekce Prohlášení o použití AI v README (TODO), schéma `docs/architektura.drawio`.
