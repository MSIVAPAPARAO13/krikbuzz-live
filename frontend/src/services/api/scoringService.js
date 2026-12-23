import api from "../api.js";

export async function getMatchBalls(externalCode, { since = 0 } = {}) {
  const { data } = await api.get(
    `/matches/${encodeURIComponent(externalCode)}/balls`,
    { params: { since } }
  );
  return data;
}

export async function getMatchScoreboard(externalCode) {
  const { data } = await api.get(
    `/matches/${encodeURIComponent(externalCode)}/scoreboard`
  );
  return data;
}
