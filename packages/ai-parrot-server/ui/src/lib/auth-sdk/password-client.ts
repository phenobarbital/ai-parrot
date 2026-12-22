/**
 * FEAT-1069 M1 — BasicAuth password, MFA verify/resend and logout transport.
 *
 * Ported from the typed Navigator FEAT-1130 login client (recovered from Navigator commit da4afef6a,
 * src/lib/troc-auth/standalone/login-client.ts) with the same status and error-code mapping. Differences:
 * the challenge carries an absolute deadline (`expiresAt`, epoch ms) instead of a relative lifetime, the
 * transport is an injectable `LoginTransport`, and redirects are refused. Requests never log their
 * bodies, and outcomes carry only the safe reason codes from `RefusalReason`.
 */
import { normalizeBase } from "./config";
import type { LoginOutcome, LoginTransport, MfaChallenge, RefusalReason } from "./types";

/** Longest the logout call may take before the panel reports that the server did not confirm. */
const LOGOUT_TIMEOUT_MS = 5_000;
/** Longest a login, verify or resend request (including its body) may take before it counts as `network`. */
const REQUEST_TIMEOUT_MS = 15_000;
/** Second-factor providers the SDK knows how to present. */
const KNOWN_PROVIDERS: readonly string[] = ["totp", "email", "backup"];

type Reply = { status: number; ok: boolean; body: Record<string, unknown> };
type Sent = { reply: Reply } | { refused: RefusalReason };

function isRecord(value: unknown): value is Record<string, unknown> {
	return !!value && typeof value === "object" && !Array.isArray(value);
}

const str = (value: unknown): string => (typeof value === "string" ? value : "");
const num = (value: unknown): number => (typeof value === "number" && Number.isFinite(value) ? value : 0);

const refused = (reason: RefusalReason, attemptsRemaining?: number): LoginOutcome =>
	attemptsRemaining === undefined
		? { kind: "refused", reason }
		: { kind: "refused", reason, attemptsRemaining };

/**
 * Send one request through the transport. Network failures and aborts map to `network` or `cancelled`;
 * redirects map to `redirect` (never followed). The body is parsed only to a JSON object and never logged.
 */
async function send(transport: LoginTransport, path: string, init: RequestInit): Promise<Sent> {
	const base = normalizeBase(transport.base, { allowInsecure: transport.allowInsecure });
	const signal = transport.signal;
	if (signal?.aborted) return { refused: "cancelled" };
	const fetchImpl = transport.fetchImpl ?? fetch;
	const controller = new AbortController();
	const onCallerAbort = (): void => controller.abort();
	signal?.addEventListener("abort", onCallerAbort);
	const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
	const aborted = (): Sent => ({ refused: signal?.aborted ? "cancelled" : "network" });
	try {
		const response = await fetchImpl(`${base}${path}`, {
			...init,
			credentials: transport.credentials,
			redirect: "manual",
			signal: controller.signal,
		});
		if (response.type === "opaqueredirect" || (response.status >= 300 && response.status < 400)) {
			return { refused: "redirect" };
		}
		let body: unknown = {};
		try {
			const text = await response.text();
			body = text ? JSON.parse(text) : {};
		} catch {
			if (controller.signal.aborted) return aborted();
			body = {};
		}
		return { reply: { status: response.status, ok: response.ok, body: isRecord(body) ? body : {} } };
	} catch {
		return aborted();
	} finally {
		clearTimeout(timer);
		signal?.removeEventListener("abort", onCallerAbort);
	}
}

/** A reply that carries a token is a session; expires_in (relative) wins over expires_at (epoch seconds). */
function sessionFrom(body: Record<string, unknown>, username: string): LoginOutcome | null {
	const token = str(body.token);
	if (!token) return null;
	const expiresIn = num(body.expires_in);
	const expiresAt =
		expiresIn > 0
			? Date.now() + expiresIn * 1000
			: num(body.expires_at) > 0
				? num(body.expires_at) * 1000
				: null;
	return {
		kind: "session",
		token,
		expiresAt,
		envelope: { ...body, token, username: str(body.username) || username },
	};
}

const json = (body: Record<string, unknown>): RequestInit => ({
	method: "POST",
	headers: { "Content-Type": "application/json" },
	body: JSON.stringify(body),
});

/** Map an MFA verify/resend refusal to a safe reason; `invalid_request` reads as a wrong code. */
function mfaRefusal(reply: Reply): LoginOutcome {
	if (reply.status === 404) return refused("mfa_unavailable");
	const error = str(reply.body.error);
	if (error === "invalid_code" || error === "invalid_request") {
		const left = reply.body.attempts_remaining;
		return refused("invalid_code", typeof left === "number" ? left : undefined);
	}
	if (error === "invalid_challenge" || error === "stale_challenge") return refused("challenge_expired");
	if (error === "rate_limited" || reply.status === 429) return refused("rate_limited");
	if (error === "account_disabled") return refused("account_disabled");
	if (error === "strong_factor_required" || error === "no_factor_available") {
		return refused(error);
	}
	if (error === "mfa_unavailable" || reply.status === 503) return refused("mfa_unavailable");
	return refused("unknown");
}

/**
 * POST /api/v1/login with JSON {username, password} and `X-Auth-Method: BasicAuth`.
 * A 200 with a token is a session; a 401 with `mfa_required` is an MFA challenge; anything else is a refusal.
 *
 * @param transport - Validated base, credentials mode and optional injected fetch/signal.
 * @param username - Account name (sent in the body only).
 * @param password - Password (sent in the body only, never kept).
 * @returns The session, the MFA challenge, or a refusal.
 * @throws {Error} When the transport base is not a trusted HTTPS (or loopback HTTP) origin.
 */
export async function loginWithPassword(
	transport: LoginTransport,
	username: string,
	password: string,
): Promise<LoginOutcome> {
	const sent = await send(transport, "/api/v1/login", {
		method: "POST",
		headers: { "Content-Type": "application/json", "X-Auth-Method": "BasicAuth" },
		body: JSON.stringify({ username, password }),
	});
	if ("refused" in sent) return refused(sent.refused);
	const { reply } = sent;
	if (reply.ok) return sessionFrom(reply.body, username) ?? refused("unknown");

	const body = reply.body;
	if (reply.status === 401 && body.mfa_required === true) {
		const challenge = str(body.challenge);
		const expiresIn = num(body.expires_in);
		if (!challenge || expiresIn <= 0) return refused("unknown");
		const providers = Array.isArray(body.providers)
			? body.providers.filter((p): p is string => typeof p === "string" && KNOWN_PROVIDERS.includes(p))
			: [];
		if (providers.length === 0) return refused("unknown");
		const preferred = typeof body.preferred === "string" && providers.includes(body.preferred) ? body.preferred : null;
		return {
			kind: "mfa",
			challenge: { challenge, providers, preferred, username, expiresAt: Date.now() + expiresIn * 1000 },
		};
	}
	if (reply.status === 429) return refused("rate_limited");
	const error = str(body.error);
	if (error === "strong_factor_required" || error === "no_factor_available") return refused(error);
	if (error === "mfa_unavailable" || reply.status === 503) return refused("mfa_unavailable");
	if (reply.status === 401 || reply.status === 403) return refused("bad_credentials");
	return refused("unknown");
}

/** The factor to show first: the server's preference, then authenticator app, then e-mail. */
export function preferredFactor<T extends string>(preferred: string | null, offered: readonly T[]): T | undefined {
	const order = [preferred, "totp", "email"];
	return (order.find((item) => offered.includes(item as T)) as T | undefined) ?? offered[0];
}

/** True when the challenge has no remaining lifetime on the device clock. */
const isExpired = (challenge: MfaChallenge): boolean => Date.now() >= challenge.expiresAt;

/**
 * POST /auth/mfa/verify with {challenge, provider, code}. Only a provider offered on the live challenge
 * is sent; an expired challenge is refused without a request.
 *
 * @param transport - Login transport.
 * @param challenge - The challenge returned by loginWithPassword.
 * @param provider - One of the challenge's offered providers.
 * @param code - The one-time code entered by the user (sent in the body only).
 * @returns The session or a refusal.
 */
export async function verifyMfa(
	transport: LoginTransport,
	challenge: MfaChallenge,
	provider: string,
	code: string,
): Promise<LoginOutcome> {
	if (!KNOWN_PROVIDERS.includes(provider) || !challenge.providers.includes(provider)) {
		return refused("unknown");
	}
	if (!challenge.challenge || isExpired(challenge)) return refused("challenge_expired");
	if (!code.trim()) return refused("invalid_code");
	const sent = await send(
		transport,
		"/auth/mfa/verify",
		json({ challenge: challenge.challenge, provider, code }),
	);
	if ("refused" in sent) return refused(sent.refused);
	if (sent.reply.ok) return sessionFrom(sent.reply.body, challenge.username ?? "") ?? refused("unknown");
	return mfaRefusal(sent.reply);
}

/**
 * POST /auth/mfa/challenge with {challenge} to resend the e-mail code. The challenge keeps its original
 * deadline: a resend never extends `expiresAt`, and an expired challenge is refused without a request.
 *
 * @param transport - Login transport.
 * @param challenge - The live challenge to resend for.
 * @returns The same challenge (original deadline) on success, or a refusal.
 */
export async function resendMfaCode(transport: LoginTransport, challenge: MfaChallenge): Promise<LoginOutcome> {
	if (!challenge.challenge || isExpired(challenge)) return refused("challenge_expired");
	const sent = await send(transport, "/auth/mfa/challenge", json({ challenge: challenge.challenge }));
	if ("refused" in sent) return refused(sent.refused);
	if (sent.reply.ok) return { kind: "mfa", challenge: { ...challenge, providers: [...challenge.providers] } };
	return mfaRefusal(sent.reply);
}

/**
 * GET /api/v1/logout with `Authorization: Bearer <token>`, bounded by a 5 s timeout. Never throws.
 *
 * @param transport - Login transport (its base is validated; an insecure base yields false without a request).
 * @param token - The established bearer token.
 * @returns True only when the server confirmed the logout with a 2xx response.
 */
export async function logoutPassword(transport: LoginTransport, token: string): Promise<boolean> {
	let base: string;
	try {
		base = normalizeBase(transport.base, { allowInsecure: transport.allowInsecure });
	} catch {
		return false;
	}
	const controller = new AbortController();
	const onCallerAbort = (): void => controller.abort();
	transport.signal?.addEventListener("abort", onCallerAbort);
	let timer: ReturnType<typeof setTimeout> | undefined;
	const timeout = new Promise<null>((resolve) => {
		timer = setTimeout(() => {
			controller.abort();
			resolve(null);
		}, LOGOUT_TIMEOUT_MS);
	});
	try {
		const fetchImpl = transport.fetchImpl ?? fetch;
		const call = fetchImpl(`${base}/api/v1/logout`, {
			method: "GET",
			headers: { Authorization: `Bearer ${token}` },
			credentials: transport.credentials,
			redirect: "manual",
			signal: controller.signal,
		});
		const response = await Promise.race([call, timeout]);
		return !!response && response.ok;
	} catch {
		return false;
	} finally {
		clearTimeout(timer);
		transport.signal?.removeEventListener("abort", onCallerAbort);
	}
}
