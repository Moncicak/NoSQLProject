// Čeká (max 60 s), dokud replica set nemá PRIMARY; vypíše dobu volby.
const t0 = Date.now();
let p = null;
while (!(p = db.hello().primary) && Date.now() - t0 < 60000) sleep(200);
row({ new_primary: p || "ŽÁDNÝ", waited_s: (Date.now() - t0) / 1000 });
