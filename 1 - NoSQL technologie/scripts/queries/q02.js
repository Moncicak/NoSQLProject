// Q2 – Kategorie podle tržeb: tržba, doprava, počet objednávek, podíl na celku a pořadí
db.order_items.aggregate([
  { $group: {
      _id: "$product_category",
      items:     { $sum: 1 },
      orders:    { $addToSet: "$order_id" },
      revenue:   { $sum: "$price" },
      freight:   { $sum: "$freight_value" },
      avg_price: { $avg: "$price" } } },
  { $setWindowFields: {
      sortBy: { revenue: -1 },
      output: {
        rank:          { $rank: {} },
        total_revenue: { $sum: "$revenue", window: { documents: ["unbounded", "unbounded"] } },
        cum_revenue:   { $sum: "$revenue", window: { documents: ["unbounded", "current"] } } } } },
  { $project: {
      _id: 0, rank: 1, category: "$_id", items: 1,
      orders:      { $size: "$orders" },
      revenue:     { $round: ["$revenue", 0] },
      avg_price:   { $round: ["$avg_price", 2] },
      freight_pct: { $round: [ { $multiply: [100, { $divide: ["$freight", "$revenue"] }] }, 1] },
      share_pct:   { $round: [ { $multiply: [100, { $divide: ["$revenue", "$total_revenue"] }] }, 1] },
      cum_pct:     { $round: [ { $multiply: [100, { $divide: ["$cum_revenue", "$total_revenue"] }] }, 1] } } },
  { $sort: { rank: 1 } }
]).forEach(row);
