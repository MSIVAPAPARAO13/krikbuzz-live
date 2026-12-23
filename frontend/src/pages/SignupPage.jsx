import { useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import PasswordField from "../components/auth/PasswordField.jsx";
import { PrimaryButton } from "../components/common/Buttons.jsx";
import ErrorMessage from "../components/feedback/ErrorMessage.jsx";
import LoadingSpinner from "../components/feedback/LoadingSpinner.jsx";
import { resolveSafeRedirect } from "../components/routing/RouteGuards.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { validateSignupInputs } from "../features/auth/authValidation.js";
import SeoHead from "../seo/SeoHead.jsx";

export default function SignupPage() {
  const { signup } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const inFlightRef = useRef(false);

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (inFlightRef.current) {
      return;
    }

    const { isValid, errors, payload } = validateSignupInputs({
      name,
      email,
      password,
      confirmPassword,
    });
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
      const session = await signup(payload);
      if (session) {
        const target = resolveSafeRedirect(location.state?.from, "/matches");
        navigate(target, { replace: true });
      } else {
        navigate("/login", {
          replace: true,
          state: { flashMessage: "Account created successfully. Please log in." },
        });
      }
    } catch (err) {
      if (err?.fieldErrors && Object.keys(err.fieldErrors).length > 0) {
        setFieldErrors(err.fieldErrors);
      }
      setFormError(err?.message || "Unable to create account. Please try again.");
    } finally {
      inFlightRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <>
      <SeoHead
        title="Sign Up"
        description="Create a Krikbuzz Live fan account."
        canonicalPath="/signup"
        noindex
      />

      <div className="row justify-content-center py-2 py-md-4">
        <div className="col-12 col-sm-10 col-md-7 col-lg-5">
          <div className="kb-card p-4 p-md-5">
            <header className="mb-4">
              <h1 className="kb-page-title mb-1">Create your account</h1>
              <p className="text-muted small mb-0">
                Join live cricket match discussions and predict upcoming overs.
              </p>
            </header>

            {formError && (
              <div className="mb-3">
                <ErrorMessage title="Registration failed" message={formError} />
              </div>
            )}

            <form onSubmit={handleSubmit} noValidate>
              <div className="mb-3">
                <label htmlFor="signup-name" className="form-label fw-medium">
                  Full name
                </label>
                <input
                  id="signup-name"
                  name="name"
                  type="text"
                  className={`form-control ${fieldErrors.name ? "is-invalid" : ""}`.trim()}
                  value={name}
                  onChange={(e) => {
                    setName(e.target.value);
                    if (fieldErrors.name) {
                      setFieldErrors((prev) => ({ ...prev, name: undefined }));
                    }
                  }}
                  autoComplete="name"
                  placeholder="Ravi Sharma"
                  disabled={isSubmitting}
                  aria-invalid={Boolean(fieldErrors.name)}
                  aria-describedby={fieldErrors.name ? "signup-name-error" : undefined}
                />
                {fieldErrors.name && (
                  <div id="signup-name-error" className="invalid-feedback">
                    {fieldErrors.name}
                  </div>
                )}
              </div>

              <div className="mb-3">
                <label htmlFor="signup-email" className="form-label fw-medium">
                  Email address
                </label>
                <input
                  id="signup-email"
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
                  aria-describedby={fieldErrors.email ? "signup-email-error" : undefined}
                />
                {fieldErrors.email && (
                  <div id="signup-email-error" className="invalid-feedback">
                    {fieldErrors.email}
                  </div>
                )}
              </div>

              <PasswordField
                id="signup-password"
                label="Password"
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value);
                  if (fieldErrors.password) {
                    setFieldErrors((prev) => ({ ...prev, password: undefined }));
                  }
                }}
                error={fieldErrors.password}
                autoComplete="new-password"
                placeholder="At least 8 characters"
                helperText="Use 8 to 128 characters."
                disabled={isSubmitting}
              />

              <PasswordField
                id="signup-confirm-password"
                label="Confirm password"
                value={confirmPassword}
                onChange={(e) => {
                  setConfirmPassword(e.target.value);
                  if (fieldErrors.confirmPassword) {
                    setFieldErrors((prev) => ({ ...prev, confirmPassword: undefined }));
                  }
                }}
                error={fieldErrors.confirmPassword}
                autoComplete="new-password"
                placeholder="Re-enter your password"
                disabled={isSubmitting}
              />

              <div className="d-grid mt-4">
                <PrimaryButton type="submit" disabled={isSubmitting}>
                  {isSubmitting ? <LoadingSpinner label="Creating account..." /> : "Sign up"}
                </PrimaryButton>
              </div>
            </form>

            <div className="mt-4 pt-3 border-top text-center small text-muted">
              Already have an account?{" "}
              <Link to="/login" className="fw-semibold text-decoration-none">
                Log in
              </Link>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
