import type { TrocAuthErrorCode } from "./protocol";

const AUTH_MESSAGES: Record<TrocAuthErrorCode, string> = {
	parent_timeout: "The trusted parent did not answer the sign-in request in time.",
	no_session: "The trusted parent has no active session.",
	not_enabled: "Parent sign-in is not enabled for this page.",
	no_provider: "No sign-in provider is available for this page.",
	bad_reply: "The sign-in response was invalid.",
	unauthorized: "The session is not authorized. Sign in again.",
	provider_locked: "The sign-in provider is already active.",
	bad_grant: "The sign-in grant was invalid.",
	cancelled: "The sign-in request was cancelled.",
	unsupported_method: "The selected sign-in method is unavailable.",
};

function safeRaw(raw: unknown): Record<string, number | string> | undefined {
	if (!raw || typeof raw !== "object" || Array.isArray(raw)) return undefined;
	const candidate = raw as Record<string, unknown>;
	const result: Record<string, number | string> = {};
	if (typeof candidate.status === "number" && Number.isFinite(candidate.status)) result.status = candidate.status;
	if (typeof candidate.code === "string" && /^[a-z0-9_-]{1,64}$/i.test(candidate.code)) {
		result.code = candidate.code;
	}
	return Object.keys(result).length > 0 ? result : undefined;
}

/** A stable, token-safe public authentication failure. */
export class TrocAuthError extends Error {
	public readonly code: TrocAuthErrorCode;

	constructor(code: TrocAuthErrorCode, _message?: string) {
		super(AUTH_MESSAGES[code]);
		this.name = "TrocAuthError";
		this.code = code;
	}
}

/** A stable, token-safe public HTTP failure. */
export class ApiError extends Error {
	public readonly code: string;
	public readonly status?: number;
	public readonly raw?: Record<string, number | string>;

	constructor(_message: string, code: string, status?: number, raw?: unknown) {
		super("Authentication request failed.");
		this.name = "ApiError";
		this.code = /^[a-z0-9_-]{1,64}$/i.test(code) ? code : "unknown";
		this.status = typeof status === "number" && Number.isFinite(status) ? status : undefined;
		this.raw = safeRaw(raw);
	}
}

/** A 401 that is an authorization refusal by policy, not an expired session. */
export function isPolicyDenial(data: unknown, ...messages: string[]): boolean {
	const body = data && typeof data === "object" && !Array.isArray(data) ? (data as Record<string, unknown>) : {};
	const code = typeof body.code === "string" ? body.code : "";
	return !!body.policy || code.startsWith("policy_") || messages.some((message) => /policy/i.test(message));
}
