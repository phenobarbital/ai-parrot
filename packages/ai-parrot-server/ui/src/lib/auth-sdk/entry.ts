import type { AxiosInstance } from "axios";

import { resolveAuthConfig } from "./config";
import { createAuthCore } from "./core";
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
	const base = script?.src ? new URL(script.src, root.location.href).origin : root.location.origin;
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
	let config = resolveAuthConfig(options);
	let core = createAuthCore(config);
	let http = createAuthHttp(core);
	let started = false;

	const api: ParrotAuthApi = {
		version: VERSION,
		ready: async () => {
			started = true;
			return core.ready();
		},
		refresh: async () => {
			started = true;
			return core.refresh();
		},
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
			const agent = agentOptions?.agent ?? config.agent;
			if (!agent) throw new ApiError("Authentication request failed.", "missing_agent");
			assertPathSegment(agent, "agent");
			const response = await http.post(`/api/v1/agents/chat/${encodeURIComponent(agent)}`, {
				message,
				context,
				session_id: agentOptions?.session_id,
				output_mode: agentOptions?.output_mode,
			});
			return response.data;
		},
		configure: (next) => {
			if (started || core.current()) throw new TrocAuthError("provider_locked");
			options = { ...options, ...next };
			config = resolveAuthConfig(options);
			core = createAuthCore(config);
			http = createAuthHttp(core);
			(api as { http: AxiosInstance }).http = http;
		},
		selectMethod: async (method) => {
			started = true;
			await core.selectMethod(method);
		},
		signOut: () => core.signOut(),
		TrocAuthError,
		ApiError,
	};

	installed.set(root, api);
	(root as Window & { ParrotAuth?: ParrotAuthApi; TrocAuth?: ParrotAuthApi }).ParrotAuth = api;
	(root as Window & { ParrotAuth?: ParrotAuthApi; TrocAuth?: ParrotAuthApi }).TrocAuth = api;
	return api;
}

