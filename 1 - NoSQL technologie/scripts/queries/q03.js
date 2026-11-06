// Q3 – Spolehlivost doručení podle státu: průměrná a 90. percentil doby doručení,
//      podíl zpožděných objednávek a průměrné zpoždění těch zpožděných
db.orders.aggregate([
  { $match: { order_status: "delivered" } },
  { $project: {
      customer_state: 1,
      delivery_days: { $dateDiff: { startDate: "$order_purchase_timestamp",
                                    endDate: "$order_delivered_customer_date", unit: "day" } },
      delay_days:    { $dateDiff: { startDate: "$order_estimated_delivery_date",
                                    endDate: "$order_delivered_customer_date", unit: "day" } } } },
  { $group: {
      _id: "$customer_state",
      delivered:        { $sum: 1 },
      avg_delivery:     { $avg: "$delivery_days" },
      p90_delivery:     { $percentile: { input: "$delivery_days", p: [0.9], method: "approximate" } },
      late:             { $sum: { $cond: [ { $gt: ["$delay_days", 0] }, 1, 0 ] } },
      avg_delay_late:   { $avg: { $cond: [ { $gt: ["$delay_days", 0] }, "$delay_days", "$$REMOVE" ] } } } },
  { $project: {
      _id: 0, state: "$_id", delivered: 1,
      avg_delivery_days: { $round: ["$avg_delivery", 1] },
      p90_delivery_days: { $arrayElemAt: ["$p90_delivery", 0] },
      late_pct:          { $round: [ { $multiply: [100, { $divide: ["$late", "$delivered"] }] }, 1] },
      avg_delay_of_late: { $round: ["$avg_delay_late", 1] } } },
  { $sort: { late_pct: -1 } }
]).forEach(row);
