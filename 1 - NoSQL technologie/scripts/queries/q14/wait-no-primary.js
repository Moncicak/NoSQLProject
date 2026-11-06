// Čeká (max 30 s), dokud uzel nezjistí ztrátu většiny a PRIMARY nezmizí.
const t0 = Date.now();
while (db.hello().primary && Date.now() - t0 < 30000) sleep(200);
row({ primary: db.hello().primary || "ŽÁDNÝ", waited_s: (Date.now() - t0) / 1000 });
