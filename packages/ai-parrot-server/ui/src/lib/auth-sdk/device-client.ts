import type { DeviceProfile, ResolvedAuthConfig } from "./types";

const REQUEST_TIMEOUT_MS = 15_000;
const MIN_INTERVAL_MS = 1_000;

export interface DevicePairing {
	deviceCode: string;
	userCode: string;
	verificationUriComplete: string | null;
	expiresAt: number;
	intervalMs: number;
}

export interface DeviceTokens {
	accessToken: string;
	refreshToken: string | null;
	expiresAt: number;
}

export type DevicePoll =
	| { kind: "tokens"; tokens: DeviceTokens }
	| { kind: "pending" | "slow_down" | "denied" | "expired" }
	| { kind: "failed"; reason: "network" | "config" | "unexpected" };

type JsonReply = { response: Response; body: Record<string, unknown> | null };

function record(value: unknown): value is Record<string, unknown> {
	return !!value && typeof value === "object" && !Array.isArray(value);
}

function text(value: unknown): string | null {
	return typeof value === "string" && value.length > 0 ? value : null;
}

function positive(value: unknown): number | null {
	return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : null;
}

function base64Url(bytes: Uint8Array): string {
	let binary = "";
	for (const byte of bytes) binary += String.fromCharCode(byte);
	return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function safeError(reason: string): Error {
	return new Error(reason);
}

async function postForm(base: string, path: string, form: URLSearchParams, signal: AbortSignal): Promise<JsonReply> {
	if (signal.aborted) throw safeError("cancelled");
	const controller = new AbortController();
	const cancel = (): void => controller.abort();
	signal.addEventListener("abort", cancel, { once: true });
	const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
	try {
		const response = await fetch(`${base}${path}`, {
			method: "POST",
			credentials: "omit",
			redirect: "error",
			headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" },
			body: form.toString(),
			signal: controller.signal,
		});
		let decoded: unknown = null;
		try {
			decoded = await response.json();
		} catch {
			// OAuth errors are optional JSON; callers map an absent body to a safe result.
		}
		return { response, body: record(decoded) ? decoded : null };
	} catch {
		if (signal.aborted) throw safeError("cancelled");
		throw safeError("network");
	} finally {
		clearTimeout(timeout);
		signal.removeEventListener("abort", cancel);
	}
}

function tokenResult(body: Record<string, unknown> | null, retainedRefresh: string | null = null): DeviceTokens | null {
	if (!body || body.token_type !== "Bearer") return null;
	const accessToken = text(body.access_token);
	const expiresIn = positive(body.expires_in);
	if (!accessToken || !expiresIn) return null;
	return {
		accessToken,
		refreshToken: text(body.refresh_token) ?? retainedRefresh,
		expiresAt: Date.now() + expiresIn * 1_000,
	};
}

/** Generate an in-memory PKCE verifier and S256 challenge using the browser Web Crypto API. */
export async function createPkce(): Promise<{ verifier: string; challenge: string }> {
	if (!globalThis.crypto?.getRandomValues || !globalThis.crypto.subtle) throw safeError("crypto_unavailable");
	const verifier = base64Url(globalThis.crypto.getRandomValues(new Uint8Array(32)));
	const digest = await globalThis.crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
	return { verifier, challenge: base64Url(new Uint8Array(digest)) };
}

/** Request a credential-less public-client device pairing. */
export async function requestDeviceCode(
	config: ResolvedAuthConfig,
	profile: DeviceProfile,
	challenge: string,
	signal: AbortSignal,
): Promise<DevicePairing> {
	// The pairing lifetime counts from when it was asked for, not from when the reply arrived.
	const issuedAt = Date.now();
	const { response, body } = await postForm(
		config.authBase,
		"/oauth2/device_authorization",
		new URLSearchParams({
			client_id: profile.clientId,
			scope: profile.scope,
			code_challenge: challenge,
			code_challenge_method: "S256",
		}),
		signal,
	);
	if (!response.ok || !body) throw safeError("device_config");
	const deviceCode = text(body.device_code);
	const userCode = text(body.user_code);
	const expiresIn = positive(body.expires_in);
	const interval = positive(body.interval);
	if (!deviceCode || !userCode || !expiresIn || !interval) throw safeError("device_config");
	const complete = text(body.verification_uri_complete);
	return {
		deviceCode,
		userCode,
		verificationUriComplete: complete,
		expiresAt: issuedAt + expiresIn * 1_000,
		intervalMs: Math.max(MIN_INTERVAL_MS, interval * 1_000),
	};
}

/** Poll exactly one device-token exchange and map protocol outcomes to safe states. */
export async function pollDeviceToken(
	config: ResolvedAuthConfig,
	profile: DeviceProfile,
	pairing: DevicePairing,
	verifier: string,
	signal: AbortSignal,
): Promise<DevicePoll> {
	let reply: JsonReply;
	try {
		reply = await postForm(
			config.authBase,
			"/oauth2/token",
			new URLSearchParams({
				grant_type: "urn:ietf:params:oauth:grant-type:device_code",
				client_id: profile.clientId,
				device_code: pairing.deviceCode,
				code_verifier: verifier,
			}),
			signal,
		);
	} catch (error) {
		if (error instanceof Error && error.message === "cancelled") throw error;
		return { kind: "failed", reason: "network" };
	}
	const tokens = tokenResult(reply.body);
	if (reply.response.ok) return tokens ? { kind: "tokens", tokens } : { kind: "failed", reason: "unexpected" };
	const error = reply.body?.error;
	if (error === "authorization_pending") return { kind: "pending" };
	if (error === "slow_down") return { kind: "slow_down" };
	if (error === "access_denied") return { kind: "denied" };
	if (error === "expired_token" || error === "invalid_grant") return { kind: "expired" };
	if (reply.response.status === 429 || reply.response.status >= 500) return { kind: "failed", reason: "network" };
	if (reply.response.status === 400 || reply.response.status === 401 || reply.response.status === 403) {
		return { kind: "failed", reason: "config" };
	}
	return { kind: "failed", reason: "unexpected" };
}

/** Refresh a device grant, retaining the supplied refresh token when rotation is omitted. */
export async function refreshDeviceToken(
	config: ResolvedAuthConfig,
	profile: DeviceProfile,
	refreshToken: string,
	signal: AbortSignal,
): Promise<DeviceTokens> {
	const { response, body } = await postForm(
		config.authBase,
		"/oauth2/token",
		new URLSearchParams({ grant_type: "refresh_token", client_id: profile.clientId, refresh_token: refreshToken }),
		signal,
	);
	const tokens = tokenResult(body, refreshToken);
	if (response.ok && tokens) return tokens;
	if (body?.error === "invalid_grant") throw safeError("invalid_grant");
	throw safeError(response.status >= 500 ? "network" : "refresh_failed");
}

/** Best-effort RFC 7009 revocation. A failed or redirected request does not expose server details. */
export async function revokeDeviceToken(
	config: ResolvedAuthConfig,
	profile: DeviceProfile,
	token: string,
	hint: "refresh_token" | "access_token",
): Promise<boolean> {
	const controller = new AbortController();
	const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
	try {
		const response = await fetch(`${config.authBase}/oauth2/revoke`, {
			method: "POST",
			credentials: "omit",
			redirect: "error",
			headers: { "Content-Type": "application/x-www-form-urlencoded" },
			body: new URLSearchParams({ client_id: profile.clientId, token, token_type_hint: hint }).toString(),
			signal: controller.signal,
		});
		return response.ok;
	} catch {
		return false;
	} finally {
		clearTimeout(timeout);
	}
}

/** navigator-auth's federated entry for a pending device transaction. */
export function federatedLoginUrl(authBase: string, provider: "azure" | "adfs", userCode: string): URL {
	const url = new URL(`${authBase}/oauth2/login`);
	url.searchParams.set("provider", provider);
	url.searchParams.set("device_user_code", userCode);
	return url;
}

/** Build the fixed trusted verification route without placing the private device code in a URL. */
export function deviceVerificationUrl(
	config: ResolvedAuthConfig,
	pairing: DevicePairing,
	method: "device" | "azure" | "adfs",
): string {
	if (method === "device" && config.loginBase === null) {
		const fallback = new URL(`${config.authBase}/oauth2/device`);
		fallback.searchParams.set("user_code", pairing.userCode);
		if (pairing.verificationUriComplete) {
			try {
				const complete = new URL(pairing.verificationUriComplete);
				if (
					complete.origin === fallback.origin && !complete.username && !complete.password &&
					!complete.hash && complete.searchParams.size === 1 &&
					complete.searchParams.get("user_code") === pairing.userCode
				) return complete.href;
			} catch {
				// A malformed optional URI leaves the fixed verification endpoint usable.
			}
		}
		return fallback.href;
	}
	const login = new URL(config.loginBase ?? config.authBase);
	// A shared origin reaches navigator-auth's federated entry directly; a separate
	// verification host only serves its own /login, which carries the provider on.
	if (method !== "device" && login.origin === new URL(config.authBase).origin) {
		return federatedLoginUrl(config.authBase, method, pairing.userCode).toString();
	}
	// Appended, not resolved: the base may carry a deployment path prefix.
	const url = new URL(`${login.href.replace(/\/+$/, "")}/login`);
	url.searchParams.set("user_code", pairing.userCode);
	if (method !== "device") url.searchParams.set("provider", method);
	return url.toString();
}
