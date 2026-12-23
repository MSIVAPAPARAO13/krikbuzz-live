import api from "../api.js";

export async function askMatch(externalCode, { question }) {
  const { data } = await api.post(
    `/matches/${encodeURIComponent(externalCode)}/ask`,
    { question }
  );
  return data;
}
