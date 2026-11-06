// Helper pro kompaktní výpis výsledků: 1 dokument = 1 řádek JSON,
// datum jako ISO řetězec (místo vnořeného {"$date": ...}), Long jako číslo.
function row(d) {
  print(JSON.stringify(d, function (k, v) {
    const raw = this[k];
    if (raw !== null && typeof raw === "object" && raw._bsontype === "Long") return raw.toNumber();
    if (raw instanceof Date) return raw.toISOString().slice(0, 19);
    return v;
  }));
}
