import type { AuthCredentials, AuthMethod, AuthPanelAction, AuthProvider, ProviderContext, ResolvedAuthConfig } from "./types";
import { mountAuthPanel } from "./panel";
import { createPasswordProvider } from "./password-provider";
import { createDeviceProvider } from "./device-provider";
import { TrocAuthError } from "./errors";
import { AUTH_BOOT_GLOBAL, AUTH_DENIED, AUTH_PROTOCOL_VERSION, AUTH_REQUEST, AUTH_TOKEN, type AuthDenyReason } from "./protocol";

const PARENT_TIMEOUT_MS = 5_000;
/** Parent and device credentials are renewed this long before they expire. */
const RENEW_MARGIN_MS = 30_000;
/** Pause after a failed early renewal while the previous token is still valid. */
const RENEW_RETRY_MS = 10_000;

export interface AuthCore {
	ready(): Promise<AuthCredentials>;
	refresh(): Promise<AuthCredentials>;
	selectMethod(method: AuthMethod): Promise<void>;
	signOut(): Promise<void>;
	current(): AuthCredentials | null;
	allowedOrigins(): readonly string[];
	/** Drops `token` if it is still the published credential. */
	invalidate?(token: string): void;
}

type Deferred = { promise: Promise<AuthCredentials>; resolve(value: AuthCredentials): void; reject(reason: unknown): void };
type ActiveAttempt = {
	generation: number;
	controller: AbortController;
	deferred: Deferred;
	provider: AuthProvider;
	/** Still-valid credentials restored when an early renewal fails. */
	fallback: AuthCredentials | null;
};
type BeginOptions = { reauthenticate?: boolean; waiters?: Deferred | null; fallback?: AuthCredentials | null };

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

function millisecondsLeft(value: AuthCredentials): number {
	return value.expires_at === null ? Number.POSITIVE_INFINITY : value.expires_at * 1000 - Date.now();
}

function denialReason(value: unknown): AuthDenyReason | null {
	return value === "not_enabled" || value === "no_session" ? value : null;
}

/** Identify an opted-in Navigator frame after its host boot script has run. */
export function trustedParent(root: Window, parentOrigin: string | null): { nonce: string; origin: string } | null {
	if (!parentOrigin || root.parent === root) return null;
	const boot = (root as unknown as Record<string, unknown>)[AUTH_BOOT_GLOBAL];
	if (!isRecord(boot) || boot.v !== AUTH_PROTOCOL_VERSION || typeof boot.nonce !== "string" || !boot.nonce) return null;
	return { nonce: boot.nonce, origin: parentOrigin };
}

/**
 * Creates one authentication session over the enabled C1 and C2 methods, with optional explicitly
 * trusted-parent credentials. Only one provider attempt exists at a time.
 */
export function createAuthCore(config: ResolvedAuthConfig): AuthCore {
	const resourceOrigins = Object.freeze([...new Set([originOf(config.apiBase), originOf(config.agentApiBase)])]);
	const transport = { base: config.authBase, credentials: "omit" as const };
	// With several methods and none requested, the user chooses.
	const initial = config.method ?? (config.methods.length === 1 ? config.methods[0] : null);
	let passwordProvider: AuthProvider | null = null;
	let deviceProvider: AuthProvider | null = null;
	let credentials: AuthCredentials | null = null;
	let active: ActiveAttempt | null = null;
	/** Waiters of an open method chooser. */
	let choice: Deferred | null = null;
	let selected: AuthMethod | null = initial;
	/** Method that last published credentials; it decides how they are renewed. */
	let sessionMethod: AuthMethod | null = null;
	let retryRenewalAt = 0;
	let generation = 0;
	let parentFlight: Promise<AuthCredentials> | null = null;
	let cancelParent: (() => void) | null = null;
	const panel = mountAuthPanel(document, (action) => {
		void handlePanelAction(action).catch(() => undefined);
	});

	function clearCredentials(): void {
		credentials = null;
	}

	function needsRenewal(value: AuthCredentials): boolean {
		const left = millisecondsLeft(value);
		if (left <= 0) return true;
		// A password session has nothing to renew with, so it is only replaced once expired.
		// A password session or a grant without a refresh token has nothing to renew with: replace it on expiry.
		const early =
			value.source === "parent" || (sessionMethod !== "basic" && deviceProvider?.renewable?.() !== false);
		return early && left <= RENEW_MARGIN_MS && Date.now() >= retryRenewalAt;
	}

	/** Stops the current attempt without settling its waiters. */
	function detach(): ActiveAttempt | null {
		const current = active;
		if (!current) return null;
		active = null;
		current.controller.abort();
		current.provider.cancel();
		return current;
	}

	function cancelActive(reason: TrocAuthError = new TrocAuthError("cancelled")): void {
		detach()?.deferred.reject(reason);
	}

	function cancelPending(): void {
		cancelActive();
		const waiting = choice;
		choice = null;
		waiting?.reject(new TrocAuthError("cancelled"));
	}

	/**
	 * Signs out and discards the used providers. A later attempt gets a new instance, so a slow
	 * revocation can never render over it.
	 */
	async function retire(): Promise<void> {
		const used = [passwordProvider, deviceProvider].filter((item): item is AuthProvider => item !== null);
		passwordProvider = null;
		deviceProvider = null;
		await Promise.allSettled(
			used.map((provider) => {
				provider.cancel();
				return provider.signOut();
			}),
		);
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
		if (method === "basic") return (passwordProvider ??= createPasswordProvider(transport));
		if (!config.standaloneDevice) throw new TrocAuthError("unsupported_method");
		return (deviceProvider ??= createDeviceProvider(config, config.standaloneDevice));
	}

	function begin(method: AuthMethod, options: BeginOptions = {}): Promise<AuthCredentials> {
		cancelActive();
		clearCredentials();
		const provider = providerFor(method);
		const controller = new AbortController();
		const current: ActiveAttempt = {
			generation: ++generation,
			controller,
			deferred: options.waiters ?? choice ?? deferred(),
			provider,
			fallback: options.fallback ?? null,
		};
		choice = null;
		active = current;
		const fallbackUsable = (): boolean => !!current.fallback && millisecondsLeft(current.fallback) > 0;
		const context: ProviderContext = {
			method,
			signal: controller.signal,
			render: (state) => {
				// Still the latest attempt: the provider renders `signedIn` after publish() has cleared `active`.
				if (generation !== current.generation || controller.signal.aborted) return;
				// A failed early renewal stays silent while the previous token works.
				if (state.kind === "error" && fallbackUsable()) return;
				if (state.kind === "choose" || state.kind === "signedIn") {
					panel.render(state);
					return;
				}
				panel.render({
					...state,
					...(config.methods.length > 1 ? { methods: config.methods } : {}),
					...(state.kind === "error" && method !== "basic" ? { canRetry: true } : {}),
				});
			},
			publish: (token, expiresAt) => {
				if (active?.generation !== current.generation || controller.signal.aborted || !token) return;
				const next = credentialsFor(token, expiresAt, "standalone");
				credentials = next;
				sessionMethod = method;
				retryRenewalAt = 0;
				active = null;
				current.deferred.resolve(next);
				window.dispatchEvent(new Event("parrot-auth:signed-in"));
			},
		};
		void (options.reauthenticate ? provider.reauthenticate(context) : provider.start(context)).catch(() => {
			if (active?.generation !== current.generation) return;
			if (!current.fallback || !fallbackUsable()) {
				cancelActive(new TrocAuthError("unauthorized"));
				return;
			}
			detach();
			credentials = current.fallback;
			retryRenewalAt = Date.now() + RENEW_RETRY_MS;
			panel.render({ kind: "signedIn" });
			current.deferred.resolve(current.fallback);
		});
		return current.deferred.promise;
	}

	/** Joins or starts the standalone sign-in: the selected method, else the chooser. */
	function standalone(): Promise<AuthCredentials> {
		if (active) return active.deferred.promise;
		if (selected) return begin(selected, { reauthenticate: sessionMethod === selected });
		if (!config.methods.length) return Promise.reject(new TrocAuthError("no_provider"));
		if (!choice) {
			choice = deferred();
			panel.render({ kind: "choose", methods: config.methods });
		}
		return choice.promise;
	}


	function parentHandshake(): Promise<AuthCredentials> {
		const enabled = trustedParent(window, config.parentOrigin);
		if (!enabled) return standalone();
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
				// An agent host set by the page wins: the parent only knows its own dashboard's agent.
				const declared = config.agentApiBaseDeclared === true;
				const agentBase = declared ? config.agentApiBase : agent && allowedBase(agent.api_base, resourceOrigins);
				if (!apiBase || !agentBase || !agent) {
					finish(() => reject(new TrocAuthError("bad_reply")));
					return;
				}
				const parentName = typeof agent.name === "string" && agent.name ? agent.name : null;
				// The page's agent belongs to the page's host, so both are taken together.
				const name = declared ? (config.agent ?? parentName) : parentName;
				const next: AuthCredentials = Object.freeze({
					token: data.token,
					token_type: "Bearer",
					expires_at: data.expires_at,
					api_base: apiBase,
					agent: Object.freeze({ name, api_base: agentBase }),
					source: "parent",
				});
				finish(() => {
					const newSession = credentials === null;
					credentials = next;
					resolve(next);
					if (newSession) window.dispatchEvent(new Event("parrot-auth:signed-in"));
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
			// The user carries on with the same sign-in, so its waiters move to the new attempt.
			await switchMethod(action.method, true);
			return;
		}
		if (action.kind === "cancel") {
			cancelPending();
			if (!sessionMethod) selected = initial;
			return;
		}
		if (action.kind === "signIn") {
			await standalone();
			return;
		}
		if (action.kind === "signOut") {
			await signOut();
			return;
		}
		if (!active && !trustedParent(window, config.parentOrigin)) {
			// After a failed pairing no attempt is left; a new code starts one.
			if (action.kind === "newCode") {
				if (selected && selected !== "basic") await begin(selected);
				return;
			}
			// After sign-out the password form is open without an attempt; submitting it starts one.
			if (action.kind === "password" && config.methods.includes("basic")) {
				selected = "basic";
				void begin("basic").catch(() => undefined);
			}
		}
		const attempt = active;
		try {
			await attempt?.provider.handle(action);
		} catch {
			if (active === attempt) cancelActive(new TrocAuthError("unauthorized"));
		}
	}

	async function switchMethod(method: AuthMethod, keepWaiters: boolean): Promise<void> {
		if (!config.methods.includes(method)) throw new TrocAuthError("unsupported_method");
		const waiters = keepWaiters ? detach()?.deferred : null;
		cancelActive();
		dropParentFlight();
		clearCredentials();
		sessionMethod = null;
		selected = method;
		const retired = retire();
		void begin(method, { waiters }).catch(() => undefined);
		await retired;
	}

	async function signOut(): Promise<void> {
		cancelPending();
		dropParentFlight();
		clearCredentials();
		sessionMethod = null;
		selected = initial;
		const retired = retire();
		if (!trustedParent(window, config.parentOrigin)) panel.render({ kind: "signedOut" });
		window.dispatchEvent(new Event("parrot-auth:signed-out"));
		await retired;
	}

	return {
		ready(): Promise<AuthCredentials> {
			if (credentials && !needsRenewal(credentials)) return Promise.resolve(credentials);
			if (trustedParent(window, config.parentOrigin)) return parentHandshake();
			if (!active && credentials && selected) {
				const fallback = millisecondsLeft(credentials) > 0 ? credentials : null;
				return begin(selected, { reauthenticate: true, fallback });
			}
			return standalone();
		},
		refresh(): Promise<AuthCredentials> {
			if (trustedParent(window, config.parentOrigin)) return parentHandshake();
			if (!active && selected) return begin(selected, { reauthenticate: true });
			return standalone();
		},
		selectMethod: (method) => switchMethod(method, false),
		signOut,
		// Credentials due for renewal are withheld, so that callers go through ready().
		current: () => (credentials && !needsRenewal(credentials) ? credentials : null),
		allowedOrigins: () => resourceOrigins,
		invalidate: (token) => {
			if (credentials?.token === token) clearCredentials();
		},
	};
}
