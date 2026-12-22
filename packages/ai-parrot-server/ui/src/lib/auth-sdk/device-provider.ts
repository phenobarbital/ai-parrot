import type { AuthPanelAction, AuthProvider, DeviceProfile, ProviderContext, ResolvedAuthConfig } from "./types";
import type { DevicePairing, DeviceTokens } from "./device-client";
import {
	createPkce,
	deviceVerificationUrl,
	pollDeviceToken,
	refreshDeviceToken,
	requestDeviceCode,
	revokeDeviceToken,
} from "./device-client";

const POLL_MARGIN_MS = 250;
const SLOW_DOWN_MS = 5_000;
const TRANSIENT_BACKOFF_MAX_MS = 15_000;

export interface DeviceController {
	start(
		method: "device" | "azure" | "adfs",
		onPairing: (pairing: DevicePairing, url: string) => void,
		signal: AbortSignal,
	): Promise<DeviceTokens>;
	refresh(): Promise<DeviceTokens>;
	current(): DeviceTokens | null;
	cancel(): void;
	signOut(): Promise<void>;
}

function wait(delay: number, signal: AbortSignal): Promise<void> {
	return new Promise((resolve, reject) => {
		if (signal.aborted) return reject(new Error("cancelled"));
		const timer = setTimeout(done, delay);
		function done(): void {
			signal.removeEventListener("abort", cancelled);
			resolve();
		}
		function cancelled(): void {
			clearTimeout(timer);
			signal.removeEventListener("abort", cancelled);
			reject(new Error("cancelled"));
		}
		signal.addEventListener("abort", cancelled, { once: true });
	});
}

/** Create one in-memory C2 pairing, polling and renewal lifecycle. */
export function createDeviceController(config: ResolvedAuthConfig, profile: DeviceProfile): DeviceController {
	let tokens: DeviceTokens | null = null;
	let controller: AbortController | null = null;
	let refreshFlight: Promise<DeviceTokens> | null = null;
	let generation = 0;
	/** Grants replaced by a new pairing, revoked once it succeeds or on sign-out. */
	let retired: DeviceTokens[] = [];

	function clear(): void {
		tokens = null;
	}

	function revoke(grant: DeviceTokens): Promise<unknown> {
		const revocations: Promise<boolean>[] = [];
		if (grant.refreshToken) revocations.push(revokeDeviceToken(config, profile, grant.refreshToken, "refresh_token"));
		revocations.push(revokeDeviceToken(config, profile, grant.accessToken, "access_token"));
		return Promise.allSettled(revocations);
	}

	function revokeRetired(): Promise<unknown> {
		const grants = retired;
		retired = [];
		return Promise.allSettled(grants.map(revoke));
	}

	function cancel(): void {
		generation += 1;
		controller?.abort();
		controller = null;
		// An in-flight refresh runs on, so that the grant it rotates can still be revoked.
		refreshFlight = null;
	}

	async function start(
		method: "device" | "azure" | "adfs",
		onPairing: (pairing: DevicePairing, url: string) => void,
		signal: AbortSignal,
	): Promise<DeviceTokens> {
		cancel();
		if (tokens) retired.push(tokens);
		clear();
		const local = new AbortController();
		const stop = (): void => local.abort();
		signal.addEventListener("abort", stop, { once: true });
		controller = local;
		const attempt = ++generation;
		try {
			const pkce = await createPkce();
			const pairing = await requestDeviceCode(config, profile, pkce.challenge, local.signal);
			if (attempt !== generation || local.signal.aborted) throw new Error("cancelled");
			onPairing(pairing, deviceVerificationUrl(config, pairing, method));
			let interval = pairing.intervalMs + POLL_MARGIN_MS;
			let failures = 0;
			while (Date.now() < pairing.expiresAt) {
				// Back off after transient failures, never polling faster than the server asked.
				const delay = Math.max(interval, Math.min(interval * 2 ** failures, TRANSIENT_BACKOFF_MAX_MS));
				await wait(Math.min(delay, Math.max(0, pairing.expiresAt - Date.now())), local.signal);
				if (Date.now() >= pairing.expiresAt) break;
				const result = await pollDeviceToken(config, profile, pairing, pkce.verifier, local.signal);
				if (attempt !== generation || local.signal.aborted) throw new Error("cancelled");
				if (result.kind === "tokens") {
					tokens = result.tokens;
					void revokeRetired();
					return result.tokens;
				}
				if (result.kind === "denied") throw new Error("denied");
				if (result.kind === "expired") break;
				if (result.kind === "slow_down") interval += SLOW_DOWN_MS;
				if (result.kind === "failed" && result.reason !== "network") throw new Error("device_failed");
				failures = result.kind === "failed" ? failures + 1 : 0;
			}
			throw new Error("expired");
		} finally {
			signal.removeEventListener("abort", stop);
			if (controller === local) controller = null;
		}
	}

	function refresh(): Promise<DeviceTokens> {
		if (refreshFlight) return refreshFlight;
		const current = tokens;
		if (!current?.refreshToken) return Promise.reject(new Error("reauthenticate"));
		const requestGeneration = generation;
		const flight: Promise<DeviceTokens> = refreshDeviceToken(config, profile, current.refreshToken, new AbortController().signal)
			.then((next) => {
				if (generation !== requestGeneration) {
					void revoke(next);
					throw new Error("cancelled");
				}
				tokens = next;
				return next;
			})
			.catch((error: unknown) => {
				if (generation === requestGeneration && error instanceof Error && error.message === "invalid_grant") clear();
				throw error;
			})
			.finally(() => {
				if (refreshFlight === flight) refreshFlight = null;
			});
		refreshFlight = flight;
		return flight;
	}

	return {
		start,
		refresh,
		current: () => tokens,
		cancel,
		async signOut(): Promise<void> {
			cancel();
			if (tokens) retired.push(tokens);
			clear();
			await revokeRetired();
		},
	};
}

/** Adapt the C2 controller to the existing standalone provider lifecycle. */
export function createDeviceProvider(config: ResolvedAuthConfig, profile: DeviceProfile): AuthProvider {
	const lifecycle = createDeviceController(config, profile);
	let context: ProviderContext | null = null;

	function live(): ProviderContext | null {
		return context && !context.signal.aborted ? context : null;
	}

	async function begin(next: ProviderContext): Promise<void> {
		context = next;
		try {
			const tokens = await lifecycle.start(
				next.method as "device" | "azure" | "adfs",
				(pairing, url) => live()?.render({ kind: "pair", userCode: pairing.userCode, verificationUrl: url, expiresAt: pairing.expiresAt }),
				next.signal,
			);
			if (live() !== next) return;
			next.publish(tokens.accessToken, tokens.expiresAt);
			next.render({ kind: "signedIn" });
		} catch (error) {
			if (live() !== next || (error instanceof Error && error.message === "cancelled")) return;
			next.render({ kind: "error", message: "Device sign-in could not be completed." });
			throw error;
		}
	}

	/** Renew with the refresh grant; pair again only when no usable grant is left. */
	async function renew(next: ProviderContext): Promise<void> {
		context = next;
		if (!lifecycle.current()?.refreshToken) return begin(next);
		try {
			const tokens = await lifecycle.refresh();
			if (live() !== next) return;
			next.publish(tokens.accessToken, tokens.expiresAt);
			next.render({ kind: "signedIn" });
		} catch (error) {
			if (live() !== next) return;
			if (!lifecycle.current()) return begin(next);
			next.render({ kind: "error", message: "Device sign-in could not be renewed." });
			throw error;
		}
	}

	return {
		start: begin,
		renewable: () => !!lifecycle.current()?.refreshToken,
		async handle(action: AuthPanelAction): Promise<void> {
			if (action.kind === "newCode") {
				const current = live();
				if (current) await begin(current);
			}
		},
		reauthenticate: renew,
		cancel(): void {
			lifecycle.cancel();
			context = null;
		},
		async signOut(): Promise<void> {
			await lifecycle.signOut();
			live()?.render({ kind: "choose", methods: config.methods });
		},
	};
}
