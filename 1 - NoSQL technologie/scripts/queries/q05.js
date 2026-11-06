// Q5 – Objednávka jako jeden dokument s vnořenými položkami ($lookup) a kontrola
//      konzistence: odpovídá payment_value součtu cen a dopravy položek? ($facet:
//      souhrn přes všechny objednávky + ukázka největší objednávky nejlepšího zákazníka z Q4)
db.orders.aggregate([
  { $lookup: {
      from: "order_items", localField: "order_id", foreignField: "order_id", as: "items",
      pipeline: [ { $project: { _id: 0, order_item_id: 1, product_category: 1,
                                seller_state: 1, price: 1, freight_value: 1 } },
                  { $sort: { order_item_id: 1 } } ] } },
  { $addFields: {
      items_total: { $round: [ { $sum: { $map: { input: "$items",
                     in: { $add: ["$$this.price", "$$this.freight_value"] } } } }, 2] } } },
  { $addFields: { diff: { $round: [ { $subtract: ["$payment_value", "$items_total"] }, 2] } } },
  { $facet: {
      consistency: [
        { $group: {
            _id: null,
            orders:         { $sum: 1 },
            consistent:     { $sum: { $cond: [ { $lte: [ { $abs: "$diff" }, 0.01 ] }, 1, 0 ] } },
            without_items:  { $sum: { $cond: [ { $eq: [ { $size: "$items" }, 0 ] }, 1, 0 ] } },
            max_abs_diff:   { $max: { $abs: "$diff" } },
            avg_items:      { $avg: { $size: "$items" } } } },
        { $project: { _id: 0 } } ],
      example: [
        { $match: { customer_id: "C00008706" } },
        { $sort: { payment_value: -1 } },
        { $limit: 1 },
        { $project: { _id: 0, order_id: 1, customer_id: 1, order_status: 1,
                      payment_type: 1, payment_installments: 1, payment_value: 1,
                      items_total: 1, items: 1 } } ]
  } }
]).forEach(d => { d.consistency.forEach(row); d.example.forEach(e => printjson(e)); });
