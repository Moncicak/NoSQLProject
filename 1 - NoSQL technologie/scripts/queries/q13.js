// Q13 – Distribuce dat podle $shardedDataDistribution (povinný dotaz) doplněná
//       o počet chunků na shardu z config.chunks a odchylku od ideální 1/3
const dist = db.getSiblingDB("admin").aggregate([
  { $shardedDataDistribution: {} },
  { $match: { ns: /^eshop\./ } },
  { $unwind: "$shards" },
  { $setWindowFields: { partitionBy: "$ns", output: {
      ns_docs:  { $sum: "$shards.numOwnedDocuments", window: { documents: ["unbounded", "unbounded"] } },
      ns_bytes: { $sum: "$shards.ownedSizeBytes",    window: { documents: ["unbounded", "unbounded"] } } } } },
  { $project: { _id: 0, ns: 1, shard: "$shards.shardName",
      docs: "$shards.numOwnedDocuments", orphans: "$shards.numOrphanedDocs",
      size_kb: { $round: [ { $divide: ["$shards.ownedSizeBytes", 1024] }, 0] },
      docs_pct: { $round: [ { $multiply: [100, { $divide: ["$shards.numOwnedDocuments", "$ns_docs"] }] }, 2] },
      dev_from_ideal_pct: { $round: [ { $subtract: [
          { $multiply: [100, { $divide: ["$shards.numOwnedDocuments", "$ns_docs"] }] }, 100 / 3 ] }, 2] } } },
  { $sort: { ns: 1, shard: 1 } }
]).toArray();

// chunky na shard: config.chunks odkazuje na kolekci přes uuid (ne přes jméno)
const cfg = db.getSiblingDB("config");
const chunks = {};
cfg.collections.find({ _id: /^eshop\./ }).forEach(c =>
  cfg.chunks.aggregate([ { $match: { uuid: c.uuid } },
                         { $group: { _id: "$shard", n: { $sum: 1 } } } ])
    .forEach(g => chunks[c._id + "|" + g._id] = g.n));
dist.forEach(d => { d.chunks = chunks[d.ns + "|" + d.shard] || 0; row(d); });
