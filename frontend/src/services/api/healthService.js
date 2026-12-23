import api from "../api.js";

export async function checkHealth() {
  const { data } = await api.get("/health");
  return data;
}
