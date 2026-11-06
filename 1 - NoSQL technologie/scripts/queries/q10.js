// Q10 – Validace schématu: nastavení validátoru kolekce orders, kontrola, že žádný
//       uložený dokument schéma neporušuje, a pokus o vložení neplatné objednávky
const info = db.getCollectionInfos({ name: "orders" })[0].options;
row({ collection: "orders", validationLevel: info.validationLevel,
      validationAction: info.validationAction,
      required: info.validator.$jsonSchema.required });

// existující dokumenty, které NEsplňují validátor ($nor = negace celého $jsonSchema)
row({ violating_docs: db.orders.countDocuments({ $nor: [ info.validator ] }) });

try {
  db.orders.insertOne({
    order_id: "O99999999", customer_id: "C00000001", customer_state: "XX",
    order_status: "lost", order_purchase_timestamp: "2024-12-24",
    payment_type: "bitcoin", payment_installments: 36, payment_value: -10.0 });
  print("NEOČEKÁVANĚ vloženo");
} catch (e) {
  row({ code: e.code, error: e.errmsg || e.message });
  e.errInfo.details.schemaRulesNotSatisfied.forEach(r =>
    (r.propertiesNotSatisfied || []).forEach(p => row({
      field: p.propertyName,
      rule: p.details.map(d => d.operatorName + ": " + (d.reason || "")).join("; "),
      value: (p.details[0].consideredValue !== undefined) ? p.details[0].consideredValue
             : p.details[0].consideredType })));
}
row({ O99999999_exists: db.orders.countDocuments({ order_id: "O99999999" }) });
