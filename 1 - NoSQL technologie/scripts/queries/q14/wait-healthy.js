// Čeká (max 120 s), dokud nejsou všichni členové zdraví a právě jeden z nich PRIMARY.
const t0 = Date.now();
const ok = () => { try { const m = rs.status().members;
  return m.every(x => x.health === 1 && ["PRIMARY", "SECONDARY"].includes(x.stateStr)) &&
         m.filter(x => x.stateStr === "PRIMARY").length === 1; } catch (e) { return false; } };
while (!ok() && Date.now() - t0 < 120000) sleep(500);
row({ all_healthy: ok(), waited_s: (Date.now() - t0) / 1000 });
