/**
 * FEAT-1069 M1 — validate and merge the trusted public, script and explicit auth options.
 *
 * Precedence: explicit options (including script attributes already mapped by the caller) win over the
 * public deployment configuration; the deployment configuration wins over built-in defaults. There are no
 * TROC-specific constants. C1 (BasicAuth/MFA) needs no device configuration; C2 (device and federated
 * methods) is disabled whenever its profile is incomplete or its scope is not allowed.
 */
import type {
	AuthMethod,
	AuthOptions,
	DeviceProfile,
	PublicAuthConfig,
	ResolvedAuthConfig,
} from "./types";

const KNOWN_METHODS: readonly AuthMethod[] = ["basic", "device", "azure", "adfs"];
/** Methods that need the device (C2) profile to work. */
const C2_METHODS: readonly AuthMethod[] = ["device", "azure", "adfs"];
const LOOPBACK_HOSTS: readonly string[] = ["localhost", "127.0.0.1", "[::1]"];
const DISCOVERY_TIMEOUT_MS = 5_000;
const DEFAULT_DEVICE_SCOPE = "read";
const DISALLOWED_SCOPE_TOKENS: readonly string[] = ["offline_access"];
const CLIENT_ID_PATTERN = /^[A-Za-z0-9._~:-]{1,200}$/;
/** RFC 6749 scope-token characters, separated by single spaces. */
const SCOPE_PATTERN = /^[\x21\x23-\x5B\x5D-\x7E]+( [\x21\x23-\x5B\x5D-\x7E]+)*$/;

/**
 * Normalize an absolute HTTPS base (HTTP only for loopback development).
 * Rejects userinfo, query and fragment. Returns origin plus path without trailing slashes.
 *
 * @throws {Error} with message `insecure_base`, `base_userinfo`, `base_query_or_fragment` or `invalid_base`.
 */
export function normalizeBase(value: string, options: { allowInsecure?: boolean } = {}): string {
	let url: URL;
	try {
		url = new URL(value);
	} catch {
		throw new Error("invalid_base");
	}
	const secure =
		url.protocol === "https:" ||
		(url.protocol === "http:" && (options.allowInsecure === true || LOOPBACK_HOSTS.includes(url.hostname)));
	if (!secure) throw new Error("insecure_base");
	if (url.username || url.password) throw new Error("base_userinfo");
	if (url.search || url.hash || value.includes("?") || value.includes("#")) {
		throw new Error("base_query_or_fragment");
	}
	return `${url.origin}${url.pathname.replace(/\/+$/, "")}`;
}

/** Explicit method list: every entry must be a known method, duplicates removed in order. */
function normalizeMethods(methods: readonly string[]): AuthMethod[] {
	const result: AuthMethod[] = [];
	for (const method of methods) {
		if (!(KNOWN_METHODS as readonly string[]).includes(method)) throw new Error("unknown_method");
		if (!result.includes(method as AuthMethod)) result.push(method as AuthMethod);
	}
	return result;
}

/**
 * Build a device profile, or null (C2 disabled) when the client ID is absent or malformed, or when the scope
 * is not a valid scope list or requests `offline_access`. An empty scope falls back to the least-privilege
 * default `read`.
 */
export function normalizeDevice(clientId: string | undefined, scope: string | undefined): DeviceProfile | null {
	const id = (clientId ?? "").trim();
	if (!CLIENT_ID_PATTERN.test(id)) return null;
	const requested = (scope ?? "").trim().replace(/\s+/g, " ") || DEFAULT_DEVICE_SCOPE;
	if (!SCOPE_PATTERN.test(requested)) return null;
	const tokens = requested.split(" ");
	if (tokens.some((token) => DISALLOWED_SCOPE_TOKENS.includes(token))) return null;
	return { clientId: id, scope: requested };
}

/**
 * Merge explicit options over the public deployment configuration and built-in defaults.
 *
 * Effective methods are the explicit list intersected with the server-advertised list (when both exist),
 * defaulting to `basic` when neither is given. Any C2 method is dropped when no standalone device profile
 * is complete.
 *
 * @param options - Explicit options; `apiBase` is required (an offline copy must set it explicitly).
 * @param defaults - Public deployment configuration, if discovery succeeded.
 * @returns The validated, normalized configuration.
 * @throws {Error} `missing_api_base` or a base/method validation code; nothing is partially resolved.
 */
export function resolveAuthConfig(options: AuthOptions, defaults?: PublicAuthConfig): ResolvedAuthConfig {
	if (!options.apiBase) throw new Error("missing_api_base");
	const apiBase = normalizeBase(options.apiBase);
	const authBase = normalizeBase(options.authBase ?? apiBase);
	const entry = options.loginBase ?? defaults?.loginBase ?? (defaults?.hasLocalLogin ? apiBase : null);
	const loginBase = entry === null ? null : normalizeBase(entry);
	const agentApiBase = normalizeBase(options.agentApiBase ?? apiBase);
	const agent = options.agent?.trim() ? options.agent.trim() : null;

	const explicit = options.methods ? normalizeMethods(options.methods) : null;
	const advertised = defaults ? normalizeMethods(defaults.methods) : null;
	let methods: AuthMethod[];
	if (explicit && advertised) methods = explicit.filter((m) => advertised.includes(m));
	else methods = explicit ?? advertised ?? ["basic"];

	const advertisedDevice = defaults?.standaloneDevice ?? null;
	const hasExplicitDevice = options.deviceClientId !== undefined || options.deviceScope !== undefined;
	// An explicit client ID never inherits the advertised scope; an explicit scope applies to either client.
	const standaloneDevice = hasExplicitDevice
		? normalizeDevice(
				options.deviceClientId ?? advertisedDevice?.clientId,
				options.deviceScope ?? (options.deviceClientId === undefined ? advertisedDevice?.scope : undefined),
			)
		: advertisedDevice && normalizeDevice(advertisedDevice.clientId, advertisedDevice.scope);
	if (!standaloneDevice) {
		methods = methods.filter((m) => !C2_METHODS.includes(m));
	}

	const method = options.method && methods.includes(options.method) ? options.method : null;

	let parentOrigin: string | null = null;
	if (options.parentOrigin) {
		try {
			parentOrigin = new URL(normalizeBase(options.parentOrigin)).origin;
		} catch {
			throw new Error("invalid_parent_origin");
		}
	}

	return {
		apiBase,
		authBase,
		loginBase,
		agentApiBase,
		agentApiBaseDeclared: options.agentApiBase !== undefined,
		agent,
		methods,
		method,
		standaloneDevice,
		nativeDevice: defaults?.nativeDevice ?? null,
		parentOrigin,
	};
}

function isRecord(value: unknown): value is Record<string, unknown> {
	return !!value && typeof value === "object" && !Array.isArray(value);
}

/** Keep only known, unique methods from a server reply; unknown entries are dropped, never trusted. */
function sanitizeAdvertised(value: unknown): AuthMethod[] | null {
	if (!Array.isArray(value)) return null;
	const result: AuthMethod[] = [];
	for (const entry of value) {
		if (typeof entry === "string" && (KNOWN_METHODS as readonly string[]).includes(entry)) {
			if (!result.includes(entry as AuthMethod)) result.push(entry as AuthMethod);
		}
	}
	return result;
}

function sanitizeDevice(value: unknown): DeviceProfile | null {
	if (!isRecord(value)) return null;
	return normalizeDevice(
		typeof value.clientId === "string" ? value.clientId : undefined,
		typeof value.scope === "string" ? value.scope : undefined,
	);
}

/**
 * Fetch the public, non-secret deployment configuration. The request carries no cookies and no bearer.
 * Any failure (invalid base, network, redirect, non-2xx, malformed body) resolves to null so the caller can
 * fall back to native BasicAuth; it never throws.
 *
 * @param apiBase - Trusted API origin (validated with the same rules as resolveAuthConfig).
 * @param signal - Optional abort signal.
 * @returns The sanitized public configuration, or null.
 */
export async function fetchPublicAuthConfig(
	apiBase: string,
	signal?: AbortSignal,
): Promise<PublicAuthConfig | null> {
	let base: string;
	try {
		base = normalizeBase(apiBase);
	} catch {
		return null;
	}
	// Always bounded, so that a hung server falls back to native BasicAuth.
	const bounded = new AbortController();
	const abort = (): void => bounded.abort();
	if (signal?.aborted) abort();
	signal?.addEventListener("abort", abort, { once: true });
	const timer = setTimeout(abort, DISCOVERY_TIMEOUT_MS);
	try {
		const response = await fetch(`${base}/sdk/auth/v1/config.json`, {
			method: "GET",
			credentials: "omit",
			redirect: "error",
			headers: { Accept: "application/json" },
			signal: bounded.signal,
		});
		if (!response.ok) return null;
		const body: unknown = await response.json();
		if (!isRecord(body)) return null;
		const methods = sanitizeAdvertised(body.methods);
		if (!methods) return null;
		let loginBase: string | null = null;
		if (typeof body.loginBase === "string") {
			try {
				loginBase = normalizeBase(body.loginBase);
			} catch {
				loginBase = null;
			}
		}
		return {
			methods,
			loginBase,
			hasLocalLogin: body.hasLocalLogin === true,
			standaloneDevice: sanitizeDevice(body.standaloneDevice),
			nativeDevice: sanitizeDevice(body.nativeDevice),
		};
	} catch {
		return null;
	} finally {
		clearTimeout(timer);
		signal?.removeEventListener("abort", abort);
	}
}
