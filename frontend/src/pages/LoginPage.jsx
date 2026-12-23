import { useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import PasswordField from "../components/auth/PasswordField.jsx";
import { PrimaryButton } from "../components/common/Buttons.jsx";
import ErrorMessage from "../components/feedback/ErrorMessage.jsx";
import LoadingSpinner from "../components/feedback/LoadingSpinner.jsx";
import { resolveSafeRedirect } from "../components/routing/RouteGuards.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { validateLoginInputs } from "../features/auth/authValidation.js";
import SeoHead from "../seo/SeoHead.jsx";

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const inFlightRef = useRef(false);

  const flashMessage = location.state?.flashMessage || null;

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (inFlightRef.current) {
      return;
    }

    const { isValid, errors, payload } = validateLoginInputs({ email, password });
    if (!isValid) {
      setFieldErrors(errors);
      setFormError(null);
      return;
    }

    setFieldErrors({});
    setFormError(null);
    setIsSubmitting(true);
    inFlightRef.current = true;

    try {
      const session = await login(payload);
      if (!session) {
        setFormError("Authentication did not return a valid session.");
        return;
      }
      const defaultDest = session.user?.role === "admin" ? "/admin" : "/matches";
      const target = resolveSafeRedirect(location.state?.from, defaultDest);
      navigate(target, { replace: true });
    } catch (err) {
      if (err?.fieldErrors && Object.keys(err.fieldErrors).length > 0) {
        setFieldErrors(err.fieldErrors);
      }
      setFormError(err?.message || "Unable to sign in. Please try again.");
    } finally {
      inFlightRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <>
      <SeoHead
        title="Log In"
        description="Log in to your Krikbuzz Live account."
        canonicalPath="/login"
        noindex
      />

      <div className="row justify-content-center py-2 py-md-4">
        <div className="col-12 col-sm-10 col-md-7 col-lg-5">
          <div className="kb-card p-4 p-md-5">
            <header className="mb-4">
              <h1 className="kb-page-title mb-1">Welcome back</h1>
              <p className="text-muted small mb-0">
                Log in to join live fan chat and over predictions.
              </p>
            </header>

            {flashMessage && (
              <div className="alert alert-success small mb-3" role="status">
                {flashMessage}
              </div>
            )}

            {formError && (
              <div className="mb-3">
                <ErrorMessage title="Sign-in failed" message={formError} />
              </div>
            )}

            <form onSubmit={handleSubmit} noValidate>
              <div className="mb-3">
                <label htmlFor="login-email" className="form-label fw-medium">
                  Email address
                </label>
                <input
                  id="login-email"
                  name="email"
                  type="email"
                  className={`form-control ${fieldErrors.email ? "is-invalid" : ""}`.trim()}
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    if (fieldErrors.email) {
                      setFieldErrors((prev) => ({ ...prev, email: undefined }));
                    }
                  }}
                  autoComplete="email"
                  placeholder="fan@example.com"
                  disabled={isSubmitting}
                  aria-invalid={Boolean(fieldErrors.email)}
                  aria-describedby={fieldErrors.email ? "login-email-error" : undefined}
                />
                {fieldErrors.email && (
                  <div id="login-email-error" className="invalid-feedback">
                    {fieldErrors.email}
                  </div>
                )}
              </div>

              <PasswordField
                id="login-password"
                label="Password"
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value);
                  if (fieldErrors.password) {
                    setFieldErrors((prev) => ({ ...prev, password: undefined }));
                  }
                }}
                error={fieldErrors.password}
                autoComplete="current-password"
                placeholder="Enter your password"
                disabled={isSubmitting}
              />

              <div className="d-grid mt-4">
                <PrimaryButton type="submit" disabled={isSubmitting}>
                  {isSubmitting ? <LoadingSpinner label="Signing in..." /> : "Log in"}
                </PrimaryButton>
              </div>
            </form>

            <div className="mt-4 pt-3 border-top text-center small text-muted">
              New to Krikbuzz Live?{" "}
              <Link to="/signup" className="fw-semibold text-decoration-none">
                Create a fan account
              </Link>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
