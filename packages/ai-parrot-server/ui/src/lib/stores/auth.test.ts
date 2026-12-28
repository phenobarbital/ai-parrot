import axios from "axios";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import apiClient from "$lib/api/http";
import type { DeviceTokens } from "$lib/auth-sdk/device-client";
import type { DeviceController } from "$lib/auth-sdk/device-provider";
import type { DeviceProfile, MfaChallenge, ResolvedAuthConfig } from "$lib/auth-sdk/types";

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
        username: "alice",
        expiresAt: NOW + 300_000,
      },
    });
    expect(store.token).toBe(existingEnvelope.token);
    expect(store.user).toEqual(existingEnvelope);
    expect(localStorage.getItem("ai_parrot_token")).toBe(existingEnvelope.token);
    expect(JSON.parse(localStorage.getItem("ai_parrot_session")!)).toEqual(existingEnvelope);
    expect(handle401).not.toHaveBeenCalled();
  });

  it("completeMfa() stores nothing when the step was cancelled while verifying", async () => {
    const store = new AuthStore();
    mockJsonResponse(200, { token: "late-token" });
    const challenge = {
      challenge: "c1",
      providers: ["totp" as const],
      preferred: "totp",
      expiresAt: Date.now() + 60_000,
    };

    const pending = store.completeMfa(challenge, "totp", "123456");
    store.cancelMfa();

    expect((await pending).success).toBe(false);
    expect(store.token).toBeNull();
    expect(localStorage.getItem("ai_parrot_token")).toBeNull();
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

describe("AuthStore native device session", () => {
  const profile: DeviceProfile = { clientId: "native-client", scope: "read" };
  const base = window.location.origin;
  const authConfig: ResolvedAuthConfig = {
    apiBase: base,
    authBase: base,
    loginBase: base,
    agentApiBase: base,
    agent: null,
    methods: ["basic", "device"],
    method: null,
    standaloneDevice: null,
    nativeDevice: profile,
    parentOrigin: null,
  };
  const claims = { sub: "42", username: "alice", amr: ["pwd"], superuser: true, groups: ["admin"] };

  function grant(accessToken = "access-1", refreshToken: string | null = "refresh-1"): DeviceTokens {
    return { accessToken, refreshToken, expiresAt: Date.now() + 600_000 };
  }

  function fakeController(initial: DeviceTokens) {
    let held: DeviceTokens | null = initial;
    return {
      start: vi.fn(),
      refresh: vi.fn(async () => {
        held = grant("access-2", "refresh-2");
        return held;
      }),
      current: vi.fn(() => held),
      cancel: vi.fn(),
      signOut: vi.fn(async () => {
        held = null;
      }),
    } satisfies DeviceController;
  }

  function mockFetch(userinfo: unknown = claims, status = 200) {
    return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/oauth2/userinfo")) {
        return new Response(JSON.stringify(userinfo), { status });
      }
      if (url.endsWith("/sdk/auth/v1/config.json")) {
        return new Response(
          JSON.stringify({ methods: ["basic", "device"], loginBase: null, nativeDevice: profile }),
        );
      }
      return new Response("{}");
    });
  }

  function revoked(spy: ReturnType<typeof mockFetch>): string[] {
    return spy.mock.calls
      .filter(([input]) => String(input).endsWith("/oauth2/revoke"))
      .map(([, init]) => new URLSearchParams(String(init?.body)).get("token")!);
  }

  async function adopted(tokens = grant()) {
    const controller = fakeController(tokens);
    const store = new AuthStore();
    expect(await store.adoptDeviceSession(tokens, controller, authConfig, profile)).toEqual({
      success: true,
    });
    return { store, controller };
  }

  beforeEach(() => {
    localStorage.clear();
    vi.useFakeTimers({ now: NOW });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.clearAllTimers();
    vi.useRealTimers();
  });

  it("validates userinfo and persists only the access token and verified envelope", async () => {
    const fetchSpy = mockFetch();
    const { store } = await adopted();

    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${base}/oauth2/userinfo`);
    expect(init).toMatchObject({ credentials: "omit", redirect: "error" });
    expect(init.headers).toMatchObject({ Authorization: "Bearer access-1" });
    expect(localStorage.getItem("ai_parrot_token")).toBe("access-1");
    expect(JSON.parse(localStorage.getItem("ai_parrot_session")!)).toEqual({
      token: "access-1",
      auth_method: "device",
      sub: "42",
      user_id: 42,
      username: "alice",
      amr: ["pwd"],
      device: { expiresAt: NOW + 600_000, clientId: "native-client", authBase: base, subject: "42" },
    });
    expect(JSON.stringify({ ...localStorage })).not.toContain("refresh-1");
    expect(store.authMethod).toBe("device");
  });

  it.each([
    ["a missing sub", { username: "alice" }, 200],
    ["a refused bearer", { error: "invalid_token" }, 401],
  ])("writes nothing and revokes the grant on %s", async (_name, body, status) => {
    const fetchSpy = mockFetch(body, status);
    const tokens = grant();
    const store = new AuthStore();

    const result = await store.adoptDeviceSession(tokens, fakeController(tokens), authConfig, profile);

    expect(result).toEqual({ success: false, error: "unknown" });
    expect(localStorage.getItem("ai_parrot_token")).toBeNull();
    expect(store.token).toBeNull();
    expect(revoked(fetchSpy)).toEqual(["refresh-1", "access-1"]);
  });

  it("refuses a profile that is not the configured native client", async () => {
    const fetchSpy = mockFetch();
    const tokens = grant();
    const store = new AuthStore();

    const result = await store.adoptDeviceSession(tokens, fakeController(tokens), authConfig, {
      clientId: "other",
      scope: "read",
    });

    expect(result.success).toBe(false);
    expect(fetchSpy.mock.calls.some(([url]) => String(url).endsWith("/userinfo"))).toBe(false);
    expect(store.token).toBeNull();
  });

  it("does not let a superseded adoption overwrite an ordinary login", async () => {
    let answer!: (response: Response) => void;
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/oauth2/userinfo")) {
        return new Promise<Response>((resolve) => (answer = resolve));
      }
      return Promise.resolve(new Response(JSON.stringify({ token: "basic-token" })));
    });
    const tokens = grant();
    const store = new AuthStore();
    const pending = store.adoptDeviceSession(tokens, fakeController(tokens), authConfig, profile);

    await store.login("bob", "secret");
    answer(new Response(JSON.stringify(claims)));

    expect(await pending).toEqual({ success: false, error: "cancelled" });
    expect(store.token).toBe("basic-token");
    expect(localStorage.getItem("ai_parrot_token")).toBe("basic-token");
  });

  it("renews once before expiry for concurrent callers", async () => {
    mockFetch();
    const { store, controller } = await adopted();

    expect(await store.ensureAccessToken()).toBe("access-1");
    expect(controller.refresh).not.toHaveBeenCalled();
    vi.setSystemTime(NOW + 550_000);
    const results = await Promise.all([store.ensureAccessToken(), store.ensureAccessToken()]);

    expect(results).toEqual(["access-2", "access-2"]);
    expect(controller.refresh).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem("ai_parrot_token")).toBe("access-2");
    expect(localStorage.getItem("ai_parrot_session")).not.toContain("refresh-2");
  });

  it("renews proactively without a request", async () => {
    mockFetch();
    const { store, controller } = await adopted();

    await vi.advanceTimersByTimeAsync(540_000);

    expect(controller.refresh).toHaveBeenCalledTimes(1);
    expect(store.token).toBe("access-2");
  });

  it("keeps a still-valid token on a transient failure and clears it at expiry", async () => {
    mockFetch();
    const { store, controller } = await adopted();
    controller.refresh.mockRejectedValue(new Error("network"));

    vi.setSystemTime(NOW + 550_000);
    expect(await store.ensureAccessToken()).toBe("access-1");
    expect(await store.ensureAccessToken()).toBe("access-1");
    expect(controller.refresh).toHaveBeenCalledTimes(1);

    vi.setSystemTime(NOW + 600_000);
    expect(await store.ensureAccessToken()).toBeNull();
    expect(localStorage.getItem("ai_parrot_token")).toBeNull();
  });

  it("clears the session when the refresh grant is refused", async () => {
    mockFetch();
    const { store, controller } = await adopted();
    controller.refresh.mockRejectedValue(new Error("invalid_grant"));
    vi.setSystemTime(NOW + 550_000);

    expect(await store.ensureAccessToken()).toBeNull();
    expect(store.isAuthenticated).toBe(false);
  });

  it("logout() revokes the grant, skips native logout and discards a late renewal", async () => {
    mockFetch();
    const { store, controller } = await adopted();
    const getSpy = vi.spyOn(apiClient, "get");
    let finish!: (tokens: DeviceTokens) => void;
    controller.refresh.mockImplementation(() => new Promise((resolve) => (finish = resolve)));
    vi.setSystemTime(NOW + 550_000);
    const renewal = store.ensureAccessToken();

    await store.logout();
    finish(grant("late", "late-refresh"));

    expect(await renewal).toBeNull();
    expect(controller.signOut).toHaveBeenCalled();
    expect(getSpy).not.toHaveBeenCalled();
    expect(localStorage.getItem("ai_parrot_token")).toBeNull();
    expect(localStorage.getItem("ai_parrot_session")).toBeNull();
  });

  it.each([
    ["ordinary login", (store: AuthStore) => store.login("bob", "secret")],
    ["an auth failure", async (store: AuthStore) => store.handle401()],
  ])("cancels renewal on %s", async (_name, replace) => {
    const fetchSpy = mockFetch();
    const { store, controller } = await adopted();
    fetchSpy.mockResolvedValue(new Response(JSON.stringify({ token: "basic-token" })));

    await replace(store);
    await vi.advanceTimersByTimeAsync(600_000);

    expect(controller.cancel).toHaveBeenCalled();
    expect(controller.refresh).not.toHaveBeenCalled();
  });

  it("drops the controller when another tab replaces the stored session", async () => {
    mockFetch();
    const { store, controller } = await adopted();
    localStorage.setItem("ai_parrot_token", "other");
    localStorage.setItem("ai_parrot_session", JSON.stringify({ token: "other" }));
    vi.setSystemTime(NOW + 550_000);

    expect(await store.ensureAccessToken()).toBe("other");
    expect(store.user).toEqual({ token: "other" });
    expect(controller.cancel).toHaveBeenCalled();
    expect(controller.refresh).not.toHaveBeenCalled();
  });

  it("after a reload uses the token until expiry, then requires pairing again", async () => {
    mockFetch();
    await adopted();
    vi.clearAllTimers();

    const reloaded = new AuthStore();
    expect(await reloaded.ensureAccessToken()).toBe("access-1");
    vi.setSystemTime(NOW + 600_000);
    expect(new AuthStore().isAuthenticated).toBe(false);
    expect(localStorage.getItem("ai_parrot_token")).toBeNull();
  });

  it("logout() after a reload revokes the access token only for the matching configuration", async () => {
    const fetchSpy = mockFetch();
    await adopted();
    await new AuthStore().logout();
    expect(revoked(fetchSpy)).toEqual(["access-1"]);

    await adopted(grant("access-9"));
    const session = JSON.parse(localStorage.getItem("ai_parrot_session")!);
    session.device.clientId = "retired-client";
    localStorage.setItem("ai_parrot_session", JSON.stringify(session));
    await new AuthStore().logout();

    expect(revoked(fetchSpy)).toEqual(["access-1"]);
    expect(localStorage.getItem("ai_parrot_token")).toBeNull();
  });
});
