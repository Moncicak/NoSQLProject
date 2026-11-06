// Q6 – Vliv vzdálenosti prodejce na dopravu a doručení: položky rozdělené na
//      lokální (stejný stát) / stejný region / jiný region; cena dopravy, její podíl
//      na ceně a doba doručení objednávky (údaje o zákazníkovi z orders přes $lookup)
const region = s => ({ $switch: { branches: [
  { case: { $in: [s, ["SP","RJ","MG","ES"]] }, then: "SE" },
  { case: { $in: [s, ["RS","PR","SC"]] },      then: "S"  },
  { case: { $in: [s, ["DF","GO"]] },           then: "CO" } ], default: "NE" } });
db.order_items.aggregate([
  { $lookup: { from: "orders", localField: "order_id", foreignField: "order_id", as: "o",
               pipeline: [ { $project: { _id: 0, customer_state: 1, order_status: 1,
                                         order_purchase_timestamp: 1, order_delivered_customer_date: 1 } } ] } },
  { $unwind: "$o" },
  { $addFields: {
      distance: { $cond: [ { $eq: ["$seller_state", "$o.customer_state"] }, "1_lokální",
                  { $cond: [ { $eq: [ region("$seller_state"), region("$o.customer_state") ] },
                             "2_stejný region", "3_jiný region" ] } ] },
      delivery_days: { $cond: [ { $eq: ["$o.order_status", "delivered"] },
                       { $dateDiff: { startDate: "$o.order_purchase_timestamp",
                                      endDate: "$o.order_delivered_customer_date", unit: "day" } },
                       "$$REMOVE" ] } } },
  { $group: {
      _id: "$distance",
      items:         { $sum: 1 },
      avg_freight:   { $avg: "$freight_value" },
      freight_ratio: { $avg: { $divide: ["$freight_value", "$price"] } },
      avg_delivery:  { $avg: "$delivery_days" } } },
  { $setWindowFields: { output: { all: { $sum: "$items", window: { documents: ["unbounded", "unbounded"] } } } } },
  { $project: {
      _id: 0, distance: "$_id", items: 1,
      items_pct:         { $round: [ { $multiply: [100, { $divide: ["$items", "$all"] }] }, 1] },
      avg_freight:       { $round: ["$avg_freight", 2] },
      freight_of_price_pct: { $round: [ { $multiply: [100, "$freight_ratio"] }, 1] },
      avg_delivery_days: { $round: ["$avg_delivery", 1] } } },
  { $sort: { distance: 1 } }
]).forEach(row);
