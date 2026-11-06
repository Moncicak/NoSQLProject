// Stav členů replica setu z pohledu uzlu, ke kterému jsme připojeni.
const st = rs.status();
const prim = st.members.find(m => m.stateStr === "PRIMARY");
st.members.forEach(m => row({
  member: m.name, state: m.stateStr, health: m.health,
  lag_s: (prim && m.optimeDate && m.health === 1) ? (prim.optimeDate - m.optimeDate) / 1000 : null,
  info: m.lastHeartbeatMessage || m.infoMessage || "" }));
