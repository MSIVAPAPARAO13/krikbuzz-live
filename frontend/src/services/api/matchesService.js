import api from "../api.js";

/**
 * List active matches with optional status filter and pagination.
 * Matches return public external codes as `id` (e.g. "demo").
 */
export async function listMatches({ status, limit = 20, offset = 0 } = {}) {
  const params = { limit, offset };
  if (status) {
    params.status = status;
  }
  const { data } = await api.get("/matches", { params });
  return data;
}

/**
 * Note: Backend innings read endpoints use the internal integer matchId.
 */
export async function listInnings(matchId) {
  const { data } = await api.get(`/matches/${encodeURIComponent(matchId)}/innings`);
  return data;
}

export async function getInnings(matchId, inningsId) {
  const { data } = await api.get(
    `/matches/${encodeURIComponent(matchId)}/innings/${encodeURIComponent(inningsId)}`
  );
  return data;
}
