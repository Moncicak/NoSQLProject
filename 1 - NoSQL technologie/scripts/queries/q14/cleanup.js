// Úklid: smazání testovacích objednávek OFAIL* (data zůstanou ve výchozím stavu).
const r = db.orders.deleteMany({ order_id: /^OFAIL/ }, { writeConcern: { w: "majority" } });
row({ deleted: r.deletedCount, total_orders: db.orders.countDocuments() });
