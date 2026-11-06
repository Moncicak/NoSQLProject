// Najde 2 testovací order_id, jejichž hash padne na zadaný shard (aby zápisy mířily
// na replica set, který vypínáme). Směrování ověřujeme přes explain().
const ids = [];
for (let i = 1; i < 1000 && ids.length < 2; i++) {
  const id = "OFAIL" + String(i).padStart(4, "0");
  const sh = db.orders.find({ order_id: id }).explain().queryPlanner.winningPlan.shards[0].shardName;
  if (sh === process.env.SHARD) ids.push(id);
}
print(ids.join(" "));
