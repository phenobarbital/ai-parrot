import type { AuthCredentials, AuthMethod, AuthPanelAction, AuthProvider, ProviderContext, ResolvedAuthConfig } from "./types";
import { mountAuthPanel } from "./panel";
import { createPasswordProvider } from "./password-provider";
import { TrocAuthError } from "./errors";
import { AUTH_BOOT_GLOBAL, AUTH_DENIED, AUTH_PROTOCOL_VERSION, AUTH_REQUEST, AUTH_TOKEN, type AuthDenyReason } from "./protocol";

const PARENT_TIMEOUT_MS = 5_000;

export interface AuthCore {
	ready(): Promise<AuthCredentials>;
	refresh(): Promise<AuthCredentials>;
	selectMethod(method: AuthMethod): Promise<void>;
	signOut(): Promise<void>;
	current(): AuthCredentials | null;
	allowedOrigins(): readonly string[];
}

type Deferred = { promise: Promise<AuthCredentials>; resolve(value: AuthCredentials): void; reject(reason: unknown): void };
type ActiveAttempt = { generation: number; controller: AbortController; deferred: Deferred; provider: AuthProvider; method: AuthMethod };

function deferred(): Deferred {
	let resolve!: (value: AuthCredentials) => void;
	let reject!: (reason: unknown) => void;
	const promise = new Promise<AuthCredentials>((resolvePromise, rejectPromise) => {
		resolve = resolvePromise;
		reject = rejectPromise;
	});
	return { promise, resolve, reject };
}

function isRecord(value: unknown): value is Record<string, unknown> {
	return !!value && typeof value === "object" && !Array.isArray(value);
}

function originOf(base: string): string {
	return new URL(base).origin;
}

function allowedBase(value: unknown, origins: readonly string[]): string | null {
	if (typeof value !== "string") return null;
	try {
		const url = new URL(value);
		if (url.username || url.password || url.search || url.hash || !origins.includes(url.origin)) return null;
		return `${url.origin}${url.pathname.replace(/\/+$/, "")}`;
	} catch {
		return null;
	}
}

function denialReason(value: unknown): AuthDenyReason | null {
	return value === "not_enabled" || value === "no_session" ? value : null;
}

/** Creates one C1 authentication session with optional explicitly trusted-parent credentials. */
export function createAuthCore(config: ResolvedAuthConfig): AuthCore {
	const resourceOrigins = Object.freeze([...new Set([originOf(config.apiBase), originOf(config.agentApiBase)])]);
	const transport = { base: config.authBase, credentials: "omit" as const };
	const passwordProvider = createPasswordProvider(transport);
	let credentials: AuthCredentials | null = null;
	let active: ActiveAttempt | null = null;
	let selected = config.method ?? (config.methods.includes("basic") ? "basic" : null);
	let generation = 0;
	let parentFlight: Promise<AuthCredentials> | null = null;
	let cancelParent: (() => void) | null = null;
	const panel = mountAuthPanel(document, (action) => {
		void handlePanelAction(action);
	});

	function clearCredentials(): void {
		credentials = null;
	}

	function cancelActive(reason: TrocAuthError = new TrocAuthError("cancelled")): void {
		const current = active;
		if (!current) return;
		active = null;
		current.controller.abort();
		current.provider.cancel();
		current.deferred.reject(reason);
	}

	/** Settles a pending parent handshake so that a late reply cannot publish credentials. */
	function dropParentFlight(): void {
		cancelParent?.();
		parentFlight = null;
	}

	function credentialsFor(token: string, expiresAt: number | null, source: AuthCredentials["source"]): AuthCredentials {
		return Object.freeze({
			token,
			token_type: "Bearer",
			expires_at: expiresAt === null ? null : Math.floor(expiresAt / 1000),
			api_base: config.apiBase,
			agent: Object.freeze({ name: config.agent, api_base: config.agentApiBase }),
			source,
		});
	}

	function providerFor(method: AuthMethod): AuthProvider {
		if (method !== "basic") throw new TrocAuthError("unsupported_method");
		return passwordProvider;
	}

	function begin(method: AuthMethod, reauthenticate = false): Promise<AuthCredentials> {
		cancelActive();
		clearCredentials();
		const provider = providerFor(method);
		const controller = new AbortController();
		const current: ActiveAttempt = { generation: ++generation, controller, deferred: deferred(), provider, method };
		active = current;
		const context: ProviderContext = {
			method,
			signal: controller.signal,
			render: (state) => {
				// Still the latest attempt: the provider renders `signedIn` after publish() has cleared `active`.
				if (generation === current.generation && !controller.signal.aborted) panel.render(state);
			},
			publish: (token, expiresAt) => {
				if (active?.generation !== current.generation || controller.signal.aborted || !token) return;
				const next = credentialsFor(token, expiresAt, "standalone");
				credentials = next;
				active = null;
				current.deferred.resolve(next);
			},
		};
		void (reauthenticate ? provider.reauthenticate(context) : provider.start(context)).catch(() => {
			if (active?.generation === current.generation) cancelActive(new TrocAuthError("unauthorized"));
		});
		return current.deferred.promise;
	}

	function parentEnabled(): { nonce: string; origin: string } | null {
		if (!config.parentOrigin || window.parent === window) return null;
		const boot = (window as unknown as Record<string, unknown>)[AUTH_BOOT_GLOBAL];
		if (!isRecord(boot) || boot.v !== AUTH_PROTOCOL_VERSION || typeof boot.nonce !== "string" || !boot.nonce) return null;
		return { nonce: boot.nonce, origin: config.parentOrigin };
	}

	function parentHandshake(): Promise<AuthCredentials> {
		const enabled = parentEnabled();
		if (!enabled) return begin(selected ?? "basic");
		if (parentFlight) return parentFlight;
		const flight: Promise<AuthCredentials> = new Promise<AuthCredentials>((resolve, reject) => {
			const finish = (result: () => void): void => {
				clearTimeout(timer);
				window.removeEventListener("message", onMessage);
				cancelParent = null;
				result();
			};
			const onMessage = (event: MessageEvent): void => {
				if (event.origin !== enabled.origin || event.source !== window.parent || !isRecord(event.data)) return;
				const data = event.data;
				if (data.v !== AUTH_PROTOCOL_VERSION || data.nonce !== enabled.nonce) return;
				if (data.type === AUTH_DENIED) {
					const reason = denialReason(data.reason);
					finish(() => reject(new TrocAuthError(reason ?? "bad_reply")));
					return;
				}
				if (data.type !== AUTH_TOKEN || data.token_type !== "Bearer" || typeof data.token !== "string" || !data.token) return;
				if (data.expires_at !== null && (typeof data.expires_at !== "number" || !Number.isFinite(data.expires_at))) return;
				const apiBase = allowedBase(data.api_base, resourceOrigins);
				const agent = isRecord(data.agent) ? data.agent : null;
				const agentBase = agent && allowedBase(agent.api_base, resourceOrigins);
				if (!apiBase || !agentBase || !agent) {
					finish(() => reject(new TrocAuthError("bad_reply")));
					return;
				}
				const name = typeof agent.name === "string" && agent.name ? agent.name : null;
				const next: AuthCredentials = Object.freeze({
					token: data.token,
					token_type: "Bearer",
					expires_at: data.expires_at,
					api_base: apiBase,
					agent: Object.freeze({ name, api_base: agentBase }),
					source: "parent",
				});
				finish(() => {
					credentials = next;
					resolve(next);
				});
			};
			const timer = setTimeout(() => finish(() => reject(new TrocAuthError("parent_timeout"))), PARENT_TIMEOUT_MS);
			cancelParent = () => finish(() => reject(new TrocAuthError("cancelled")));
			window.addEventListener("message", onMessage);
			window.parent.postMessage({ type: AUTH_REQUEST, v: AUTH_PROTOCOL_VERSION, nonce: enabled.nonce }, enabled.origin);
		}).finally(() => {
			if (parentFlight === flight) parentFlight = null;
		});
		parentFlight = flight;
		return flight;
	}

	async function handlePanelAction(action: AuthPanelAction): Promise<void> {
		if (action.kind === "select") {
			await selectMethod(action.method);
			return;
		}
		if (action.kind === "cancel") {
			cancelActive();
			return;
		}
		if (action.kind === "signOut") {
			await signOut();
			return;
		}
		// After sign-out the password form is open without an attempt; submitting it starts one.
		if (!active && action.kind === "password" && !parentEnabled()) {
			void begin(selected ?? "basic").catch(() => undefined);
		}
		await active?.provider.handle(action);
	}

	async function selectMethod(method: AuthMethod): Promise<void> {
		if (!config.methods.includes(method)) throw new TrocAuthError("unsupported_method");
		cancelActive();
		dropParentFlight();
		clearCredentials();
		try {
			await passwordProvider.signOut();
		} finally {
			selected = method;
		}
		void begin(method).catch(() => undefined);
	}

	async function signOut(): Promise<void> {
		cancelActive();
		dropParentFlight();
		clearCredentials();
		await passwordProvider.signOut();
		if (!active && !parentEnabled()) panel.render({ kind: "password" });
	}

	return {
		ready(): Promise<AuthCredentials> {
			if (credentials) return Promise.resolve(credentials);
			if (parentEnabled()) return parentHandshake();
			return active?.deferred.promise ?? begin(selected ?? "basic");
		},
		refresh(): Promise<AuthCredentials> {
			if (parentEnabled()) return parentHandshake();
			return active?.deferred.promise ?? begin(selected ?? "basic", true);
		},
		selectMethod,
		signOut,
		current: () => credentials,
		allowedOrigins: () => resourceOrigins,
	};
}
