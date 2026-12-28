import axios from "axios";
import { fireEvent, render, waitFor } from "@testing-library/svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MfaChallenge } from "$lib/auth-sdk/types";
import { router } from "$lib/router.svelte";
import { authStore } from "$lib/stores/auth.svelte";

import Login from "./Login.svelte";
import { approvalUrl, parseDeviceApproval } from "$lib/auth-sdk/device-approval";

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
    // The public SDK configuration is read with bare fetch. Default: unavailable.
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("offline"));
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

  const AUTH_BASE = window.location.origin;

  function publicConfig(
    methods: string[],
    nativeClient: string | null = "native",
    standaloneClient: string | null = "html",
  ): void {
    vi.mocked(globalThis.fetch).mockImplementation(async () =>
      new Response(
        JSON.stringify({
          methods,
          loginBase: null,
          standaloneDevice: standaloneClient ? { clientId: standaloneClient, scope: "read" } : null,
          nativeDevice: nativeClient ? { clientId: nativeClient, scope: "read" } : null,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
  }

  function visit(query: string): void {
    window.history.pushState({}, "", `/login${query}`);
  }

  async function signIn(view: {
    getByLabelText: (label: string) => HTMLElement;
    getByRole: (role: string, options: { name: string }) => HTMLElement;
  }): Promise<void> {
    await fireEvent.input(view.getByLabelText("Username"), { target: { value: "alice" } });
    await fireEvent.input(view.getByLabelText("Password"), { target: { value: "secret" } });
    await fireEvent.click(view.getByRole("button", { name: "Sign In" }));
  }

  it("parses a single code and enabled provider and refuses everything else", () => {
    const methods = ["basic", "azure"] as const;
    const parse = (query: string) => parseDeviceApproval(query, [...methods]);

    expect(parse("?user_code=BCDF-GHJK")).toEqual({ userCode: "BCDF-GHJK", provider: null });
    expect(parse("?user_code=BCDF&provider=azure")).toEqual({ userCode: "BCDF", provider: "azure" });
    for (const query of [
      "",
      "?user_code=",
      "?user_code=BCDF&user_code=GHJK",
      "?user_code=https%3A%2F%2Fevil.example",
      "?user_code=BC%20DF",
      `?user_code=${"B".repeat(33)}`,
      "?user_code=BCDF&provider=adfs",
      "?user_code=BCDF&provider=google",
      "?user_code=BCDF&provider=",
      "?user_code=BCDF&provider=azure&provider=azure",
    ]) {
      expect(parse(query), query).toBeNull();
    }
  });

  it("builds fixed auth-origin continuations", () => {
    const trusted = { authBase: "https://auth.example/base" } as Parameters<typeof approvalUrl>[0];

    expect(approvalUrl(trusted, { userCode: "BCDF", provider: null }).href).toBe(
      "https://auth.example/base/oauth2/device?user_code=BCDF",
    );
    expect(approvalUrl(trusted, { userCode: "BCDF", provider: "adfs" }).href).toBe(
      "https://auth.example/base/oauth2/login?provider=adfs&device_user_code=BCDF",
    );
  });

  it("continues a password approval to the fixed upstream page, ignoring ?next, without pairing again", async () => {
    publicConfig(["basic", "device", "azure"]);
    vi.spyOn(axios, "get").mockResolvedValue({
      data: { google: { name: "g", uri: "/auth/google", description: "Sign in with Google", external: true, headers: {} } },
    });
    vi.spyOn(authStore, "login").mockResolvedValue({ success: true });
    visit("?user_code=BCDF-GHJK&next=https%3A%2F%2Fevil.example&redirect_uri=https%3A%2F%2Fevil.example");
    const redirect = vi.fn();

    const view = render(Login, { props: { redirect } });
    expect(view.getByTestId("approval-code").textContent).toBe("BCDF-GHJK");
    await waitFor(() => expect(axios.get).toHaveBeenCalled());
    await signIn(view);

    await waitFor(() => expect(redirect).toHaveBeenCalledWith(`${AUTH_BASE}/oauth2/device?user_code=BCDF-GHJK`));
    expect(router.path).toBe("/login");
    expect(view.queryByTestId("device-signin")).toBeNull();
    expect(view.queryByTestId("provider-buttons")).toBeNull();
  });

  it("continues to the upstream approval page after MFA", async () => {
    vi.spyOn(authStore, "login").mockResolvedValue({
      success: false,
      mfa: { challenge: "c", providers: ["totp"], preferred: "totp", expiresAt: Date.now() + 60_000 },
    });
    vi.spyOn(authStore, "completeMfa").mockResolvedValue({ success: true });
    visit("?user_code=BCDF");
    const redirect = vi.fn();

    const view = render(Login, { props: { redirect } });
    await signIn(view);
    await fireEvent.input(await view.findByRole("textbox", { name: "Authenticator code" }), {
      target: { value: "123456" },
    });
    await fireEvent.click(view.getByRole("button", { name: "Verify" }));

    await waitFor(() => expect(redirect).toHaveBeenCalledWith(`${AUTH_BASE}/oauth2/device?user_code=BCDF`));
  });

  it.each([
    ["azure", "Continue with Microsoft Azure"],
    ["adfs", "Continue with ADFS"],
  ])("offers only the fixed %s continuation for a selected provider", async (provider, label) => {
    publicConfig(["basic", "device", "azure", "adfs"]);
    visit(`?user_code=BCDF&provider=${provider}`);

    const view = render(Login);
    const link = await view.findByRole("link", { name: label });

    expect(link.getAttribute("href")).toBe(
      `${AUTH_BASE}/oauth2/login?provider=${provider}&device_user_code=BCDF`,
    );
    expect(view.getByTestId("approval-code").textContent).toBe("BCDF");
    expect(view.queryByLabelText("Password")).toBeNull();
    expect(view.queryByTestId("device-signin")).toBeNull();
  });

  it.each([
    "?user_code=BCDF&provider=adfs",
    "?user_code=BCDF&user_code=GHJK",
    "?user_code=%2F%2Fevil.example",
  ])("refuses the verification link %s and never redirects or pairs", async (query) => {
    publicConfig(["basic", "device", "azure"]);
    vi.spyOn(authStore, "login").mockResolvedValue({ success: true });
    visit(query);
    const redirect = vi.fn();

    const view = render(Login, { props: { redirect } });
    expect((await view.findByRole("alert")).textContent).toContain("verification link is not valid");
    expect(view.queryByTestId("approval-code")).toBeNull();
    expect(view.queryByTestId("device-signin")).toBeNull();
    await signIn(view);

    await waitFor(() => expect(router.path).toBe("/agents"));
    expect(redirect).not.toHaveBeenCalled();
  });

  it("offers native device initiation only with a dedicated client", async () => {
    publicConfig(["basic", "device", "azure"]);
    const view = render(Login);

    expect(await view.findByRole("button", { name: "Sign in with another device" })).toBeTruthy();
    expect(view.getByRole("button", { name: "Device sign-in with Microsoft Azure" })).toBeTruthy();
    expect(view.queryByRole("button", { name: "Device sign-in with ADFS" })).toBeNull();
    expect(view.getByLabelText("Password")).toBeTruthy();
  });

  it("offers federated device sign-in when only the native client is configured", async () => {
    publicConfig(["basic", "azure"], "native", null);
    const view = render(Login);

    expect(await view.findByRole("button", { name: "Sign in with another device" })).toBeTruthy();
    expect(view.getByRole("button", { name: "Device sign-in with Microsoft Azure" })).toBeTruthy();
    expect(view.queryByRole("button", { name: "Device sign-in with ADFS" })).toBeNull();
  });

  it("accepts a federated approval link when only the native client is configured", async () => {
    publicConfig(["basic", "azure"], "native", null);
    visit("?user_code=BCDF&provider=azure");

    const view = render(Login);
    const link = await view.findByRole("link", { name: "Continue with Microsoft Azure" });

    expect(link.getAttribute("href")).toBe(`${AUTH_BASE}/oauth2/login?provider=azure&device_user_code=BCDF`);
  });

  it("hides native device initiation without a dedicated client", async () => {
    publicConfig(["basic", "device"], null);
    const view = render(Login);

    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(view.queryByTestId("device-signin")).toBeNull();
  });
});
