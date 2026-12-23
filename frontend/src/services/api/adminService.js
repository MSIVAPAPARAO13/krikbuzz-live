import api from "../api.js";

export async function createMatch(payload) {
  const { data } = await api.post("/admin/matches", payload);
  return data;
}

export async function getAdminMatch(matchId) {
  const { data } = await api.get(`/admin/matches/${encodeURIComponent(matchId)}`);
  return data;
}

export async function updateAdminMatch(matchId, payload) {
  const { data } = await api.patch(`/admin/matches/${encodeURIComponent(matchId)}`, payload);
  return data;
}

export async function listMatchSquad(matchId) {
  const { data } = await api.get(`/admin/matches/${encodeURIComponent(matchId)}/squads`);
  return data;
}

export async function addSquadMember(matchId, payload) {
  const { data } = await api.post(
    `/admin/matches/${encodeURIComponent(matchId)}/squads`,
    payload
  );
  return data;
}

export async function updateSquadMember(matchId, playerId, payload) {
  const { data } = await api.patch(
    `/admin/matches/${encodeURIComponent(matchId)}/squads/${encodeURIComponent(playerId)}`,
    payload
  );
  return data;
}

export async function createInnings(matchId, payload) {
  const { data } = await api.post(
    `/admin/matches/${encodeURIComponent(matchId)}/innings`,
    payload
  );
  return data;
}

export async function simulateDelivery(externalCode) {
  const { data } = await api.post(
    `/matches/${encodeURIComponent(externalCode)}/simulate`
  );
  return data;
}
