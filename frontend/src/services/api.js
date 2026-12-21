import axios from "axios";

/**
 * Shared Axios instance for all backend calls. The base URL is configurable
 * through the VITE_API_BASE_URL environment variable so local development,
 * Docker and future deployments need no code changes.
 */
const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api",
  timeout: 10000,
});

export default api;
