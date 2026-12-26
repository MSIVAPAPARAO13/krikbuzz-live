import api from "../api.js";

export async function listAdminMatches({ status, limit = 100, offset = 0 } = {}) {
  const params = { limit, offset };
  if (status) {
    params.status = status;
  }
  const { data } = await api.get("/admin/matches", { params });
  return data;
}

export async function listAdminTeams({ limit = 100, offset = 0 } = {}) {
  const { data } = await api.get("/admin/teams", { params: { limit, offset } });
  return data;
}

export async function createTeam({ name, short_name }) {
  const { data } = await api.post("/admin/teams", { name, short_name });
  return data;
}

export async function listAdminPlayers({ team_id, limit = 100, offset = 0 } = {}) {
  const params = { limit, offset };
  if (team_id != null) {
    params.team_id = team_id;
  }
  const { data } = await api.get("/admin/players", { params });
  return data;
}

export async function createPlayer(payload) {
  const { data } = await api.post("/admin/players", payload);
  return data;
}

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
