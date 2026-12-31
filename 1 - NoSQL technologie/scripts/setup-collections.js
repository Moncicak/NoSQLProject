// ---------------------------------------------------------------------------
// Spouštěno přes mongos: mongosh <auth> --file setup-collections.js
// Nastaví (vše idempotentně):
//   - enableSharding pro aplikační DB
//   - malý chunkSize (jemnější vyvažování malého objemu dat balancerem)
//   - kolekce s $jsonSchema validací (strict/error)
//   - shardCollection s hashed shard key (prázdná kolekce => 1 chunk na shard,
//     tj. data jsou rozložena na všechny 3 shardy už během importu)
//   - sekundární indexy pro dotazy a analyzeShardKey
//   - aplikačního uživatele s právem zápisu jen do aplikační DB
//   - uživatele jen pro čtení aplikační DB (reporty, analýzy)
// Parametry (DB, uživatel, heslo) čte z proměnných prostředí.
// ---------------------------------------------------------------------------
const APP_DB   = process.env.MONGO_APP_DB;
const APP_USER = process.env.MONGO_APP_USER;
const APP_PWD  = process.env.MONGO_APP_PASSWORD;
const RO_USER  = process.env.MONGO_READONLY_USER;
const RO_PWD   = process.env.MONGO_READONLY_PASSWORD;

const appdb  = db.getSiblingDB(APP_DB);
const config = db.getSiblingDB("config");

// Povolené hodnoty enumů – odpovídají generátoru dat (generate_data.py).
const STATES   = ["SP","RJ","MG","RS","PR","SC","BA","DF","GO","ES","PE","CE"];
const STATUS   = ["delivered","shipped","canceled","invoiced","processing","unavailable"];
const PAYMENTS = ["credit_card","boleto","voucher","debit_card"];
const CATEGORIES = ["bed_bath_table","health_beauty","sports_leisure","furniture_decor",
  "computers_accessories","housewares","watches_gifts","telephony","garden_tools","auto",
  "toys","cool_stuff","perfumery","baby","electronics","stationery","fashion_bags",
  "pet_shop","office_furniture","construction_tools"];

// 1) enableSharding
try { sh.enableSharding(APP_DB); print("[setup] sharding povolen pro DB '" + APP_DB + "'."); }
catch (e) { print("[setup] enableSharding: " + (e.codeName || e.message)); }

// 2) chunkSize = 1 MB. Od MongoDB 7.0 se chunky automaticky nedělí; balancer
//    vyvažuje podle objemu dat a hodnota chunkSize určuje práh rozdílu mezi shardy
//    a velikost migrovaných rozsahů. Při defaultu 128 MB by u ~40 MB dat (~13 MB na shard)
//    drobná nerovnováha mezi shardy nikdy nevyrovnávala.
config.settings.updateOne({ _id: "chunksize" }, { $set: { value: 1 } }, { upsert: true });
print("[setup] chunkSize nastaven na 1 MB.");

// 3) $jsonSchema validátory
const validators = {
  customers: {
    bsonType: "object",
    required: ["customer_id","customer_unique_id","customer_name","customer_email",
               "customer_state","customer_zip_prefix","registration_date"],
    properties: {
      customer_id:         { bsonType: "string" },
      customer_unique_id:  { bsonType: "string" },
      customer_name:       { bsonType: "string" },
      customer_email:      { bsonType: "string", pattern: "^.+@.+\\..+$" },
      customer_city:       { bsonType: "string" },
      customer_state:      { enum: STATES },
      customer_zip_prefix: { bsonType: "string" },
      registration_date:   { bsonType: "date" }
    }
  },
  orders: {
    bsonType: "object",
    required: ["order_id","customer_id","order_status","order_purchase_timestamp",
               "payment_type","payment_installments","payment_value"],
    properties: {
      order_id:                      { bsonType: "string" },
      customer_id:                   { bsonType: "string" },
      customer_state:                { enum: STATES },
      order_status:                  { enum: STATUS },
      order_purchase_timestamp:      { bsonType: "date" },
      order_approved_at:             { bsonType: "date" },
      order_delivered_customer_date: { bsonType: "date" },
      order_estimated_delivery_date: { bsonType: "date" },
      payment_type:                  { enum: PAYMENTS },
      payment_installments:          { bsonType: "int", minimum: 1, maximum: 24 },
      payment_value:                 { bsonType: "double", minimum: 0 }
    }
  },
  order_items: {
    bsonType: "object",
    required: ["order_id","order_item_id","product_id","product_category",
               "seller_id","price","freight_value"],
    properties: {
      order_id:         { bsonType: "string" },
      order_item_id:    { bsonType: "int", minimum: 1 },
      product_id:       { bsonType: "string" },
      product_category: { enum: CATEGORIES },
      seller_id:        { bsonType: "string" },
      seller_state:     { enum: STATES },
      price:            { bsonType: "double", minimum: 0 },
      freight_value:    { bsonType: "double", minimum: 0 }
    }
  }
};

// 4) shard keys (hashed = rovnoměrná distribuce + targetované dotazy podle klíče)
const shardKeys = {
  customers:   { customer_id: "hashed" },
  orders:      { order_id: "hashed" },
  order_items: { order_id: "hashed" }
};

const existingNames = appdb.getCollectionNames();
for (const coll of Object.keys(validators)) {
  const schema = { $jsonSchema: validators[coll] };

  // kolekce + validátor
  if (existingNames.includes(coll)) {
    appdb.runCommand({ collMod: coll, validator: schema,
                       validationLevel: "strict", validationAction: "error" });
    print("[setup] " + coll + ": validátor aktualizován (collMod).");
  } else {
    appdb.createCollection(coll, { validator: schema,
                                   validationLevel: "strict", validationAction: "error" });
    print("[setup] " + coll + ": kolekce vytvořena s $jsonSchema validací.");
  }

  // sharding kolekce
  const ns = APP_DB + "." + coll;
  const meta = config.collections.findOne({ _id: ns });
  if (meta && !meta.dropped) {
    print("[setup] " + ns + " je už shardovaná.");
  } else {
    sh.shardCollection(ns, shardKeys[coll]);
    print("[setup] " + ns + " shardována klíčem " + JSON.stringify(shardKeys[coll]) + ".");
  }
}

// 5) sekundární indexy (createIndex je idempotentní – existující index se stejnou
//    specifikací se jen potvrdí). Shard key indexy (hashed) vznikly při shardCollection.
//    Pozn.: unikátní index na pole mimo shard key (např. customer_email) v shardované
//    kolekci MongoDB nepovoluje – unikátnost umí garantovat jen v rámci shardu.
const secondaryIndexes = {
  orders: [
    // historie objednávek zákazníka (RFM, kohorty, $lookup z customers) + kandidát
    // {customer_id:1} pro analyzeShardKey (ten vyžaduje index s klíčem jako prefixem
    // a vzestupnými poli; "nejnovější první" index obslouží průchodem pozpátku)
    { customer_id: 1, order_purchase_timestamp: 1 },
    // časové výřezy (měsíční reporty) + kandidát monotónního klíče pro analyzeShardKey
    { order_purchase_timestamp: 1 },
    // reporty podle státu a stavu + kandidát nízkokardinálního klíče {customer_state:1}
    { customer_state: 1, order_status: 1 }
  ]
};
for (const [coll, specs] of Object.entries(secondaryIndexes)) {
  for (const spec of specs) {
    const name = appdb.getCollection(coll).createIndex(spec);
    print("[setup] " + coll + ": index " + name + " OK.");
  }
}

// 6) aplikační uživatel (readWrite jen na APP_DB)
if (appdb.getUser(APP_USER)) {
  print("[setup] aplikační uživatel '" + APP_USER + "' už existuje.");
} else {
  appdb.createUser({ user: APP_USER, pwd: APP_PWD,
                     roles: [ { role: "readWrite", db: APP_DB } ] });
  print("[setup] aplikační uživatel '" + APP_USER + "' vytvořen (readWrite na " + APP_DB + ").");
}

// 7) uživatel jen pro čtení (role read na APP_DB – zápis server odmítne)
if (appdb.getUser(RO_USER)) {
  print("[setup] uživatel pro čtení '" + RO_USER + "' už existuje.");
} else {
  appdb.createUser({ user: RO_USER, pwd: RO_PWD,
                     roles: [ { role: "read", db: APP_DB } ] });
  print("[setup] uživatel pro čtení '" + RO_USER + "' vytvořen (read na " + APP_DB + ").");
}

print("[setup] hotovo.");
