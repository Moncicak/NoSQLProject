// Q9 – Které kategorie se kupují společně (analýza nákupního košíku):
//      pro každou dvojici kategorií v jedné objednávce support a lift
//      (lift > 1 = kupují se spolu častěji, než odpovídá náhodě)
db.order_items.aggregate([
  { $group: { _id: "$order_id", cats: { $addToSet: "$product_category" } } },
  { $facet: {
      total:  [ { $count: "n" } ],
      single: [ { $unwind: "$cats" }, { $group: { _id: "$cats", n: { $sum: 1 } } } ],
      pairs:  [
        { $match: { "cats.1": { $exists: true } } },
        { $project: { pairs: { $reduce: { input: "$cats", initialValue: [], in: {
            $concatArrays: [ "$$value", { $map: {
              input: { $filter: { input: "$cats", as: "b", cond: { $gt: ["$$b", "$$this"] } } },
              as: "b", in: ["$$this", "$$b"] } } ] } } } } },
        { $unwind: "$pairs" },
        { $group: { _id: "$pairs", n: { $sum: 1 } } },
        { $match: { n: { $gte: 50 } } } ] } },
  { $project: {
      N: { $first: "$total.n" },
      single: { $arrayToObject: { $map: { input: "$single", in: { k: "$$this._id", v: "$$this.n" } } } },
      pairs: 1 } },
  { $unwind: "$pairs" },
  { $project: {
      _id: 0,
      a: { $first: "$pairs._id" }, b: { $last: "$pairs._id" },
      together: "$pairs.n",
      support_pct: { $round: [ { $multiply: [100, { $divide: ["$pairs.n", "$N"] }] }, 2] },
      lift: { $round: [ { $divide: [ { $multiply: ["$pairs.n", "$N"] },
              { $multiply: [
                { $getField: { field: { $first: "$pairs._id" }, input: "$single" } },
                { $getField: { field: { $last:  "$pairs._id" }, input: "$single" } } ] } ] }, 2] } } },
  { $sort: { lift: -1 } },
  { $limit: 12 }
]).forEach(row);
