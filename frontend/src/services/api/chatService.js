import api from "../api.js";

export async function getChatHistory(externalCode, { limit = 50, offset = 0 } = {}) {
  const { data } = await api.get(
    `/matches/${encodeURIComponent(externalCode)}/chat`,
    { params: { limit, offset } }
  );
  return data;
}

export async function sendChatMessage(externalCode, { text }) {
  const { data } = await api.post(
    `/matches/${encodeURIComponent(externalCode)}/chat`,
    { text }
  );
  return data;
}
