import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LoginForm } from "@/components/auth/LoginForm";
import { ApiError } from "@/lib/api/errors";

const signIn = vi.fn();
const replace = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/lib/auth/use-auth", () => ({
  useAuth: () => ({ signIn }),
}));

describe("LoginForm", () => {
  beforeEach(() => {
    signIn.mockReset();
    replace.mockReset();
  });

  it("renders Instrument credentials panel with show-password control", () => {
    render(<LoginForm />);

    expect(
      screen.getByRole("heading", { name: "Sign in", level: 1 }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Enter your Kernector username and password."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("group", { name: "Sign-in credentials" }),
    ).toBeInTheDocument();

    const username = screen.getByLabelText("Username");
    expect(username).toHaveAttribute("spellcheck", "false");
    expect(username).toHaveAttribute("autocomplete", "username");

    const password = screen.getByLabelText("Password");
    expect(password).toHaveAttribute("type", "password");
    expect(password).toHaveAttribute("autocomplete", "current-password");

    expect(
      screen.getByRole("button", { name: "Show password" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Sign in" }),
    ).toBeInTheDocument();
  });

  it("toggles password visibility", async () => {
    const user = userEvent.setup();
    render(<LoginForm />);

    await user.type(screen.getByLabelText("Password"), "secret");
    await user.click(screen.getByRole("button", { name: "Show password" }));

    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "text");
    expect(
      screen.getByRole("button", { name: "Hide password" }),
    ).toHaveAttribute("aria-pressed", "true");

    await user.click(screen.getByRole("button", { name: "Hide password" }));
    expect(screen.getByLabelText("Password")).toHaveAttribute(
      "type",
      "password",
    );
  });

  it("keeps the primary action inside the credentials panel", () => {
    render(<LoginForm />);
    const panel = screen.getByRole("group", { name: "Sign-in credentials" });
    expect(panel).toContainElement(
      screen.getByRole("button", { name: "Sign in" }),
    );
  });

  it("shows an inline alert and clears the password on auth failure", async () => {
    const user = userEvent.setup();
    signIn.mockRejectedValueOnce(
      new ApiError({
        status: 401,
        title: "Unauthorized",
        detail: "Invalid credentials",
        code: "unauthorized",
      }),
    );
    render(<LoginForm />);

    await user.type(screen.getByLabelText("Username"), "alice");
    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Invalid username or password",
    );
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(screen.getByLabelText("Username")).toHaveFocus();
  });
});
