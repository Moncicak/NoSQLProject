// Q8 – Kohorty podle roku registrace: velikost kohorty, aktivní zákazníci, doba od
//      registrace do 1. nákupu, objednávky a útrata na aktivního zákazníka.
//      Startuje z customers a připojuje objednávky přes index {customer_id, order_purchase_timestamp}.
db.customers.aggregate([
  { $lookup: {
      from: "orders", localField: "customer_id", foreignField: "customer_id", as: "o",
      pipeline: [ { $match: { order_status: { $nin: ["canceled", "unavailable"] } } },
                  { $group: { _id: null, n: { $sum: 1 }, spent: { $sum: "$payment_value" },
                              first: { $min: "$order_purchase_timestamp" } } } ] } },
  { $unwind: { path: "$o", preserveNullAndEmptyArrays: true } },
  { $group: {
      _id: { $year: "$registration_date" },
      cohort_size:     { $sum: 1 },
      active:          { $sum: { $cond: [ { $gt: ["$o.n", 0] }, 1, 0 ] } },
      orders:          { $sum: { $ifNull: ["$o.n", 0] } },
      revenue:         { $sum: { $ifNull: ["$o.spent", 0] } },
      days_to_first:   { $avg: { $dateDiff: { startDate: "$registration_date", endDate: "$o.first", unit: "day" } } } } },
  { $project: {
      _id: 0, reg_year: "$_id", cohort_size: 1, active: 1,
      active_pct:            { $round: [ { $multiply: [100, { $divide: ["$active", "$cohort_size"] }] }, 1] },
      avg_days_to_first:     { $round: ["$days_to_first", 0] },
      orders_per_active:     { $round: [ { $divide: ["$orders", { $max: ["$active", 1] }] }, 2] },
      revenue_per_active:    { $round: [ { $divide: ["$revenue", { $max: ["$active", 1] }] }, 0] } } },
  { $sort: { reg_year: 1 } }
]).forEach(row);
