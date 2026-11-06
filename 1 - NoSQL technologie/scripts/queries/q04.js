// Q4 – 10 zákazníků s nejvyšší útratou: útrata, počet objednávek, první/poslední nákup,
//      doplněno o jméno, stát a datum registrace z kolekce customers ($lookup)
db.orders.aggregate([
  { $match: { order_status: { $nin: ["canceled", "unavailable"] } } },
  { $group: {
      _id: "$customer_id",
      spent:  { $sum: "$payment_value" },
      orders: { $sum: 1 },
      first:  { $min: "$order_purchase_timestamp" },
      last:   { $max: "$order_purchase_timestamp" } } },
  { $sort: { spent: -1 } },
  { $limit: 10 },
  { $lookup: { from: "customers", localField: "_id", foreignField: "customer_id", as: "c" } },
  { $unwind: "$c" },
  { $project: {
      _id: 0, customer_id: "$_id", name: "$c.customer_name", state: "$c.customer_state",
      registered: { $dateToString: { date: "$c.registration_date", format: "%Y-%m-%d" } },
      orders: 1,
      spent:     { $round: ["$spent", 2] },
      avg_order: { $round: [ { $divide: ["$spent", "$orders"] }, 2] },
      first: { $dateToString: { date: "$first", format: "%Y-%m-%d" } },
      last:  { $dateToString: { date: "$last",  format: "%Y-%m-%d" } } } }
]).forEach(row);
