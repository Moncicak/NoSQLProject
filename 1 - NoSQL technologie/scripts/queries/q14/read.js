// Čtení testovací objednávky přes mongos se zadanou readPreference (RP) a
// volitelně readConcern (RC, výchozí "local").
const t0 = Date.now();
const rc = process.env.RC || "local";
let r;
try {
  r = db.runCommand({ find: "orders", filter: { order_id: process.env.ORDER_ID },
                      projection: { _id: 0, order_id: 1, order_status: 1 },
                      readConcern: { level: rc },
                      $readPreference: { mode: process.env.RP }, maxTimeMS: 8000 });
} catch (e) { r = { ok: 0, errmsg: e.message }; }
row({ read_pref: process.env.RP, read_concern: rc, ok: r.ok,
      found: r.ok ? r.cursor.firstBatch.length : null,
      error: r.errmsg || null, ms: Date.now() - t0 });
