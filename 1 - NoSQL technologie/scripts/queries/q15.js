// Q15 – PACELC měření: latence zápisu při různém writeConcern a čtení při různém
//       readConcern/readPreference. Vlastní dočasná kolekce bench_pacelc (po měření smazána);
//       neshardovaná => leží na primárním shardu databáze (replica set o 3 uzlech).
row({ default_write_concern: db.adminCommand({ getDefaultRWConcern: 1 }).defaultWriteConcern,
      bench_on_shard: db.getSiblingDB("config").databases.findOne({ _id: db.getName() }).primary });
const coll = db.getCollection("bench_pacelc");
coll.drop();
coll.insertOne({ _id: "warmup" }, { writeConcern: { w: "majority" } });
const RUNS = 300;
function stats(label, fn) {
  const t = [];
  for (let i = 0; i < RUNS; i++) { const s = performance.now(); fn(i); t.push(performance.now() - s); }
  t.sort((a, b) => a - b);
  const avg = t.reduce((a, b) => a + b, 0) / RUNS;
  const r2 = x => Math.round(x * 100) / 100;
  row({ test: label, runs: RUNS, avg_ms: r2(avg),
        p50_ms: r2(t[Math.floor(RUNS * 0.5)]), p95_ms: r2(t[Math.floor(RUNS * 0.95)]) });
}
const doc = i => ({ i: i, payload: "x".repeat(200), ts: new Date() });
let k = 0;
stats('write w:1',               () => coll.insertOne(doc(k++), { writeConcern: { w: 1 } }));
stats('write w:1, j:true',       () => coll.insertOne(doc(k++), { writeConcern: { w: 1, j: true } }));
stats('write w:"majority"',      () => coll.insertOne(doc(k++), { writeConcern: { w: "majority" } }));
stats('write w:3 (všechny, bez j)',    () => coll.insertOne(doc(k++), { writeConcern: { w: 3 } }));
stats('write w:3, j:true',       () => coll.insertOne(doc(k++), { writeConcern: { w: 3, j: true } }));

const ids = coll.find({}, { _id: 1 }).limit(RUNS).toArray().map(d => d._id);
function read(rp, rc) {
  return i => db.getSiblingDB(db.getName()).runCommand({
    find: "bench_pacelc", filter: { _id: ids[i % ids.length] }, limit: 1,
    readConcern: { level: rc }, $readPreference: { mode: rp } });
}
stats('read primary / local',          read("primary", "local"));
stats('read primary / majority',       read("primary", "majority"));
stats('read primary / linearizable',   read("primary", "linearizable"));
stats('read secondary / local',        read("secondary", "local"));
row({ docs_written: coll.countDocuments(), dropped: coll.drop() });
