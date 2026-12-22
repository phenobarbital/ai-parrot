/**
 * AuthStore (TASK-2527).
 *
 * Shape referenced from navigator-frontend-next's
 * `src/lib/stores/auth.svelte.ts` (rune-class pattern) and
 * `src/lib/navauth/providers/basic.ts` (login request/response shape),
 * but storage keys and the login contract come from THIS repo's Codebase
 * Contract, verified against `navigator_auth.auth.AuthHandler`:
 *
 *   POST /api/v1/login   header `X-Auth-Method: BasicAuth`,
 *                        body {username, password} -> JSON userdata
 *                        (includes `.token`), sets a session cookie too
 *                        (unused — the SPA authenticates via `Authorization:
 *                        Bearer`, matching parrot_formdesigner).
 *   GET  /api/v1/logout  -> invalidates the server-side session.
 *
 * localStorage keys (`ai_parrot_token` / `ai_parrot_session`) MUST match
 * `packages/parrot-formdesigner/.../templates.py` and
 * `parrot/autonomous/admin.py`'s inline admin login page.
 *
 * FEAT-1069: a native Device Flow session uses the same two keys, with `auth_method: "device"` and a
 * `device` marker in the envelope. Only the access token is persisted; the refresh token and the renewal
 * controller live in this store's memory.
 */
import apiClient from "$lib/api/http";
import { fetchPublicAuthConfig, resolveAuthConfig } from "$lib/auth-sdk/config";
import { revokeDeviceToken, type DeviceTokens } from "$lib/auth-sdk/device-client";
import type { DeviceController } from "$lib/auth-sdk/device-provider";
import { loginWithPassword, resendMfaCode, verifyMfa } from "$lib/auth-sdk/password-client";
import type { DeviceProfile, MfaChallenge, ResolvedAuthConfig } from "$lib/auth-sdk/types";
import { postPasskeyLogin } from "$lib/api/passkey";
import { config } from "$lib/config";
import { isInAppPath, router } from "$lib/router.svelte";
import type { PublicKeyCredentialJSON } from "$lib/webauthn";

export interface AuthUser {
  [key: string]: unknown;
}

export type NativeLoginResult =
  | { success: true }
  | { success: false; error?: string; mfa?: MfaChallenge };

const USERINFO_TIMEOUT_MS = 15_000;
const RENEW_MARGIN_MS = 60_000;
const RENEW_RETRY_MS = 10_000;
const MAX_TIMER_MS = 2_147_483_647;

/** Persisted, non-secret metadata of a native device session. */
interface DeviceMarker {
  expiresAt: number;
  clientId: string;
  authBase: string;
  subject: string;
}

/** In-memory renewal state; never persisted. */
interface DeviceSession {
  controller: DeviceController;
  margin: number;
  retryAt: number;
  renewal: Promise<string | null> | null;
  /** False when localStorage refused the write, so its content says nothing about this session. */
  persisted: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

/** The device marker of `user`, only when that envelope belongs to `token`. A damaged marker is expired. */
function deviceMarker(user: AuthUser | null, token: string | null): DeviceMarker | null {
  if (!token || user?.auth_method !== "device" || user.token !== token) return null;
  const raw = isRecord(user.device) ? user.device : {};
  return {
    expiresAt: typeof raw.expiresAt === "number" && Number.isFinite(raw.expiresAt) ? raw.expiresAt : 0,
    clientId: typeof raw.clientId === "string" ? raw.clientId : "",
    authBase: typeof raw.authBase === "string" ? raw.authBase : "",
    subject: typeof raw.subject === "string" ? raw.subject : "",
  };
}

function renewMargin(expiresAt: number): number {
  return Math.min(RENEW_MARGIN_MS, Math.max(0, expiresAt - Date.now()) / 2);
}

/**
 * Build the session envelope from verified userinfo. Only display claims are copied: nothing the provider
 * returns can grant a role, group or administrator flag.
 */
function deviceEnvelope(
  claims: Record<string, unknown>,
  token: string,
  marker: DeviceMarker,
): Record<string, unknown> {
  const envelope: Record<string, unknown> = {
    token,
    auth_method: "device",
    sub: marker.subject,
    device: marker,
  };
  if (/^\d+$/.test(marker.subject)) envelope.user_id = Number(marker.subject);
  for (const name of ["username", "given_name", "family_name", "email"]) {
    if (typeof claims[name] === "string" && claims[name]) envelope[name] = claims[name];
  }
  if (Array.isArray(claims.amr)) {
    envelope.amr = claims.amr.filter((entry): entry is string => typeof entry === "string");
  }
  return envelope;
}

/** GET /oauth2/userinfo with the device bearer: no cookies, no redirects, no shared 401 interceptor. */
async function fetchUserinfo(
  authBase: string,
  token: string,
): Promise<{ claims: Record<string, unknown> } | { error: "network" | "unknown" }> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), USERINFO_TIMEOUT_MS);
  try {
    const response = await fetch(`${authBase}/oauth2/userinfo`, {
      method: "GET",
      credentials: "omit",
      redirect: "error",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
      signal: controller.signal,
    });
    if (!response.ok) return { error: response.status >= 500 ? "network" : "unknown" };
    const body: unknown = await response.json().catch(() => null);
    return isRecord(body) ? { claims: body } : { error: "unknown" };
  } catch {
    return { error: "network" };
  } finally {
    clearTimeout(timeout);
  }
}

/**
 * Revoke a device access token after a reload, when the controller is gone. The token is only sent when
 * the stored origin and client still match the current trusted configuration.
 */
async function revokeStoredDevice(marker: DeviceMarker, token: string): Promise<void> {
  try {
    const base = nativeLoginTransport().base;
    const defaults = await fetchPublicAuthConfig(base, AbortSignal.timeout(USERINFO_TIMEOUT_MS));
    if (!defaults) return;
    const trusted = resolveAuthConfig({ apiBase: base }, defaults);
    const profile = trusted.nativeDevice;
    if (!profile || profile.clientId !== marker.clientId || trusted.authBase !== marker.authBase) return;
    await revokeDeviceToken(trusted, profile, token, "access_token");
  } catch {
    // Best-effort: local state is already cleared.
  }
}

function nativeLoginTransport(): {
  base: string;
  credentials: "omit" | "include";
  allowInsecure: boolean;
} {
  const base = new URL(config.apiBaseUrl || "/", window.location.origin);
  const sameOrigin = base.origin === window.location.origin;
  return {
    base: base.href,
    allowInsecure: sameOrigin,
    credentials: sameOrigin || config.apiWithCredentials ? "include" : "omit",
  };
}

function readStoredToken(): string | null {
  try {
    return localStorage.getItem(config.tokenStorageKey);
  } catch {
    return null;
  }
}

function readStoredUser(): AuthUser | null {
  try {
    const raw = localStorage.getItem(config.sessionStorageKey);
    return raw ? (JSON.parse(raw) as AuthUser) : null;
  } catch {
    return null;
  }
}

function clearStorage(): void {
  try {
    localStorage.removeItem(config.tokenStorageKey);
    localStorage.removeItem(config.sessionStorageKey);
  } catch {
    // localStorage unavailable — nothing to clear.
  }
}

class AuthStore {
  token = $state<string | null>(readStoredToken());
  user = $state<AuthUser | null>(readStoredUser());
  loading = $state(false);
  isAuthenticated = $derived(this.token !== null);
  /** `user.auth_method` from the stored login envelope ("passkey" after a passkey login), else null. */
  authMethod = $derived<string | null>(
    typeof this.user?.auth_method === "string" ? (this.user.auth_method as string) : null,
  );

  private device: DeviceSession | null = null;
  /** Bumped on every session change, so a slower device adoption cannot overwrite a newer session. */
  private epoch = 0;
  private adoptingToken: string | null = null;
  private renewTimer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    const marker = deviceMarker(this.user, this.token);
    if (marker && Date.now() >= marker.expiresAt) this._clearSession();
    else this._schedule();
    window.addEventListener("storage", (event) => {
      const keys: (string | null)[] = [null, config.tokenStorageKey, config.sessionStorageKey];
      if (keys.includes(event.key)) this._syncStorage();
    });
  }

  private mfaAttempt = 0;

  /** Abandon the pending MFA step, so that a late verification cannot sign the user in. */
  cancelMfa(): void {
    this.mfaAttempt += 1;
  }

  /** Shared tail of every login: a new session always replaces any device renewal. */
  private _storeLoginEnvelope(data: Record<string, unknown>): void {
    this._persist(data);
    this._dropDevice();
  }

  /** Require data.token, persist both keys (best effort), set token + user. */
  private _persist(data: Record<string, unknown>): boolean {
    const token = data?.token;
    if (typeof token !== "string" || !token) {
      throw new Error("No token received from server");
    }
    let persisted = true;
    try {
      localStorage.setItem(config.tokenStorageKey, token);
      localStorage.setItem(config.sessionStorageKey, JSON.stringify(data));
    } catch {
      // localStorage unavailable — session still works for this tab via in-memory state.
      persisted = false;
    }
    this.token = token;
    this.user = data;
    return persisted;
  }

  /** Forget the renewal controller and fence every operation started for the previous session. */
  private _dropDevice(): void {
    this.epoch += 1;
    clearTimeout(this.renewTimer);
    this.device?.controller.cancel();
    this.device = null;
  }

  private _clearSession(): void {
    this._dropDevice();
    clearStorage();
    this.token = null;
    this.user = null;
  }

  /** Follow another tab replacing or removing a device session; ordinary sessions behave as before. */
  private _syncStorage(): void {
    if (this.device && !this.device.persisted) return;
    let token: string | null;
    try {
      token = localStorage.getItem(config.tokenStorageKey);
    } catch {
      return;
    }
    const user = readStoredUser();
    const isDevice = (value: AuthUser | null): boolean => value?.auth_method === "device";
    if (!this.device && !isDevice(this.user) && !isDevice(user)) return;
    if (token !== this.token) {
      // Removed elsewhere is a logout: revoke the refresh token only this tab holds.
      if (token === null) void this.device?.controller.signOut().catch(() => {});
      this._dropDevice();
      this.token = token;
      this.user = user;
      this._schedule();
    } else if (user && user.token === token && JSON.stringify(user) !== JSON.stringify(this.user)) {
      this.user = user;
      this._schedule();
    }
  }

  /** Arm the next renewal (or expiry) of a device session. */
  private _schedule(): void {
    clearTimeout(this.renewTimer);
    const marker = deviceMarker(this.user, this.token);
    if (!marker) return;
    const device = this.device;
    const renewAt = device?.controller.current()?.refreshToken
      ? Math.min(Math.max(marker.expiresAt - device.margin, device.retryAt), marker.expiresAt)
      : marker.expiresAt;
    this.renewTimer = setTimeout(
      () => void this.ensureAccessToken().then(() => this._schedule()),
      Math.min(Math.max(0, renewAt - Date.now()), MAX_TIMER_MS),
    );
  }

  /**
   * Adopt a Device Flow grant: validate the bearer through userinfo, persist only the access token and the
   * verified envelope, and keep `controller` for renewal across route changes.
   */
  async adoptDeviceSession(
    tokens: DeviceTokens,
    controller: DeviceController,
    authConfig: ResolvedAuthConfig,
    profile: DeviceProfile,
  ): Promise<NativeLoginResult> {
    this.loading = true;
    this._dropDevice();
    const epoch = this.epoch;
    const storedBefore = readStoredToken();
    this.adoptingToken = tokens.accessToken;
    const superseded = (): boolean => epoch !== this.epoch || readStoredToken() !== storedBefore;
    const reject = (error: string): NativeLoginResult => {
      // A newer adoption of this same grant owns the tokens now.
      const reused =
        this.token === tokens.accessToken || (epoch !== this.epoch && this.adoptingToken === tokens.accessToken);
      if (!reused) {
        controller.cancel();
        if (tokens.refreshToken) {
          void revokeDeviceToken(authConfig, profile, tokens.refreshToken, "refresh_token");
        }
        void revokeDeviceToken(authConfig, profile, tokens.accessToken, "access_token");
      }
      return { success: false, error };
    };
    try {
      if (authConfig.nativeDevice?.clientId !== profile.clientId || !(tokens.expiresAt > Date.now())) {
        return reject("unknown");
      }
      const userinfo = await fetchUserinfo(authConfig.authBase, tokens.accessToken);
      if (superseded()) return reject("cancelled");
      if ("error" in userinfo) return reject(userinfo.error);
      const subject = userinfo.claims.sub;
      if (typeof subject !== "string" || !subject) return reject("unknown");
      if (!(tokens.expiresAt > Date.now())) return reject("unknown");

      const marker: DeviceMarker = {
        expiresAt: tokens.expiresAt,
        clientId: profile.clientId,
        authBase: authConfig.authBase,
        subject,
      };
      const envelope = deviceEnvelope(userinfo.claims, tokens.accessToken, marker);
      this._storeLoginEnvelope(envelope);
      this.device = {
        controller,
        margin: renewMargin(tokens.expiresAt),
        retryAt: 0,
        renewal: null,
        persisted: readStoredToken() === tokens.accessToken,
      };
      this._schedule();
      return { success: true };
    } finally {
      this.loading = false;
    }
  }

  /**
   * The current access token. A device session with a refresh token is renewed (single flight) before it
   * expires; an expired or refused device session is cleared and yields null.
   */
  async ensureAccessToken(): Promise<string | null> {
    this._syncStorage();
    const marker = deviceMarker(this.user, this.token);
    if (!marker) {
      try {
        return localStorage.getItem(config.tokenStorageKey);
      } catch {
        return this.token;
      }
    }
    const device = this.device;
    const now = Date.now();
    if (now < marker.expiresAt - (device?.margin ?? 0)) return this.token;
    if (device?.renewal) return device.renewal;
    const expired = now >= marker.expiresAt;
    if (device?.controller.current()?.refreshToken && (expired || now >= device.retryAt)) {
      device.renewal = this._renew(device, marker).finally(() => {
        device.renewal = null;
      });
      return device.renewal;
    }
    if (!expired) return this.token;
    this._clearSession();
    return null;
  }

  private async _renew(device: DeviceSession, marker: DeviceMarker): Promise<string | null> {
    let next: DeviceTokens;
    try {
      next = await device.controller.refresh();
    } catch (error: unknown) {
      this._syncStorage();
      if (this.device !== device) return this.token;
      const refused = error instanceof Error && error.message === "invalid_grant";
      if (refused || Date.now() >= marker.expiresAt) {
        this._clearSession();
        return null;
      }
      device.retryAt = Date.now() + RENEW_RETRY_MS;
      this._schedule();
      return this.token;
    }
    this._syncStorage();
    // Logged out or replaced while the request was in flight: the late grant is discarded.
    if (this.device !== device) return this.token;
    device.margin = renewMargin(next.expiresAt);
    device.retryAt = 0;
    device.persisted = this._persist({
      ...this.user,
      token: next.accessToken,
      device: { ...marker, expiresAt: next.expiresAt },
    });
    this._schedule();
    return this.token;
  }

  /** Use the shared BasicAuth transport and persist only a final session envelope. */
  async login(username: string, password: string): Promise<NativeLoginResult> {
    this.loading = true;
    try {
      const outcome = await loginWithPassword(nativeLoginTransport(), username, password);
      if (outcome.kind === "session") {
        this._storeLoginEnvelope(outcome.envelope);
        return { success: true };
      }
      if (outcome.kind === "mfa") {
        return { success: false, mfa: outcome.challenge };
      }
      return { success: false, error: outcome.reason };
    } catch (error: unknown) {
      const message = error instanceof Error && error.message ? error.message : "Login failed";
      return { success: false, error: message };
    } finally {
      this.loading = false;
    }
  }

  /** Verify an offered MFA factor and persist only the resulting final session envelope. */
  async completeMfa(
    challenge: MfaChallenge,
    provider: string,
    code: string,
  ): Promise<NativeLoginResult> {
    this.loading = true;
    const attempt = this.mfaAttempt;
    try {
      const outcome = await verifyMfa(nativeLoginTransport(), challenge, provider, code);
      if (attempt !== this.mfaAttempt) return { success: false, error: "cancelled" };
      if (outcome.kind === "session") {
        this._storeLoginEnvelope(outcome.envelope);
        return { success: true };
      }
      if (outcome.kind === "mfa") {
        return { success: false, mfa: outcome.challenge };
      }
      return { success: false, error: outcome.reason };
    } catch (error: unknown) {
      const message =
        error instanceof Error && error.message ? error.message : "MFA verification failed";
      return { success: false, error: message };
    } finally {
      this.loading = false;
    }
  }

  /** Resend an MFA challenge without changing its original deadline or stored session. */
  async resendMfa(challenge: MfaChallenge): Promise<NativeLoginResult> {
    this.loading = true;
    const attempt = this.mfaAttempt;
    try {
      const outcome = await resendMfaCode(nativeLoginTransport(), challenge);
      if (attempt !== this.mfaAttempt) return { success: false, error: "cancelled" };
      if (outcome.kind === "mfa") {
        return { success: false, mfa: outcome.challenge };
      }
      if (outcome.kind === "session") {
        this._storeLoginEnvelope(outcome.envelope);
        return { success: true };
      }
      return { success: false, error: outcome.reason };
    } catch (error: unknown) {
      const message = error instanceof Error && error.message ? error.message : "MFA resend failed";
      return { success: false, error: message };
    } finally {
      this.loading = false;
    }
  }

  /** Finish a passkey sign-in and persist its envelope exactly like a BasicAuth login. */
  async loginWithPasskey(
    challengeId: string,
    credential: PublicKeyCredentialJSON,
  ): Promise<{ success: boolean; error?: string }> {
    this.loading = true;
    try {
      const data = await postPasskeyLogin({ challenge_id: challengeId, credential });
      this._storeLoginEnvelope(data);
      return { success: true };
    } catch (error: unknown) {
      const responseData = (error as { response?: { data?: unknown } })?.response?.data;
      const reason =
        responseData && typeof responseData === "object"
          ? (responseData as { reason?: unknown }).reason
          : undefined;
      const message = error instanceof Error ? error.message : undefined;
      return {
        success: false,
        error: typeof reason === "string" && reason ? reason : message || "Passkey sign-in failed",
      };
    } finally {
      this.loading = false;
    }
  }

  /**
   * Sign out and clear local storage regardless of the result. An ordinary session calls
   * GET /api/v1/logout; a device session revokes its grant instead and never sends its bearer to logout.
   */
  async logout(): Promise<void> {
    const held = this.device;
    this._syncStorage();
    const token = this.token;
    const marker = deviceMarker(this.user, token);
    const replaced = held !== null && this.device !== held && token !== null && !marker;
    this._dropDevice();

    if (marker || (held && !replaced)) {
      this._clearSession();
      if (held) await held.controller.signOut().catch(() => {});
      else if (marker && token) await revokeStoredDevice(marker, token);
      return;
    }

    const revoked = held?.controller.signOut().catch(() => {});
    try {
      await apiClient.get(config.logoutUrl);
    } catch {
      // Best-effort — the server-side session may already be gone; the
      // client-side state is cleared unconditionally below.
    } finally {
      this._clearSession();
    }
    await revoked;
  }

  /** Clear the session and route to login, preserving the intended path. */
  handle401(): void {
    // Revoke the refresh grant only this tab holds before forgetting it.
    void this.device?.controller.signOut().catch(() => {});
    this._clearSession();
    const current = router.path;
    const next = isInAppPath(current) ? current : config.homePath;
    router.navigate(`${config.loginPath}?next=${encodeURIComponent(next)}`, {
      replace: true,
    });
  }
}

export { AuthStore };

export const authStore = new AuthStore();
