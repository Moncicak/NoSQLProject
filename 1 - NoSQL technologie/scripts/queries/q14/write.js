// Zápis testovací objednávky přes mongos s writeConcern majority (wtimeout 15 s).
const t0 = Date.now();
let r;
try {
  r = db.runCommand({
    insert: "orders",
    documents: [ { order_id: process.env.ORDER_ID, customer_id: "C00008706", customer_state: "SP",
                   order_status: "processing", order_purchase_timestamp: new Date(),
                   payment_type: "credit_card", payment_installments: NumberInt(1), payment_value: 99.9 } ],
    writeConcern: { w: "majority", wtimeout: 15000 }, maxTimeMS: 20000 });
} catch (e) { r = { ok: 0, errmsg: e.message }; }
// ok:1 u insertu znamená jen „příkaz zpracován“; chyby zápisu jsou v writeErrors /
// writeConcernError, proto výsledek shrnuje pole success.
const we = (r.writeErrors && r.writeErrors[0]) || r.writeConcernError;
row({ write: process.env.ORDER_ID,
      success: (r.ok === 1 && r.n === 1 && !r.writeErrors && !r.writeConcernError) ? 1 : 0,
      ok: r.ok, n: r.n, code: (we && we.codeName) || r.codeName || null,
      error: r.errmsg || (r.writeErrors && r.writeErrors[0].errmsg) ||
             (r.writeConcernError && r.writeConcernError.errmsg) || null,
      ms: Date.now() - t0 });
