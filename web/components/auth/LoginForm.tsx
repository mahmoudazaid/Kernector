"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api/errors";
import { safeNextPath } from "@/lib/auth/safe-next-path";
import { useAuth } from "@/lib/auth/use-auth";

function PasswordVisibilityIcon({ visible }: { visible: boolean }) {
  if (visible) {
    return (
      <svg
        className="kern-credential-mask__action-icon"
        viewBox="0 0 16 16"
        aria-hidden="true"
        focusable="false"
      >
        <path
          d="M2.2 2.2 13.8 13.8M6.7 6.9A2 2 0 0 0 9.1 9.3M4.1 4.4C2.9 5.2 2 6.3 1.5 8c1.1 3.1 3.8 5 6.5 5 1.2 0 2.4-.4 3.5-1.1M7.1 4.1c.3-.1.6-.1.9-.1 2.7 0 5.4 1.9 6.5 5-.3.9-.8 1.7-1.4 2.4"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.4"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }

  return (
    <svg
      className="kern-credential-mask__action-icon"
      viewBox="0 0 16 16"
      aria-hidden="true"
      focusable="false"
    >
      <path
        d="M1.5 8c1.1-3.1 3.8-5 6.5-5s5.4 1.9 6.5 5c-1.1 3.1-3.8 5-6.5 5S2.6 11.1 1.5 8Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <circle
        cx="8"
        cy="8"
        r="2.1"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.4"
      />
    </svg>
  );
}

export function LoginForm() {
  const { signIn } = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const usernameRef = useRef<HTMLInputElement>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (error && !pending) {
      usernameRef.current?.focus();
    }
  }, [error, pending]);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      await signIn(username, password);
      router.replace(
        safeNextPath(searchParams.get("next"), window.location.origin),
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setError("Invalid username or password");
      } else if (err instanceof ApiError && err.status === 403) {
        setError("Sign-in is not allowed from this origin.");
      } else {
        setError("Sign-in failed. Please try again.");
      }
      setPassword("");
      setShowPassword(false);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="kern-login">
      <header className="kern-login-header">
        <h1 id="login-heading" className="kern-login-title">
          Sign in
        </h1>
        <p className="kern-login-lead" id="login-lead">
          Enter your Kernector username and password.
        </p>
      </header>

      <form
        className="kern-login-form"
        onSubmit={onSubmit}
        aria-labelledby="login-heading"
        aria-describedby="login-lead"
        noValidate
      >
        <fieldset
          className="kern-settings-fieldset kern-login-panel"
          aria-label="Sign-in credentials"
        >
          <div className="kern-settings-stack">
            <div className="kern-settings-field">
              <label htmlFor="login-username">Username</label>
              <input
                ref={usernameRef}
                id="login-username"
                className="kern-settings-input"
                name="username"
                type="text"
                autoComplete="username"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                inputMode="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                autoFocus
                disabled={pending}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? "login-error" : undefined}
              />
            </div>

            <div className="kern-settings-field">
              <label htmlFor="login-password">Password</label>
              <div className="kern-credential-mask-field">
                <input
                  id="login-password"
                  className="kern-settings-input kern-credential-mask-input"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  spellCheck={false}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  disabled={pending}
                  aria-invalid={error ? true : undefined}
                  aria-describedby={error ? "login-error" : undefined}
                />
                <button
                  type="button"
                  className="kern-credential-mask__action"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  disabled={pending}
                  onClick={() => setShowPassword((current) => !current)}
                >
                  <PasswordVisibilityIcon visible={showPassword} />
                </button>
              </div>
            </div>
          </div>

          {error ? (
            <p id="login-error" className="kern-login-error" role="alert">
              {error}
            </p>
          ) : null}

          <Button type="submit" disabled={pending} aria-busy={pending}>
            {pending ? "Signing in…" : "Sign in"}
          </Button>
        </fieldset>
      </form>
    </div>
  );
}
