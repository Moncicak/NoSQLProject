// Q11 – Volba shard key podle analyzeShardKey: kardinalita, frekvence nejčastější
//       hodnoty a monotónnost pro 4 kandidáty na kolekci orders
const N = db.orders.estimatedDocumentCount();
[ { order_id: "hashed" }, { customer_id: 1 }, { customer_state: 1 }, { order_purchase_timestamp: 1 } ]
.forEach(key => {
  const kc = db.adminCommand({ analyzeShardKey: "eshop.orders", key: key,
                               keyCharacteristics: true, readWriteDistribution: false }).keyCharacteristics;
  const top = kc.mostCommonValues[0];
  row({
    key: key,
    distinct_values: Number(kc.numDistinctValues),
    top_value: Object.values(top.value)[0],
    top_freq_pct: Math.round(10000 * Number(top.frequency) / N) / 100,
    max_docs_per_value: Number(top.frequency),
    monotonicity: kc.monotonicity.type,
    corr: kc.monotonicity.recordIdCorrelationCoefficient
  });
});
