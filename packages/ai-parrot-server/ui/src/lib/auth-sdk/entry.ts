import type { AxiosInstance } from "axios";

import { resolveAuthConfig } from "./config";
import { createAuthCore, type AuthCore } from "./core";
import { TrocAuthError, ApiError } from "./errors";
import { createAuthHttp } from "./http";
import type { AgentOptions, AuthCredentials, AuthMethod, AuthOptions } from "./types";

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
const installed = new WeakMap<object, ParrotAuthApi>();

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

/** Install the single ParrotAuth object and its backwards-compatible TrocAuth alias. */
export function installParrotAuth(root: Window, script: HTMLScriptElement | null): ParrotAuthApi {
	const existing = installed.get(root);
	if (existing) return existing;

	let options = scriptOptions(root, script);
	let current: AuthCore | null = null;
	let started = false;

	// The core (and its panel) is built on first use, so configure() can still supply the bases.
	function core(): AuthCore {
		current ??= createAuthCore(resolveAuthConfig(options));
		started = true;
		return current;
	}

	const lazyCore: AuthCore = {
		ready: () => core().ready(),
		refresh: () => core().refresh(),
		selectMethod: (method) => core().selectMethod(method),
		signOut: async () => current?.signOut(),
		current: () => current?.current() ?? null,
		allowedOrigins: () => core().allowedOrigins(),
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

	installed.set(root, api);
	(root as Window & { ParrotAuth?: ParrotAuthApi; TrocAuth?: ParrotAuthApi }).ParrotAuth = api;
	(root as Window & { ParrotAuth?: ParrotAuthApi; TrocAuth?: ParrotAuthApi }).TrocAuth = api;
	return api;
}


// Loaded as a classic <script>: publish the API with that tag's data attributes.
if (typeof document !== "undefined" && document.currentScript instanceof HTMLScriptElement) {
	installParrotAuth(window, document.currentScript);
}
