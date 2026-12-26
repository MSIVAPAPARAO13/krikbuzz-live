import api from "../api.js";

export async function getMyPredictions(externalCode) {
  const { data } = await api.get(
    `/matches/${encodeURIComponent(externalCode)}/predictions`
  );
  return data;
}

export async function submitPrediction(externalCode, { innings, over, bucket }) {
  const { data } = await api.post(
    `/matches/${encodeURIComponent(externalCode)}/predictions`,
    { innings, over, bucket }
  );
  return data;
}

export async function getLeaderboard(externalCode, { limit = 20, offset = 0 } = {}) {
  const { data } = await api.get(
    `/matches/${encodeURIComponent(externalCode)}/leaderboard`,
    { params: { limit, offset } }
  );
  return data;
}
