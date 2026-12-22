import type { AxiosInstance } from "axios";

import { fetchPublicAuthConfig, resolveAuthConfig } from "./config";
import { createAuthCore, trustedParent, type AuthCore } from "./core";
import { TrocAuthError, ApiError } from "./errors";
import { createAuthHttp } from "./http";
import type { AgentOptions, AuthCredentials, AuthMethod, AuthOptions, ResolvedAuthConfig } from "./types";

export interface ParrotAuthApi {
	readonly version: string;
	ready(): Promise<AuthCredentials>;
	refresh(): Promise<AuthCredentials>;
	getAccessToken(): Promise<string>;
	readonly http: AxiosInstance;
	query(slug: string, params?: Record<string, unknown>): Promise<unknown>;
	agent(message: string, context?: unknown, options?: AgentOptions): Promise<unknown>;
	configure(options: AuthOptions): void;
	selectMethod(method: AuthMethod): Promise<void>;
	signOut(): Promise<void>;
	readonly TrocAuthError: typeof TrocAuthError;
	readonly ApiError: typeof ApiError;
}

const VERSION = "1.0.0";
const API_PATH_SEGMENT = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
const DISCOVERY_TIMEOUT_MS = 5_000;
/** Shared on the window, so that a second copy of the script reuses the first instance. */
const INSTALLED = Symbol.for("parrot.auth.v1");
type Installable = Window & { [INSTALLED]?: ParrotAuthApi };

function scriptOptions(root: Window, script: HTMLScriptElement | null): AuthOptions {
	const origin = script?.src ? new URL(script.src, root.location.href).origin : root.location.origin;
	// An offline copy (file:, opaque origin) has no default base: the page must supply one.
	const base = /^https?:/.test(origin) ? origin : undefined;
	const value = (name: string): string | undefined => script?.dataset[name];
	const methods = value("methods")
		?.split(",")
		.map((method) => method.trim())
		.filter(Boolean) as AuthMethod[] | undefined;
	return {
		apiBase: value("apiBase") ?? value("agentApiBase") ?? base,
		authBase: value("authBase"),
		loginBase: value("loginBase"),
		agentApiBase: value("agentApiBase"),
		agent: value("agent"),
		methods,
		method: value("method") as AuthMethod | undefined,
		deviceClientId: value("deviceClientId"),
		deviceScope: value("deviceScope"),
		parentOrigin: value("parentOrigin"),
	};
}

function assertPathSegment(value: string, name: string): void {
	if (!API_PATH_SEGMENT.test(value)) throw new ApiError("Authentication request failed.", `invalid_${name}`);
}

/** The deployment is only asked for what the page did not state: the methods or a device client. */
function needsDiscovery(options: AuthOptions): boolean {
	if (!options.methods) return true;
	return options.deviceClientId === undefined && options.methods.some((method) => method !== "basic");
}

/** Resolve explicit options over the public deployment configuration; a failed discovery changes nothing. */
async function discoverConfig(options: AuthOptions, explicit: ResolvedAuthConfig): Promise<ResolvedAuthConfig> {
	const controller = new AbortController();
	const timer = setTimeout(() => controller.abort(), DISCOVERY_TIMEOUT_MS);
	try {
		const defaults = await fetchPublicAuthConfig(explicit.apiBase, controller.signal);
		return defaults ? resolveAuthConfig(options, defaults) : explicit;
	} finally {
		clearTimeout(timer);
	}
}

/** Install the single ParrotAuth object and its backwards-compatible TrocAuth alias. */
export function installParrotAuth(root: Window, script: HTMLScriptElement | null): ParrotAuthApi {
	const existing = (root as Installable)[INSTALLED];
	if (existing) return existing;

	let options = scriptOptions(root, script);
	let current: AuthCore | null = null;
	let started = false;

	let building: Promise<AuthCore> | null = null;

	function build(config: ResolvedAuthConfig): AuthCore {
		// Nothing usable (for example device-only and discovery failed): a later call retries.
		if (!config.methods.length && !trustedParent(root, config.parentOrigin)) throw new TrocAuthError("no_provider");
		current = createAuthCore(config);
		return current;
	}

	// The core (and its panel) is built on first use, so configure() can still supply the bases.
	// Without anything to discover it is built at once, keeping the first ready() single-flight.
	function withCore<T>(use: (core: AuthCore) => Promise<T>): Promise<T> {
		if (current) return use(current);
		if (!building) {
			// An invalid configuration throws here and stays open to configure().
			const explicit = resolveAuthConfig(options);
			const inNavigatorFrame = explicit.parentOrigin !== null && root.parent !== root;
			const waitForBoot = inNavigatorFrame && !trustedParent(root, explicit.parentOrigin)
				&& root.document.readyState === "loading";
			const discover = () => needsDiscovery(options) && !trustedParent(root, explicit.parentOrigin);
			if (!waitForBoot && !discover()) {
				const core = build(explicit);
				started = true;
				return use(core);
			}
			started = true;
			// HtmlContent appends its boot script after the report's inline ready() call.
			const parsed = waitForBoot
				? new Promise<void>((resolve) => root.document.addEventListener("DOMContentLoaded", () => resolve(), { once: true }))
				: Promise.resolve();
			building = parsed
				.then(() => discover() ? discoverConfig(options, explicit) : explicit)
				.then(build)
				.catch((error: unknown) => {
					building = null;
					started = false;
					throw error;
				});
		}
		return building.then(use);
	}

	const lazyCore: AuthCore = {
		ready: async () => withCore((core) => core.ready()),
		refresh: async () => withCore((core) => core.refresh()),
		selectMethod: async (method) => withCore((core) => core.selectMethod(method)),
		signOut: async () => {
			const built = current ?? (await building?.catch(() => null));
			await built?.signOut();
		},
		current: () => current?.current() ?? null,
		// The origins come from the explicit bases, which discovery never changes.
		invalidate: (token) => current?.invalidate?.(token),
		allowedOrigins: () => {
			if (current) return current.allowedOrigins();
			const config = resolveAuthConfig(options);
			started = true;
			return [...new Set([config.apiBase, config.agentApiBase].map((base) => new URL(base).origin))];
		},
	};
	const http = createAuthHttp(lazyCore);

	const api: ParrotAuthApi = {
		version: VERSION,
		ready: async () => lazyCore.ready(),
		refresh: async () => lazyCore.refresh(),
		getAccessToken: async () => (await api.ready()).token,
		http,
		query: async (slug, params) => {
			assertPathSegment(slug, "slug");
			const response = await http.get(`/api/v2/services/queries/${encodeURIComponent(slug)}`, { params });
			return response.data;
		},
		agent: async (message, context, agentOptions) => {
			if (typeof message !== "string" || !message.trim()) {
				throw new ApiError("Authentication request failed.", "invalid_message");
			}
			// Reject a bad name before a sign-in is requested.
			if (agentOptions?.agent) assertPathSegment(agentOptions.agent, "agent");
			const grant = (await api.ready()).agent;
			const agent = agentOptions?.agent ?? grant.name;
			if (!agent) throw new ApiError("Authentication request failed.", "missing_agent");
			assertPathSegment(agent, "agent");
			const response = await http.post(
				`/api/v1/agents/chat/${encodeURIComponent(agent)}`,
				{
					query: message,
					context,
					session_id: agentOptions?.session_id,
					output_mode: agentOptions?.output_mode,
				},
				{ baseURL: grant.api_base },
			);
			return response.data;
		},
		configure: (next) => {
			if (started) throw new TrocAuthError("provider_locked");
			const merged = { ...options, ...next };
			resolveAuthConfig(merged);
			options = merged;
		},
		selectMethod: async (method) => lazyCore.selectMethod(method),
		signOut: () => lazyCore.signOut(),
		TrocAuthError,
		ApiError,
	};

	(root as Installable)[INSTALLED] = api;
	(root as Window & { ParrotAuth?: ParrotAuthApi; TrocAuth?: ParrotAuthApi }).ParrotAuth = api;
	(root as Window & { ParrotAuth?: ParrotAuthApi; TrocAuth?: ParrotAuthApi }).TrocAuth = api;
	return api;
}


// Loaded as a classic <script>: publish the API with that tag's data attributes.
if (typeof document !== "undefined" && document.currentScript instanceof HTMLScriptElement) {
	installParrotAuth(window, document.currentScript);
}
