import axios from "axios";
import { fireEvent, render, waitFor } from "@testing-library/svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MfaChallenge } from "$lib/auth-sdk/types";
import { router } from "$lib/router.svelte";
import { authStore } from "$lib/stores/auth.svelte";

import Login from "./Login.svelte";

describe("Login", () => {
  beforeEach(() => {
    localStorage.clear();
    window.history.pushState({}, "", "/login");
    router.path = "/login";
    // Login.svelte's onMount discovery call deliberately bypasses `apiClient`
    // (see Login.svelte's comment: routing /api/v1/auth/methods through the
    // shared 401 interceptor corrupts `?next=` before the form ever mounts)
    // and calls bare `axios.get` instead — mock that directly so it never
    // hits the network in tests. Default: no providers discovered.
    vi.spyOn(axios, "get").mockResolvedValue({ data: {} });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("submits credentials and navigates to the ?next target on success", async () => {
    const login = vi.spyOn(authStore, "login").mockResolvedValue({ success: true });

    window.history.pushState({}, "", "/login?next=%2Fadmin%2Fdashboard");

    const { getByLabelText, getByRole } = render(Login);

    await fireEvent.input(getByLabelText("Username"), { target: { value: "alice" } });
    await fireEvent.input(getByLabelText("Password"), { target: { value: "secret" } });
    await fireEvent.click(getByRole("button", { name: /sign in/i }));

    await waitFor(() => expect(login).toHaveBeenCalledWith("alice", "secret"));
    await waitFor(() => expect(router.path).toBe("/admin/dashboard"));
  });

  it("submits credentials and navigates to the agent list when there is no ?next", async () => {
    vi.spyOn(authStore, "login").mockResolvedValue({ success: true });

    const { getByLabelText, getByRole } = render(Login);
    await fireEvent.input(getByLabelText("Username"), { target: { value: "alice" } });
    await fireEvent.input(getByLabelText("Password"), { target: { value: "secret" } });
    await fireEvent.click(getByRole("button", { name: /sign in/i }));

    await waitFor(() => expect(router.path).toBe("/agents"));
  });

  it("renders the server's JSON error message inline on failure", async () => {
    vi.spyOn(authStore, "login").mockResolvedValue({
      success: false,
      error: "Invalid credentials",
    });

    const { getByLabelText, getByRole, findByRole } = render(Login);
    await fireEvent.input(getByLabelText("Username"), { target: { value: "alice" } });
    await fireEvent.input(getByLabelText("Password"), { target: { value: "wrong" } });
    await fireEvent.click(getByRole("button", { name: /sign in/i }));

    const alert = await findByRole("alert");
    expect(alert.textContent).toBe("Invalid credentials");
  });

  it("shows readable text for a refusal code", async () => {
    vi.spyOn(authStore, "login").mockResolvedValue({ success: false, error: "bad_credentials" });

    const { getByLabelText, getByRole, findByRole } = render(Login);
    await fireEvent.input(getByLabelText("Username"), { target: { value: "alice" } });
    await fireEvent.input(getByLabelText("Password"), { target: { value: "wrong" } });
    await fireEvent.click(getByRole("button", { name: /sign in/i }));

    expect((await findByRole("alert")).textContent?.trim()).toBe("The username or password was not accepted.");
  });

  it("completes an offered MFA challenge and preserves the original ?next target", async () => {
    const challenge: MfaChallenge = {
      challenge: "challenge-1",
      providers: ["totp", "backup"],
      preferred: "totp",
      expiresAt: Date.now() + 60_000,
    };
    vi.spyOn(authStore, "login").mockResolvedValue({ success: false, mfa: challenge });
    const complete = vi.spyOn(authStore, "completeMfa").mockResolvedValue({ success: true });
    window.history.pushState({}, "", "/login?next=%2Fadmin%2Fdashboard");

    const { getByLabelText, getByRole, findByRole } = render(Login);
    await fireEvent.input(getByLabelText("Username"), { target: { value: "alice" } });
    await fireEvent.input(getByLabelText("Password"), { target: { value: "secret" } });
    await fireEvent.click(getByRole("button", { name: /sign in/i }));

    const code = await findByRole("textbox", { name: "Authenticator code" });
    expect(getByRole("button", { name: "Backup code" })).toBeTruthy();
    expect(() => getByRole("button", { name: "Email" })).toThrow();
    await fireEvent.input(code, { target: { value: "123456" } });
    await fireEvent.click(getByRole("button", { name: "Verify" }));

    await waitFor(() => expect(complete).toHaveBeenCalledWith(challenge, "totp", "123456"));
    await waitFor(() => expect(router.path).toBe("/admin/dashboard"));
  });

  it("cancels MFA, clears the code, and returns to a cleared password form", async () => {
    vi.spyOn(authStore, "login").mockResolvedValue({
      success: false,
      mfa: {
        challenge: "challenge-2",
        providers: ["backup"],
        preferred: "backup",
        expiresAt: Date.now() + 60_000,
      },
    });

    const { getByLabelText, getByRole, findByLabelText, queryByLabelText } = render(Login);
    await fireEvent.input(getByLabelText("Username"), { target: { value: "alice" } });
    await fireEvent.input(getByLabelText("Password"), { target: { value: "secret" } });
    await fireEvent.click(getByRole("button", { name: /sign in/i }));
    await fireEvent.input(await findByLabelText("Backup code"), { target: { value: "backup-1" } });
    await fireEvent.click(getByRole("button", { name: "Cancel" }));

    expect(queryByLabelText("Backup code")).toBeNull();
    expect((getByLabelText("Password") as HTMLInputElement).value).toBe("");
    expect(router.path).toBe("/login");
  });

  it("keeps the original email deadline after resend and clears the expired challenge", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2030-01-01T00:00:00Z"));
    try {
      const challenge: MfaChallenge = {
        challenge: "challenge-3",
        providers: ["email"],
        preferred: "email",
        expiresAt: Date.now() + 1_000,
      };
      vi.spyOn(authStore, "login").mockResolvedValue({ success: false, mfa: challenge });
      const resend = vi.spyOn(authStore, "resendMfa").mockResolvedValue({
        success: false,
        mfa: { ...challenge, expiresAt: Date.now() + 60_000 },
      });

      const { getByLabelText, getByRole, queryByLabelText } = render(Login);
      await fireEvent.input(getByLabelText("Username"), { target: { value: "alice" } });
      await fireEvent.input(getByLabelText("Password"), { target: { value: "secret" } });
      await fireEvent.click(getByRole("button", { name: /sign in/i }));
      await vi.advanceTimersByTimeAsync(0);

      await fireEvent.input(getByLabelText("Email code"), { target: { value: "654321" } });
      await fireEvent.click(getByRole("button", { name: "Send a new code" }));
      await vi.advanceTimersByTimeAsync(0);
      expect(resend).toHaveBeenCalledWith(challenge);
      expect((getByLabelText("Email code") as HTMLInputElement).value).toBe("");

      await vi.advanceTimersByTimeAsync(1_001);
      expect(queryByLabelText("Email code")).toBeNull();
      expect(getByLabelText("Password")).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });

  it("renders discovered providers from GET /api/v1/auth/methods", async () => {
    vi.spyOn(axios, "get").mockResolvedValue({
      data: {
        basic: {
          name: "BasicAuth",
          uri: "/api/v1/login",
          description: "Username/password",
          icon: "",
          external: false,
          headers: { "x-auth-method": "BasicAuth" },
        },
        google: {
          name: "GoogleAuth",
          uri: "/auth/google",
          description: "Sign in with Google",
          icon: "",
          external: true,
          headers: { "x-auth-method": "GoogleAuth" },
        },
      },
    });

    const { findByText, getByLabelText } = render(Login);

    expect(await findByText("Sign in with Google")).toBeTruthy();
    // BasicAuth form is always present regardless of discovery.
    expect(getByLabelText("Username")).toBeTruthy();
  });

  it("falls back to the BasicAuth form alone when discovery fails", async () => {
    vi.spyOn(axios, "get").mockRejectedValue(new Error("network down"));

    const { getByLabelText, queryByTestId } = render(Login);

    await waitFor(() => expect(getByLabelText("Username")).toBeTruthy());
    expect(queryByTestId("provider-buttons")).toBeNull();
  });

  it("keeps plain autocomplete=username while passkeys are unavailable (AC01)", () => {
    const { getByLabelText } = render(Login);
    expect(getByLabelText("Username").getAttribute("autocomplete")).toBe("username");
  });

  it("never renders the PasskeyAuth discovery entry as a provider button", async () => {
    vi.spyOn(axios, "get").mockResolvedValue({
      data: {
        passkey: {
          name: "PasskeyAuth",
          uri: "/api/v1/login",
          description: "Passkey (WebAuthn) authentication",
          icon: "",
          external: false,
          headers: { "x-auth-method": "PasskeyAuth" },
        },
      },
    });
    const { queryByText, queryByTestId } = render(Login);
    await waitFor(() => expect(axios.get).toHaveBeenCalled());
    expect(queryByText("Passkey (WebAuthn) authentication")).toBeNull();
    expect(queryByTestId("provider-buttons")).toBeNull();
  });
});
