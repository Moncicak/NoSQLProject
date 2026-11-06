// Čeká (max 60 s), dokud všichni SECONDARY nedorovnají replikaci (optime = PRIMARY).
const t0 = Date.now();
const maxLag = () => { const m = rs.status().members, p = m.find(x => x.stateStr === "PRIMARY");
  return Math.max(...m.map(x => (p.optimeDate - x.optimeDate) / 1000)); };
let lag;
while ((lag = maxLag()) > 0 && Date.now() - t0 < 60000) sleep(500);
row({ max_lag_s: lag, waited_s: (Date.now() - t0) / 1000 });
