import axios from "axios";

import { getApiBaseUrl, REQUEST_TIMEOUT_MS } from "../config/env.js";
import { isTokenExpired } from "../utils/jwt.js";

/**
 * Normalized frontend error class preventing raw backend internals, stack
 * traces, or credentials from surfacing in UI components.
 */
export class ApiError extends Error {
  constructor({
    message,
    status = null,
    code = "api_error",
    fieldErrors = {},
    retryAfterSeconds = null,
    isNetworkError = false,
    isTimeout = false,
  }) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.fieldErrors = fieldErrors;
    this.retryAfterSeconds = retryAfterSeconds;
    this.isNetworkError = isNetworkError;
    this.isTimeout = isTimeout;
  }
}

let authTokenProvider = () => null;
let unauthorizedHandler = null;

export function setAuthTokenProvider(provider) {
  authTokenProvider = typeof provider === "function" ? provider : () => null;
}

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = typeof handler === "function" ? handler : null;
}

const DEFAULT_STATUS_MESSAGES = {
  401: "Your session has expired or is invalid. Please log in again.",
  403: "You do not have permission to perform this action.",
  404: "The requested resource could not be found.",
  409: "This action conflicts with existing data.",
  422: "Please check your input and try again.",
  429: "You are sending requests too quickly. Please wait a moment.",
  503: "This service is temporarily unavailable. Please try again shortly.",
};

function sanitizeDetailText(detail, status) {
  if (typeof detail !== "string") {
    return null;
  }
  const trimmed = detail.trim();
  if (!trimmed || trimmed.length > 200) {
    return null;
  }
  // Never surface SQL or stack trace fragments even if returned unexpectedly.
  const lower = trimmed.toLowerCase();
  if (
    lower.includes("traceback") ||
    lower.includes("sqlalchemy") ||
    lower.includes("psycopg") ||
    lower.includes("select ")
  ) {
    return DEFAULT_STATUS_MESSAGES[status] || "Request could not be completed.";
  }
  return trimmed;
}

function extractValidationFieldErrors(detail, status) {
  if (!Array.isArray(detail)) {
    return {};
  }
  const fieldErrors = {};
  for (const item of detail) {
    if (!item || typeof item !== "object") continue;
    const loc = Array.isArray(item.loc) ? item.loc : [];
    const fieldName = loc.length > 0 ? String(loc[loc.length - 1]) : null;
    const safeMsg = sanitizeDetailText(item.msg, status);
    if (fieldName && safeMsg && !fieldErrors[fieldName]) {
      fieldErrors[fieldName] = safeMsg;
    }
  }
  return fieldErrors;
}

export function normalizeApiError(error) {
  if (error instanceof ApiError) {
    return error;
  }

  if (error?.code === "ECONNABORTED" || error?.message?.toLowerCase().includes("timeout")) {
    return new ApiError({
      message: "The request timed out. Please check your connection and try again.",
      status: null,
      code: "timeout",
      isTimeout: true,
    });
  }

  if (!error?.response) {
    return new ApiError({
      message: "Unable to reach the Krikbuzz Live server. Please try again.",
      status: null,
      code: "network_error",
      isNetworkError: true,
    });
  }

  const { status, data, headers } = error.response;
  const retryRaw = headers?.["retry-after"] ?? headers?.["Retry-After"];
  const retryAfterSeconds = retryRaw ? Number.parseInt(String(retryRaw), 10) || null : null;

  const fieldErrors = status === 422 ? extractValidationFieldErrors(data?.detail, status) : {};
  const firstFieldMsg = Object.values(fieldErrors)[0] || null;
  const safeDetail = sanitizeDetailText(data?.detail, status);
  const message =
    safeDetail ||
    firstFieldMsg ||
    DEFAULT_STATUS_MESSAGES[status] ||
    (status >= 500
      ? "Something went wrong on the server. Please try again later."
      : "Request could not be completed.");

  const codeMap = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    422: "validation_error",
    429: "rate_limited",
    503: "service_unavailable",
  };

  return new ApiError({
    message,
    status,
    code: codeMap[status] || "http_error",
    fieldErrors,
    retryAfterSeconds,
  });
}

const api = axios.create({
  baseURL: getApiBaseUrl(),
  timeout: REQUEST_TIMEOUT_MS,
  headers: {
    "Content-Type": "application/json",
  },
});

api.interceptors.request.use((config) => {
  const token = authTokenProvider();
  if (token && !isTokenExpired(token)) {
    config.headers = config.headers || {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const normalized = normalizeApiError(error);
    if (normalized.status === 401 && unauthorizedHandler) {
      unauthorizedHandler(normalized);
    }
    return Promise.reject(normalized);
  }
);

export default api;
