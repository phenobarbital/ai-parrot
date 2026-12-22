import { describe, expect, it, vi } from "vitest";
import type { DeviceProfile, ResolvedAuthConfig } from "./types";

const mocks = vi.hoisted(() => ({
	createPkce: vi.fn(),
	requestDeviceCode: vi.fn(),
	pollDeviceToken: vi.fn(),
	refreshDeviceToken: vi.fn(),
	revokeDeviceToken: vi.fn(),
	deviceVerificationUrl: vi.fn(),
}));

vi.mock("./device-client", () => mocks);

import { createDeviceController, createDeviceProvider } from "./device-provider";

const config: ResolvedAuthConfig = {
	apiBase: "https://api.example.test",
	authBase: "https://auth.example.test",
	loginBase: "https://login.example.test",
	agentApiBase: "https://api.example.test",
	agent: null,
	methods: ["device"],
	method: null,
	standaloneDevice: { clientId: "client", scope: "read" },
	nativeDevice: null,
	parentOrigin: null,
};
const profile: DeviceProfile = { clientId: "client", scope: "read" };
const pairing = { deviceCode: "private", userCode: "PUBLIC", verificationUriComplete: null, expiresAt: Date.now() + 60_000, intervalMs: 1 };

function deferred<T>(): { promise: Promise<T>; resolve(value: T): void } {
	let resolve!: (value: T) => void;
	return { promise: new Promise<T>((done) => (resolve = done)), resolve };
}

describe("Device provider", () => {
	it("one poll interval margin and slow_down bounded deadline", async () => {
		vi.useFakeTimers();
		mocks.createPkce.mockResolvedValue({ verifier: "v", challenge: "c" });
		mocks.requestDeviceCode.mockResolvedValue({ ...pairing, expiresAt: Date.now() + 8_000, intervalMs: 1_000 });
		mocks.deviceVerificationUrl.mockReturnValue("https://login.example.test/login?user_code=PUBLIC");
		mocks.pollDeviceToken.mockResolvedValueOnce({ kind: "slow_down" }).mockResolvedValueOnce({ kind: "tokens", tokens: { accessToken: "a", refreshToken: null, expiresAt: Date.now() + 60_000 } });
		const controller = createDeviceController(config, profile);
		const started = controller.start("device", vi.fn(), new AbortController().signal);
		await vi.advanceTimersByTimeAsync(1_249);
		expect(mocks.pollDeviceToken).not.toHaveBeenCalled();
		await vi.advanceTimersByTimeAsync(1);
		expect(mocks.pollDeviceToken).toHaveBeenCalledTimes(1);
		await vi.advanceTimersByTimeAsync(6_250);
		await expect(started).resolves.toMatchObject({ accessToken: "a" });
		vi.useRealTimers();
	});

	it("cancel and generation fence discard late tokens", async () => {
		mocks.createPkce.mockResolvedValue({ verifier: "v", challenge: "c" });
		mocks.requestDeviceCode.mockResolvedValue({ ...pairing, intervalMs: 1 });
		const result = deferred<{ kind: "tokens"; tokens: { accessToken: string; refreshToken: null; expiresAt: number } }>();
		mocks.pollDeviceToken.mockReturnValue(result.promise);
		const controller = createDeviceController(config, profile);
		const running = controller.start("device", vi.fn(), new AbortController().signal);
		await new Promise((resolve) => setTimeout(resolve, 300));
		controller.cancel();
		result.resolve({ kind: "tokens", tokens: { accessToken: "late", refreshToken: null, expiresAt: Date.now() + 1_000 } });
		await expect(running).rejects.toThrow("cancelled");
		expect(controller.current()).toBeNull();
	});

	it("single flight refresh rotation invalid grant expiry", async () => {
		const controller = createDeviceController(config, profile);
		mocks.createPkce.mockResolvedValue({ verifier: "v", challenge: "c" });
		mocks.requestDeviceCode.mockResolvedValue({ ...pairing, intervalMs: 1 });
		mocks.pollDeviceToken.mockResolvedValue({ kind: "tokens", tokens: { accessToken: "old", refreshToken: "old-refresh", expiresAt: Date.now() + 60_000 } });
		await controller.start("device", vi.fn(), new AbortController().signal);
		mocks.refreshDeviceToken.mockResolvedValue({ accessToken: "new", refreshToken: "new-refresh", expiresAt: Date.now() + 60_000 });
		await expect(Promise.all([controller.refresh(), controller.refresh()])).resolves.toHaveLength(2);
		expect(mocks.refreshDeviceToken).toHaveBeenCalledTimes(1);
		mocks.refreshDeviceToken.mockRejectedValueOnce(new Error("invalid_grant"));
		await expect(controller.refresh()).rejects.toThrow("invalid_grant");
		expect(controller.current()).toBeNull();
	});

	it("denial and signout revoke clear memory", async () => {
		const controller = createDeviceController(config, profile);
		mocks.createPkce.mockResolvedValue({ verifier: "v", challenge: "c" });
		mocks.requestDeviceCode.mockResolvedValue({ ...pairing, intervalMs: 1 });
		mocks.pollDeviceToken.mockResolvedValueOnce({ kind: "denied" });
		await expect(controller.start("device", vi.fn(), new AbortController().signal)).rejects.toThrow("denied");
		expect(controller.current()).toBeNull();
		mocks.pollDeviceToken.mockResolvedValueOnce({ kind: "tokens", tokens: { accessToken: "access", refreshToken: "refresh", expiresAt: Date.now() + 60_000 } });
		await controller.start("device", vi.fn(), new AbortController().signal);
		mocks.revokeDeviceToken.mockResolvedValue(false);
		await controller.signOut();
		expect(controller.current()).toBeNull();
		expect(mocks.revokeDeviceToken).toHaveBeenCalledTimes(2);
	});

	it("publishes before the caller's signed-in render", async () => {
		mocks.createPkce.mockResolvedValue({ verifier: "v", challenge: "c" });
		mocks.requestDeviceCode.mockResolvedValue({ ...pairing, intervalMs: 1 });
		mocks.deviceVerificationUrl.mockReturnValue("https://login.example.test/login?user_code=PUBLIC");
		mocks.pollDeviceToken.mockResolvedValue({ kind: "tokens", tokens: { accessToken: "access", refreshToken: null, expiresAt: Date.now() + 60_000 } });
		const events: string[] = [];
		const provider = createDeviceProvider(config, profile);
		await provider.start({
			method: "device",
			signal: new AbortController().signal,
			publish: () => events.push("publish"),
			render: (state) => events.push(state.kind),
		});
		expect(events).toEqual(["pair", "publish", "signedIn"]);
	});

	it("reauthenticate uses the refresh grant without a new pairing", async () => {
		mocks.createPkce.mockResolvedValue({ verifier: "v", challenge: "c" });
		mocks.requestDeviceCode.mockReset().mockResolvedValue({ ...pairing, expiresAt: Date.now() + 60_000, intervalMs: 1 });
		mocks.deviceVerificationUrl.mockReturnValue("https://login.example.test/login?user_code=PUBLIC");
		mocks.pollDeviceToken.mockReset().mockResolvedValue({ kind: "tokens", tokens: { accessToken: "old", refreshToken: "r", expiresAt: Date.now() + 60_000 } });
		mocks.refreshDeviceToken.mockReset().mockResolvedValue({ accessToken: "new", refreshToken: "r2", expiresAt: Date.now() + 60_000 });
		const published: string[] = [];
		const provider = createDeviceProvider(config, profile);
		const context = { method: "device" as const, signal: new AbortController().signal, publish: (token: string) => published.push(token), render: vi.fn() };

		await provider.start(context);
		await provider.reauthenticate(context);

		expect(published).toEqual(["old", "new"]);
		expect(mocks.requestDeviceCode).toHaveBeenCalledTimes(1);
	});
});

describe("Device grant disposal", () => {
	const grant = (name: string, refreshToken: string | null = `${name}-refresh`) => ({
		accessToken: name,
		refreshToken,
		expiresAt: Date.now() + 60_000,
	});
	const revoked = (): string[] => mocks.revokeDeviceToken.mock.calls.map((call) => call[2] as string);

	async function pair(controller: ReturnType<typeof createDeviceController>, tokens: ReturnType<typeof grant>) {
		mocks.createPkce.mockResolvedValue({ verifier: "v", challenge: "c" });
		mocks.requestDeviceCode.mockResolvedValue({ ...pairing, expiresAt: Date.now() + 60_000, intervalMs: 1 });
		mocks.pollDeviceToken.mockResolvedValue({ kind: "tokens", tokens });
		await controller.start("device", vi.fn(), new AbortController().signal);
	}

	it("revokes a replaced grant once the new pairing succeeds", async () => {
		mocks.revokeDeviceToken.mockReset().mockResolvedValue(true);
		const controller = createDeviceController(config, profile);
		await pair(controller, grant("first"));
		expect(revoked()).toEqual([]);
		await pair(controller, grant("second"));
		expect(revoked()).toEqual(["first-refresh", "first"]);
	});

	it("revokes a grant rotated after cancel and frees the refresh slot", async () => {
		mocks.revokeDeviceToken.mockReset().mockResolvedValue(true);
		const controller = createDeviceController(config, profile);
		await pair(controller, grant("old"));
		const late = deferred<ReturnType<typeof grant>>();
		mocks.refreshDeviceToken.mockReset().mockReturnValueOnce(late.promise).mockResolvedValueOnce(grant("next"));
		const stale = controller.refresh();
		controller.cancel();
		await expect(controller.refresh()).resolves.toMatchObject({ accessToken: "next" });
		late.resolve(grant("orphan"));
		await expect(stale).rejects.toThrow("cancelled");
		expect(revoked()).toEqual(["orphan-refresh", "orphan"]);
		expect(controller.current()?.accessToken).toBe("next");
	});

	it("is renewable only while it holds a refresh grant", async () => {
		mocks.createPkce.mockResolvedValue({ verifier: "v", challenge: "c" });
		mocks.requestDeviceCode.mockResolvedValue({ ...pairing, expiresAt: Date.now() + 60_000, intervalMs: 1 });
		for (const [refreshToken, expected] of [[null, false], ["r", true]] as const) {
			mocks.pollDeviceToken.mockResolvedValue({ kind: "tokens", tokens: grant("a", refreshToken) });
			const provider = createDeviceProvider(config, profile);
			await provider.start({ method: "device", signal: new AbortController().signal, render: vi.fn(), publish: vi.fn() } as never);
			expect(provider.renewable?.()).toBe(expected);
		}
	});
});
