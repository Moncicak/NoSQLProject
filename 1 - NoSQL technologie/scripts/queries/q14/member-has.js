// Přímé čtení z konkrétního člena (i SECONDARY) – je testovací dokument zreplikován?
db.getMongo().setReadPref("secondaryPreferred");
row({ member: db.hello().me, state: db.hello().isWritablePrimary ? "PRIMARY" : "SECONDARY",
      has_test_doc: db.getSiblingDB(process.env.MONGO_APP_DB || "eshop").orders
                      .countDocuments({ order_id: process.env.ORDER_ID }) });
