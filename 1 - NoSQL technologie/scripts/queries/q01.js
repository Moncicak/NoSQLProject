// Q1 – Měsíční tržby, průměrná objednávka, meziměsíční růst a klouzavý průměr
db.orders.aggregate([
  { $match: { order_status: { $nin: ["canceled", "unavailable"] } } },
  { $group: {
      _id: { $dateTrunc: { date: "$order_purchase_timestamp", unit: "month" } },
      orders:    { $sum: 1 },
      revenue:   { $sum: "$payment_value" },
      avg_order: { $avg: "$payment_value" } } },
  { $setWindowFields: {
      sortBy: { _id: 1 },
      output: {
        prev_revenue:   { $shift: { output: "$revenue", by: -1 } },
        revenue_3m_avg: { $avg: "$revenue", window: { documents: [-2, 0] } } } } },
  { $project: {
      _id: 0,
      month:     { $dateToString: { date: "$_id", format: "%Y-%m" } },
      orders: 1,
      revenue:   { $round: ["$revenue", 0] },
      avg_order: { $round: ["$avg_order", 2] },
      mom_pct:   { $cond: [ { $eq: ["$prev_revenue", null] }, null,
                   { $round: [ { $multiply: [100, { $divide: [
                       { $subtract: ["$revenue", "$prev_revenue"] }, "$prev_revenue"] }] }, 1] } ] },
      revenue_3m_avg: { $round: ["$revenue_3m_avg", 0] } } },
  { $sort: { month: 1 } }
]).forEach(row);
