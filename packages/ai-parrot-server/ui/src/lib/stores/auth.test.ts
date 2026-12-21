import axios from "axios";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import apiClient from "$lib/api/http";
import type { MfaChallenge } from "$lib/auth-sdk/types";

import { AuthStore } from "./auth.svelte";

const NOW = 1_800_000_000_000;

function mockJsonResponse(status: number, body: unknown): ReturnType<typeof vi.spyOn> {
  return vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    }),
  );
}

describe("AuthStore", () => {
  beforeEach(() => {
    localStorage.clear();
    window.history.pushState({}, "", "/admin/dashboard");
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("login() uses the public BasicAuth transport and stores the final envelope", async () => {
    const responseData = { token: "abc123", username: "alice", superuser: false };
    const fetchSpy = mockJsonResponse(200, responseData);
    const postSpy = vi.spyOn(apiClient, "post");

    const store = new AuthStore();
    const result = await store.login("alice", "secret");

    expect(result).toEqual({ success: true });
    expect(postSpy).not.toHaveBeenCalled();
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${window.location.origin}/api/v1/login`);
    expect(init).toMatchObject({ method: "POST", credentials: "include", redirect: "manual" });
    expect(init.headers).toEqual({
      "Content-Type": "application/json",
      "X-Auth-Method": "BasicAuth",
    });
    expect(JSON.parse(String(init.body))).toEqual({ username: "alice", password: "secret" });
    expect(store.token).toBe("abc123");
    expect(store.user).toEqual(responseData);
    expect(localStorage.getItem("ai_parrot_token")).toBe("abc123");
    expect(JSON.parse(localStorage.getItem("ai_parrot_session")!)).toEqual(responseData);
    expect(store.isAuthenticated).toBe(true);
  });

  it("loginWithPasskey() posts with X-Auth-Method: PasskeyAuth via bare axios and stores the same keys", async () => {
    const envelope = { token: "pk-1", username: "alice", auth_method: "passkey", mfa: true };
    const bare = vi.spyOn(axios, "post").mockResolvedValue({ data: envelope });
    const client = vi.spyOn(apiClient, "post");

    const store = new AuthStore();
    const result = await store.loginWithPasskey("chal-1", {
      id: "Y3JlZA",
      rawId: "Y3JlZA",
      type: "public-key",
      clientExtensionResults: {},
      response: {},
    });

    expect(result).toEqual({ success: true });
    expect(client).not.toHaveBeenCalled();
    expect(bare.mock.calls[0][2]).toMatchObject({ headers: { "X-Auth-Method": "PasskeyAuth" } });
    expect(localStorage.getItem("ai_parrot_token")).toBe("pk-1");
    expect(JSON.parse(localStorage.getItem("ai_parrot_session")!)).toEqual(envelope);
    expect(store.authMethod).toBe("passkey");
  });

  it("loginWithPasskey() leaves storage untouched and does not handle a failed ceremony", async () => {
    const existingEnvelope = { token: "existing-token", username: "alice" };
    localStorage.setItem("ai_parrot_token", existingEnvelope.token);
    localStorage.setItem("ai_parrot_session", JSON.stringify(existingEnvelope));
    vi.spyOn(axios, "post").mockRejectedValue({ response: { data: { reason: "Challenge expired" } } });
    const store = new AuthStore();
    const handle401 = vi.spyOn(store, "handle401");

    const result = await store.loginWithPasskey("chal-1", {
      id: "Y3JlZA",
      rawId: "Y3JlZA",
      type: "public-key",
      clientExtensionResults: {},
      response: {},
    });

    expect(result).toEqual({ success: false, error: "Challenge expired" });
    expect(localStorage.getItem("ai_parrot_token")).toBe(existingEnvelope.token);
    expect(JSON.parse(localStorage.getItem("ai_parrot_session")!)).toEqual(existingEnvelope);
    expect(handle401).not.toHaveBeenCalled();
  });

  it("authMethod is null for a BasicAuth envelope without auth_method", async () => {
    mockJsonResponse(200, { token: "abc123", username: "alice" });

    const store = new AuthStore();
    await store.login("alice", "secret");

    expect(store.authMethod).toBeNull();
  });

  it("login() surfaces the shared client's safe refusal reason", async () => {
    mockJsonResponse(401, { error: "invalid_credentials", message: "unsafe raw detail" });

    const store = new AuthStore();
    const result = await store.login("alice", "wrong");

    expect(result).toEqual({ success: false, error: "bad_credentials" });
    expect(store.token).toBeNull();
    expect(localStorage.getItem("ai_parrot_token")).toBeNull();
  });

  it("login() returns an MFA challenge without clearing an unrelated session", async () => {
    vi.useFakeTimers({ now: NOW });
    const existingEnvelope = { token: "existing-token", username: "existing-user" };
    localStorage.setItem("ai_parrot_token", existingEnvelope.token);
    localStorage.setItem("ai_parrot_session", JSON.stringify(existingEnvelope));
    mockJsonResponse(401, {
      mfa_required: true,
      challenge: "challenge-1",
      providers: ["totp", "email"],
      preferred: "totp",
      expires_in: 300,
    });

    const store = new AuthStore();
    const handle401 = vi.spyOn(store, "handle401");
    const result = await store.login("alice", "secret");

    expect(result).toEqual({
      success: false,
      mfa: {
        challenge: "challenge-1",
        providers: ["totp", "email"],
        preferred: "totp",
        expiresAt: NOW + 300_000,
      },
    });
    expect(store.token).toBe(existingEnvelope.token);
    expect(store.user).toEqual(existingEnvelope);
    expect(localStorage.getItem("ai_parrot_token")).toBe(existingEnvelope.token);
    expect(JSON.parse(localStorage.getItem("ai_parrot_session")!)).toEqual(existingEnvelope);
    expect(handle401).not.toHaveBeenCalled();
  });

  it("completeMfa() verifies through the public transport and stores the final envelope", async () => {
    const challenge: MfaChallenge = {
      challenge: "challenge-1",
      providers: ["totp", "backup"],
      preferred: "totp",
      expiresAt: Date.now() + 300_000,
    };
    const responseData = { token: "mfa-token", username: "alice", mfa: true };
    const fetchSpy = mockJsonResponse(200, responseData);
    const postSpy = vi.spyOn(apiClient, "post");

    const store = new AuthStore();
    const result = await store.completeMfa(challenge, "totp", "123456");

    expect(result).toEqual({ success: true });
    expect(postSpy).not.toHaveBeenCalled();
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${window.location.origin}/auth/mfa/verify`);
    expect(init.credentials).toBe("include");
    expect(JSON.parse(String(init.body))).toEqual({
      challenge: "challenge-1",
      provider: "totp",
      code: "123456",
    });
    expect(store.token).toBe("mfa-token");
    expect(store.user).toEqual(responseData);
    expect(localStorage.getItem("ai_parrot_token")).toBe("mfa-token");
    expect(JSON.parse(localStorage.getItem("ai_parrot_session")!)).toEqual(responseData);
  });

  it("resendMfa() preserves the challenge deadline and stored session", async () => {
    vi.useFakeTimers({ now: NOW });
    const challenge: MfaChallenge = {
      challenge: "challenge-1",
      providers: ["email"],
      preferred: "email",
      expiresAt: NOW + 300_000,
    };
    const existingEnvelope = { token: "existing-token", username: "existing-user" };
    localStorage.setItem("ai_parrot_token", existingEnvelope.token);
    localStorage.setItem("ai_parrot_session", JSON.stringify(existingEnvelope));
    const fetchSpy = mockJsonResponse(202, { expires_in: 900 });

    const store = new AuthStore();
    const result = await store.resendMfa(challenge);

    expect(result).toEqual({ success: false, mfa: challenge });
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${window.location.origin}/auth/mfa/challenge`);
    expect(JSON.parse(String(init.body))).toEqual({ challenge: "challenge-1" });
    expect(result.success === false && result.mfa?.expiresAt).toBe(NOW + 300_000);
    expect(store.token).toBe(existingEnvelope.token);
    expect(store.user).toEqual(existingEnvelope);
    expect(localStorage.getItem("ai_parrot_token")).toBe(existingEnvelope.token);
    expect(JSON.parse(localStorage.getItem("ai_parrot_session")!)).toEqual(existingEnvelope);
  });

  it("logout() calls GET /api/v1/logout and clears storage", async () => {
    localStorage.setItem("ai_parrot_token", "abc123");
    localStorage.setItem("ai_parrot_session", JSON.stringify({ token: "abc123" }));
    const getSpy = vi.spyOn(apiClient, "get").mockResolvedValue({ data: {} });

    const store = new AuthStore();
    store.token = "abc123";
    store.user = { token: "abc123" };

    await store.logout();

    expect(getSpy).toHaveBeenCalledWith("/api/v1/logout");
    expect(store.token).toBeNull();
    expect(store.user).toBeNull();
    expect(localStorage.getItem("ai_parrot_token")).toBeNull();
    expect(localStorage.getItem("ai_parrot_session")).toBeNull();
  });

  it("logout() still clears local storage when the server call fails", async () => {
    localStorage.setItem("ai_parrot_token", "abc123");
    vi.spyOn(apiClient, "get").mockRejectedValue(new Error("network down"));

    const store = new AuthStore();
    store.token = "abc123";

    await store.logout();

    expect(store.token).toBeNull();
    expect(localStorage.getItem("ai_parrot_token")).toBeNull();
  });

  it("handle401() clears storage and routes to login preserving the intended path", async () => {
    localStorage.setItem("ai_parrot_token", "abc123");
    localStorage.setItem("ai_parrot_session", JSON.stringify({ token: "abc123" }));
    window.history.pushState({}, "", "/admin/dashboard");

    const { router } = await import("$lib/router.svelte");
    router.path = "/admin/dashboard";

    const store = new AuthStore();
    store.token = "abc123";

    store.handle401();

    expect(store.token).toBeNull();
    expect(localStorage.getItem("ai_parrot_token")).toBeNull();
    expect(router.path).toBe(
      `/login?next=${encodeURIComponent("/admin/dashboard")}`,
    );
  });
});
