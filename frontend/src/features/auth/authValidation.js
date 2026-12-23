/**
 * Auth form validation mirroring backend Pydantic & service rules.
 *
 * Rules from backend/app/schemas/auth.py & backend/app/services/auth_service.py:
 * - Email: required, valid email syntax, max 255 chars (trimmed).
 * - Password: NEVER trimmed or transformed.
 *   - Login: required, non-whitespace-only, max 128 chars.
 *   - Signup: required, 8..128 chars, non-whitespace-only.
 * - Name (signup): required, 1..50 chars after trimming.
 * - Confirm password (signup, frontend-only): must strictly match password.
 */

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function validateLoginInputs({ email, password }) {
  const errors = {};
  const trimmedEmail = typeof email === "string" ? email.trim() : "";

  if (!trimmedEmail) {
    errors.email = "Email is required.";
  } else if (trimmedEmail.length > 255 || !EMAIL_RE.test(trimmedEmail)) {
    errors.email = "Enter a valid email address.";
  }

  if (typeof password !== "string" || password.length === 0 || !password.trim()) {
    errors.password = "Password is required.";
  } else if (password.length > 128) {
    errors.password = "Password must be 128 characters or fewer.";
  }

  return {
    isValid: Object.keys(errors).length === 0,
    errors,
    payload: {
      email: trimmedEmail,
      password: typeof password === "string" ? password : "",
    },
  };
}

export function validateSignupInputs({ name, email, password, confirmPassword }) {
  const errors = {};
  const trimmedName = typeof name === "string" ? name.trim() : "";
  const trimmedEmail = typeof email === "string" ? email.trim() : "";

  if (!trimmedName) {
    errors.name = "Full name is required.";
  } else if (trimmedName.length > 50) {
    errors.name = "Full name must be 50 characters or fewer.";
  }

  if (!trimmedEmail) {
    errors.email = "Email is required.";
  } else if (trimmedEmail.length > 255 || !EMAIL_RE.test(trimmedEmail)) {
    errors.email = "Enter a valid email address.";
  }

  if (typeof password !== "string" || password.length === 0 || !password.trim()) {
    errors.password = "Password is required and cannot be blank spaces.";
  } else if (password.length < 8) {
    errors.password = "Password must be at least 8 characters.";
  } else if (password.length > 128) {
    errors.password = "Password must be 128 characters or fewer.";
  }

  if (typeof confirmPassword !== "string" || confirmPassword.length === 0) {
    errors.confirmPassword = "Please confirm your password.";
  } else if (confirmPassword !== password) {
    errors.confirmPassword = "Passwords do not match.";
  }

  return {
    isValid: Object.keys(errors).length === 0,
    errors,
    payload: {
      name: trimmedName,
      email: trimmedEmail,
      password: typeof password === "string" ? password : "",
    },
  };
}
