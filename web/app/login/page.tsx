import { Suspense } from "react";
import { LoginForm } from "@/components/auth/LoginForm";
import { LoadingState } from "@/components/states/LoadingState";

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <div aria-busy="true">
          <div className="kern-content-state">
            <LoadingState label="Loading sign in" />
          </div>
        </div>
      }
    >
      <div className="kern-page kern-login-page">
        <LoginForm />
      </div>
    </Suspense>
  );
}
