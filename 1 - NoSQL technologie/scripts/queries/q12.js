// Q12 – Směrování dotazů mongosem (explain "executionStats"):
//   a) rovnost na shard key            -> cílený dotaz na 1 shard
//   b) rovnost na jiném poli (index)   -> scatter-gather na všechny shardy, ale IXSCAN
//   c) rozsah na hashed shard key      -> scatter-gather + COLLSCAN (hash neumí rozsah)
function stages(p) {               // řetězec stage od kořene k listu, např. FETCH>IXSCAN
  const out = [];
  for (let s = p.queryPlan || p; s; s = s.inputStage || (s.inputStages || [])[0]) out.push(s.stage);
  return out.join(">");
}
function summary(label, explain) {
  const qp = explain.queryPlanner.winningPlan, ex = explain.executionStats;
  row({ query: label, mongos_stage: qp.stage, shards_contacted: ex.executionStages.shards.length,
        nReturned: ex.nReturned, keysExamined: ex.totalKeysExamined, docsExamined: ex.totalDocsExamined,
        ms: ex.executionTimeMillis });
  ex.executionStages.shards.forEach((s, i) => row({ "  shard": s.shardName,
        plan: stages(qp.shards[i].winningPlan), keys: s.totalKeysExamined,
        docs: s.totalDocsExamined, returned: s.nReturned }));
}
summary("a) orders {order_id}",
  db.orders.find({ order_id: "O00032519" }).explain("executionStats"));
summary("b) orders {customer_id}",
  db.orders.find({ customer_id: "C00008706" }).explain("executionStats"));
summary("c) order_items order_id rozsah",
  db.order_items.find({ order_id: { $gte: "O00032500", $lt: "O00032600" } }).explain("executionStats"));
