// Q7 – RFM segmentace zákazníků (Recency, Frequency, Monetary) k 1. 1. 2025:
//      metriky na zákazníka → segment ($switch) → souhrn segmentu a jeho podíl na tržbách
const REF = ISODate("2025-01-01T00:00:00Z");
db.orders.aggregate([
  { $match: { order_status: { $nin: ["canceled", "unavailable"] } } },
  { $group: {
      _id: "$customer_id",
      last:      { $max: "$order_purchase_timestamp" },
      frequency: { $sum: 1 },
      monetary:  { $sum: "$payment_value" } } },
  { $addFields: { recency: { $dateDiff: { startDate: "$last", endDate: REF, unit: "day" } } } },
  { $addFields: { segment: { $switch: { branches: [
      { case: { $and: [ { $lte: ["$recency", 60] },  { $gte: ["$frequency", 8] } ] }, then: "1 šampioni" },
      { case: { $and: [ { $lte: ["$recency", 120] }, { $gte: ["$frequency", 4] } ] }, then: "2 věrní" },
      { case: { $and: [ { $gt:  ["$recency", 180] }, { $gte: ["$frequency", 4] } ] }, then: "4 ohrožení" },
      { case: { $and: [ { $lte: ["$recency", 90] },  { $lte: ["$frequency", 2] } ] }, then: "3 noví / slibní" },
      { case: { $gt: ["$recency", 365] }, then: "5 spící" } ],
      default: "6 ostatní" } } } },
  { $group: {
      _id: "$segment",
      customers:     { $sum: 1 },
      avg_recency:   { $avg: "$recency" },
      avg_frequency: { $avg: "$frequency" },
      avg_monetary:  { $avg: "$monetary" },
      revenue:       { $sum: "$monetary" } } },
  { $setWindowFields: { output: {
      all_rev:  { $sum: "$revenue",   window: { documents: ["unbounded", "unbounded"] } },
      all_cust: { $sum: "$customers", window: { documents: ["unbounded", "unbounded"] } } } } },
  { $project: {
      _id: 0, segment: "$_id", customers: 1,
      customers_pct: { $round: [ { $multiply: [100, { $divide: ["$customers", "$all_cust"] }] }, 1] },
      avg_recency_days: { $round: ["$avg_recency", 0] },
      avg_frequency:    { $round: ["$avg_frequency", 1] },
      avg_monetary:     { $round: ["$avg_monetary", 0] },
      revenue_pct:      { $round: [ { $multiply: [100, { $divide: ["$revenue", "$all_rev"] }] }, 1] } } },
  { $sort: { segment: 1 } }
]).forEach(row);
