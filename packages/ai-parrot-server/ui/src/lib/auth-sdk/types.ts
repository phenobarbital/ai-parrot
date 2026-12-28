/**
 * FEAT-1069 M1 — shared typed configuration, provider and protocol contracts for the standalone auth SDK
 * and the native login. Type-only module: it has no runtime imports, so config.ts and password-client.ts
 * can depend on it without a cycle.
 */

export type AuthMethod = "basic" | "device" | "azure" | "adfs";

export interface DeviceProfile {
	clientId: string;
	scope: string;
}

export interface PublicAuthConfig {
	methods: AuthMethod[];
	loginBase: string | null;
	hasLocalLogin?: boolean;
	standaloneDevice: DeviceProfile | null;
	nativeDevice: DeviceProfile | null;
}

export interface AuthOptions {
	apiBase?: string;
	authBase?: string;
	loginBase?: string;
	agentApiBase?: string;
	agent?: string;
	methods?: AuthMethod[];
	method?: AuthMethod;
	deviceClientId?: string;
	deviceScope?: string;
	parentOrigin?: string;
}

export interface ResolvedAuthConfig {
	apiBase: string;
	authBase: string;
	loginBase: string | null;
	agentApiBase: string;
	/** True when the page itself set the agent host, which then wins over the one a trusted parent replies with. */
	agentApiBaseDeclared?: boolean;
	agent: string | null;
	methods: AuthMethod[];
	method: AuthMethod | null;
	standaloneDevice: DeviceProfile | null;
	nativeDevice: DeviceProfile | null;
	parentOrigin: string | null;
}

export interface AuthCredentials {
	token: string;
	token_type: "Bearer";
	expires_at: number | null;
	api_base: string;
	agent: { name: string | null; api_base: string };
	source: "parent" | "standalone";
}

export interface AgentOptions {
	agent?: string;
	session_id?: string;
	output_mode?: string;
}

export interface MfaChallenge {
	challenge: string;
	providers: string[];
	preferred: string | null;
	/** Account name of the password step, kept for the session that MFA produces. */
	username?: string;
	/** Epoch milliseconds on the device clock; fixed when the challenge is issued and never extended. */
	expiresAt: number;
}

/**
 * Safe refusal reasons. Only these codes reach the panel: server bodies, status text and
 * credentials are never copied into an outcome.
 */
export type RefusalReason =
	| "bad_credentials"
	| "invalid_code"
	| "challenge_expired"
	| "rate_limited"
	| "strong_factor_required"
	| "no_factor_available"
	| "mfa_unavailable"
	| "account_disabled"
	| "network"
	| "redirect"
	| "cancelled"
	| "unknown";

export type LoginOutcome =
	| { kind: "session"; envelope: Record<string, unknown>; token: string; expiresAt: number | null }
	| { kind: "mfa"; challenge: MfaChallenge }
	| { kind: "refused"; reason: string; attemptsRemaining?: number };

export interface LoginTransport {
	base: string;
	credentials: "omit" | "include";
	fetchImpl?: typeof fetch;
	signal?: AbortSignal;
	/** Accept plain HTTP: only for an application calling its own origin. */
	allowInsecure?: boolean;
}

export type AuthPanelAction =
	| { kind: "select"; method: AuthMethod }
	| { kind: "password"; username: string; password: string }
	| { kind: "verify"; provider: string; code: string }
	| { kind: "resend" | "cancel" | "signIn" | "signOut" | "newCode" };

/** `methods`, when it has more than one entry, lets the panel offer a switch to another sign-in method. */
export type AuthPanelState =
	| { kind: "choose"; methods: AuthMethod[] }
	| { kind: "password"; message?: string; methods?: AuthMethod[] }
	| { kind: "mfa"; challenge: MfaChallenge; message?: string; methods?: AuthMethod[] }
	| { kind: "pair"; userCode: string; verificationUrl: string; expiresAt: number; message?: string; methods?: AuthMethod[] }
	/** `canRetry` offers a new device code. */
	| { kind: "signedOut" }
	| { kind: "signedIn" | "waiting" | "error"; message?: string; methods?: AuthMethod[]; canRetry?: boolean };

export interface AuthPanel {
	render(state: AuthPanelState): void;
	destroy(): void;
}

export interface ProviderContext {
	method: AuthMethod;
	signal: AbortSignal;
	render(state: AuthPanelState): void;
	publish(token: string, expiresAt: number | null): void;
}

export interface AuthProvider {
	start(context: ProviderContext): Promise<void>;
	handle(action: AuthPanelAction): Promise<void>;
	reauthenticate(context: ProviderContext): Promise<void>;
	cancel(): void;
	signOut(): Promise<void>;
	/** False when the session cannot be renewed without pairing again. */
	renewable?(): boolean;
}

/** Stable error codes thrown by config and transport validation (messages are these codes only). */
export type AuthErrorReason =
	| "missing_api_base"
	| "invalid_base"
	| "insecure_base"
	| "base_userinfo"
	| "base_query_or_fragment"
	| "unknown_method"
	| "invalid_parent_origin";
