import api from "../api.js";

export async function signup({ email, password, name }) {
  const { data } = await api.post("/auth/signup", { email, password, name });
  return data;
}

export async function login({ email, password }) {
  const { data } = await api.post("/auth/login", { email, password });
  return data;
}
