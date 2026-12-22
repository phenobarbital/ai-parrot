import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AuthPanelAction, AuthProvider, ProviderContext, ResolvedAuthConfig } from "./types";
import { AUTH_BOOT_GLOBAL, AUTH_DENIED, AUTH_PROTOCOL_VERSION, AUTH_REQUEST, AUTH_TOKEN } from "./protocol";

const seams = vi.hoisted(() => ({
	action: null as ((action: AuthPanelAction) => void) | null,
	provider: null as AuthProvider | null,
	device: null as (() => AuthProvider | null) | null,
	panelRender: vi.fn(),
	panelDestroy: vi.fn(),
}));

vi.mock("./panel", () => ({
	mountAuthPanel: vi.fn((_document: Document, onAction: (action: AuthPanelAction) => void) => {
		seams.action = onAction;
		return { render: seams.panelRender, destroy: seams.panelDestroy };
	}),
}));

vi.mock("./password-provider", () => ({
	createPasswordProvider: vi.fn(() => seams.provider),
}));

vi.mock("./device-provider", () => ({
	createDeviceProvider: vi.fn(() => seams.device?.()),
}));

import { createAuthCore } from "./core";
import { installParrotAuth } from "./entry";

const CONFIG: ResolvedAuthConfig = {
	apiBase: "https://api.example.test",
	authBase: "https://auth.example.test",
	loginBase: "https://login.example.test",
	agentApiBase: "https://agent.example.test",
	agent: "analyst",
	methods: ["basic"],
	method: "basic",
	standaloneDevice: null,
	nativeDevice: null,
	parentOrigin: null,
};

function provider(): { provider: AuthProvider; contexts: ProviderContext[]; start: ReturnType<typeof vi.fn>; reauthenticate: ReturnType<typeof vi.fn> } {
	const contexts: ProviderContext[] = [];
	const start = vi.fn(async (context: ProviderContext) => {
		contexts.push(context);
	});
	const reauthenticate = vi.fn(async (context: ProviderContext) => {
		contexts.push(context);
	});
	return {
		provider: { start, reauthenticate, handle: vi.fn(), cancel: vi.fn(), signOut: vi.fn(async () => {}) },
		contexts,
		start,
		reauthenticate,
	};
}

function parentWindow(): { parent: { postMessage: ReturnType<typeof vi.fn> }; restore: () => void } {
	const parent = { postMessage: vi.fn() };
	const spy = vi.spyOn(window, "parent", "get").mockReturnValue(parent as unknown as Window);
	return { parent, restore: () => spy.mockRestore() };
}

function emit(data: unknown, parent: object, origin = "https://host.example.test"): void {
	window.dispatchEvent(new MessageEvent("message", { data, origin, source: parent as MessageEventSource }));
}

function parentToken(nonce: string, apiBase: string, agentBase: string): Record<string, unknown> {
	return {
		type: AUTH_TOKEN,
		v: AUTH_PROTOCOL_VERSION,
		nonce,
		token: "parent-token",
		token_type: "Bearer",
		expires_at: null,
		api_base: apiBase,
		agent: { name: "dashboard-agent", api_base: agentBase },
	};
}

beforeEach(() => {
	seams.action = null;
	seams.provider = null;
	seams.device = null;
	seams.panelRender.mockReset();
	seams.panelDestroy.mockReset();
	delete (window as unknown as Record<string, unknown>)[AUTH_BOOT_GLOBAL];
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
	delete (window as unknown as Record<string, unknown>)[AUTH_BOOT_GLOBAL];
});

describe("Auth core", () => {
	it("ready single-flight and selected C1 lifecycle", async () => {
		const fake = provider();
		seams.provider = fake.provider;
		const core = createAuthCore(CONFIG);
		const first = core.ready();
		const second = core.ready();

		expect(first).toBe(second);
		expect(fake.start).toHaveBeenCalledTimes(1);
		fake.contexts[0].publish("token-one", 1_900_000_000_000);
		await expect(first).resolves.toMatchObject({ token: "token-one", source: "standalone", expires_at: 1_900_000_000 });
		expect(core.current()?.token).toBe("token-one");
	});

	it("cancel and old generation cannot publish token", async () => {
		const fake = provider();
		seams.provider = fake.provider;
		const core = createAuthCore(CONFIG);
		const old = core.ready();
		const oldContext = fake.contexts[0];

		seams.action?.({ kind: "cancel" });
		await expect(old).rejects.toMatchObject({ code: "cancelled" });
		oldContext.publish("stale-token", null);
		expect(core.current()).toBeNull();

		const next = core.ready();
		fake.contexts[1].publish("fresh-token", null);
		await expect(next).resolves.toMatchObject({ token: "fresh-token" });
		expect(core.current()?.token).toBe("fresh-token");
	});

	it("trusted parent exact origin source nonce and v1", async () => {
		const fake = provider();
		seams.provider = fake.provider;
		const { parent, restore } = parentWindow();
		(window as unknown as Record<string, unknown>)[AUTH_BOOT_GLOBAL] = { v: AUTH_PROTOCOL_VERSION, nonce: "nonce-1" };
		const core = createAuthCore({ ...CONFIG, parentOrigin: "https://host.example.test" });
		const ready = core.ready();

		expect(parent.postMessage).toHaveBeenCalledWith(
			{ type: AUTH_REQUEST, v: AUTH_PROTOCOL_VERSION, nonce: "nonce-1" },
			"https://host.example.test",
		);
		emit({ type: AUTH_TOKEN, v: AUTH_PROTOCOL_VERSION, nonce: "wrong", token: "bad" }, parent);
		emit({ type: AUTH_TOKEN, v: AUTH_PROTOCOL_VERSION, nonce: "nonce-1", token: "bad" }, {}, "https://host.example.test");
		emit(
			{
				type: AUTH_TOKEN,
				v: AUTH_PROTOCOL_VERSION,
				nonce: "nonce-1",
				token: "parent-token",
				token_type: "Bearer",
				expires_at: null,
				api_base: CONFIG.apiBase,
				agent: { name: "analyst", api_base: CONFIG.agentApiBase },
			},
			parent,
		);

		await expect(ready).resolves.toMatchObject({ token: "parent-token", source: "parent" });
		expect(fake.start).not.toHaveBeenCalled();
		restore();
	});

	it.each([
		["page host and agent win over the parent's", { agentApiBaseDeclared: true }, "https://other.example.test", { name: "analyst", api_base: CONFIG.agentApiBase }],
		["parent agent name is kept when the page names none", { agentApiBaseDeclared: true, agent: null }, "https://other.example.test", { name: "dashboard-agent", api_base: CONFIG.agentApiBase }],
		["parent agent is used when the page declares no host", {}, CONFIG.agentApiBase, { name: "dashboard-agent", api_base: CONFIG.agentApiBase }],
	])("parent session: %s", async (_name, overrides, parentAgentBase, expected) => {
		const { parent, restore } = parentWindow();
		(window as unknown as Record<string, unknown>)[AUTH_BOOT_GLOBAL] = { v: AUTH_PROTOCOL_VERSION, nonce: "nonce-4" };
		const core = createAuthCore({ ...CONFIG, ...overrides, parentOrigin: "https://host.example.test" });
		const ready = core.ready();
		emit(parentToken("nonce-4", CONFIG.apiBase, parentAgentBase), parent);

		await expect(ready).resolves.toMatchObject({ token: "parent-token", api_base: CONFIG.apiBase, agent: expected });
		expect(core.allowedOrigins()).not.toContain("https://other.example.test");
		restore();
	});

	it.each([
		["an undeclared agent host", {}, CONFIG.apiBase, "https://other.example.test"],
		["an unknown API host, even with a declared agent host", { agentApiBaseDeclared: true }, "https://other.example.test", CONFIG.agentApiBase],
	])("parent session rejects %s", async (_name, overrides, apiBase, agentBase) => {
		const { parent, restore } = parentWindow();
		(window as unknown as Record<string, unknown>)[AUTH_BOOT_GLOBAL] = { v: AUTH_PROTOCOL_VERSION, nonce: "nonce-5" };
		const core = createAuthCore({ ...CONFIG, ...overrides, parentOrigin: "https://host.example.test" });
		const rejected = expect(core.ready()).rejects.toMatchObject({ code: "bad_reply" });
		emit(parentToken("nonce-5", apiBase, agentBase), parent);

		await rejected;
		expect(core.current()).toBeNull();
		restore();
	});

	it("denial timeout and untrusted parent behavior", async () => {
		vi.useFakeTimers();
		const fake = provider();
		seams.provider = fake.provider;
		const { parent, restore } = parentWindow();
		(window as unknown as Record<string, unknown>)[AUTH_BOOT_GLOBAL] = { v: AUTH_PROTOCOL_VERSION, nonce: "nonce-2" };
		const denied = createAuthCore({ ...CONFIG, parentOrigin: "https://host.example.test" }).ready();
		emit({ type: AUTH_DENIED, v: AUTH_PROTOCOL_VERSION, nonce: "nonce-2", reason: "no_session" }, parent);
		await expect(denied).rejects.toMatchObject({ code: "no_session" });

		const timeout = createAuthCore({ ...CONFIG, parentOrigin: "https://host.example.test" }).ready();
		const timeoutResult = expect(timeout).rejects.toMatchObject({ code: "parent_timeout" });
		emit({ type: AUTH_DENIED, v: AUTH_PROTOCOL_VERSION, nonce: "nonce-2", reason: "not_enabled" }, {}, "https://host.example.test");
		await vi.advanceTimersByTimeAsync(5_000);
		await timeoutResult;
		restore();
	});

	it("logout clears and reauthenticate waits", async () => {
		const fake = provider();
		seams.provider = fake.provider;
		const core = createAuthCore(CONFIG);
		const initial = core.ready();
		fake.contexts[0].publish("token-one", null);
		await initial;

		await core.signOut();
		expect(fake.provider.signOut).toHaveBeenCalledTimes(1);
		expect(core.current()).toBeNull();
		const refresh = core.refresh();
		expect(fake.reauthenticate).toHaveBeenCalledTimes(1);
		let settled = false;
		void refresh.then(() => {
			settled = true;
		});
		await Promise.resolve();
		expect(settled).toBe(false);
		fake.contexts[1].publish("token-two", null);
		await expect(refresh).resolves.toMatchObject({ token: "token-two" });
	});

	it("renders signedIn after publish and accepts a password submit after sign-out", async () => {
		const fake = provider();
		seams.provider = fake.provider;
		const core = createAuthCore(CONFIG);
		const initial = core.ready();
		fake.contexts[0].publish("token-one", null);
		fake.contexts[0].render({ kind: "signedIn" });
		await initial;
		expect(seams.panelRender).toHaveBeenLastCalledWith({ kind: "signedIn" });

		await core.signOut();
		expect(seams.panelRender).toHaveBeenLastCalledWith({ kind: "signedOut" });
		seams.action?.({ kind: "signIn" });
		const submit: AuthPanelAction = { kind: "password", username: "u", password: "p" };
		seams.action?.(submit);
		await Promise.resolve();
		expect(fake.start).toHaveBeenCalledTimes(2);
		expect(fake.provider.handle).toHaveBeenCalledWith(submit);
	});

	it("sign-out cancels a pending parent handshake and ignores its late reply", async () => {
		const fake = provider();
		seams.provider = fake.provider;
		const { parent, restore } = parentWindow();
		(window as unknown as Record<string, unknown>)[AUTH_BOOT_GLOBAL] = { v: AUTH_PROTOCOL_VERSION, nonce: "nonce-3" };
		const core = createAuthCore({ ...CONFIG, parentOrigin: "https://host.example.test" });
		const ready = expect(core.ready()).rejects.toMatchObject({ code: "cancelled" });

		await core.signOut();
		await ready;
		emit(
			{
				type: AUTH_TOKEN,
				v: AUTH_PROTOCOL_VERSION,
				nonce: "nonce-3",
				token: "late-token",
				token_type: "Bearer",
				expires_at: null,
				api_base: CONFIG.apiBase,
				agent: { name: "analyst", api_base: CONFIG.agentApiBase },
			},
			parent,
		);
		expect(core.current()).toBeNull();
		restore();
	});
});

const C2_CONFIG: ResolvedAuthConfig = {
	...CONFIG,
	methods: ["basic", "device", "azure"],
	method: null,
	standaloneDevice: { clientId: "client", scope: "read" },
};

function bothProviders(): { basic: ReturnType<typeof provider>; device: ReturnType<typeof provider> } {
	const basic = provider();
	const device = provider();
	seams.provider = basic.provider;
	seams.device = () => device.provider;
	return { basic, device };
}

const inSeconds = (seconds: number): number => Date.now() + seconds * 1000;

describe("Auth core with C1 and C2", () => {
	it("offers the chooser and settles its waiters with the chosen method", async () => {
		const { basic, device } = bothProviders();
		const core = createAuthCore(C2_CONFIG);
		const ready = core.ready();

		expect(core.ready()).toBe(ready);
		expect(seams.panelRender).toHaveBeenLastCalledWith({ kind: "choose", methods: C2_CONFIG.methods });
		expect(basic.start).not.toHaveBeenCalled();
		seams.action?.({ kind: "select", method: "azure" });
		expect(device.contexts[0].method).toBe("azure");
		device.contexts[0].publish("azure-token", null);
		await expect(ready).resolves.toMatchObject({ token: "azure-token" });
	});

	it("switching cancels the active pairing, discards its late success and keeps C1 available", async () => {
		const { basic, device } = bothProviders();
		const core = createAuthCore({ ...C2_CONFIG, method: "device" });
		const first = expect(core.ready()).rejects.toMatchObject({ code: "cancelled" });
		const pairing = device.contexts[0];

		await core.selectMethod("basic");
		await first;
		expect(pairing.signal.aborted).toBe(true);
		expect(device.provider.cancel).toHaveBeenCalled();
		expect(device.provider.signOut).toHaveBeenCalledTimes(1);
		pairing.publish("stale", null);
		expect(core.current()).toBeNull();

		const next = core.ready();
		expect(basic.start).toHaveBeenCalledTimes(1);
		basic.contexts[0].publish("password-token", null);
		await expect(next).resolves.toMatchObject({ token: "password-token" });
		expect(device.start).toHaveBeenCalledTimes(1);
	});

	it("renews device credentials before they expire, once", async () => {
		const { device } = bothProviders();
		const core = createAuthCore({ ...C2_CONFIG, method: "device" });
		const initial = core.ready();
		device.contexts[0].publish("old", inSeconds(20));
		await initial;

		expect(core.current()).toBeNull();
		const first = core.ready();
		expect(core.ready()).toBe(first);
		expect(device.reauthenticate).toHaveBeenCalledTimes(1);
		device.contexts[1].publish("new", inSeconds(3600));
		await expect(first).resolves.toMatchObject({ token: "new" });
		expect(core.current()?.token).toBe("new");
	});

	it("keeps a still-valid token when the early renewal fails", async () => {
		const { device } = bothProviders();
		const core = createAuthCore({ ...C2_CONFIG, method: "device" });
		const initial = core.ready();
		device.contexts[0].publish("old", inSeconds(20));
		await initial;
		device.reauthenticate.mockImplementationOnce(async (context: ProviderContext) => {
			context.render({ kind: "error", message: "renewal failed" });
			throw new Error("network");
		});

		await expect(core.ready()).resolves.toMatchObject({ token: "old" });
		expect(core.current()?.token).toBe("old");
		expect(seams.panelRender).toHaveBeenLastCalledWith({ kind: "signedIn" });
		expect(device.reauthenticate).toHaveBeenCalledTimes(1);
	});

	it("never returns expired password credentials", async () => {
		const { basic } = bothProviders();
		const core = createAuthCore(CONFIG);
		const initial = core.ready();
		basic.contexts[0].publish("old", inSeconds(20));
		await initial;
		await expect(core.ready()).resolves.toMatchObject({ token: "old" });

		vi.spyOn(Date, "now").mockReturnValue(inSeconds(60));
		expect(core.current()).toBeNull();
		const renewed = core.ready();
		expect(basic.reauthenticate).toHaveBeenCalledTimes(1);
		basic.contexts[1].publish("new", null);
		await expect(renewed).resolves.toMatchObject({ token: "new" });
	});

	it("a failed pairing offers a new code, which starts a fresh attempt", async () => {
		const { device } = bothProviders();
		device.start.mockImplementationOnce(async (context: ProviderContext) => {
			context.render({ kind: "error", message: "denied" });
			throw new Error("denied");
		});
		const core = createAuthCore({ ...C2_CONFIG, method: "device" });

		await expect(core.ready()).rejects.toMatchObject({ code: "unauthorized" });
		expect(seams.panelRender).toHaveBeenLastCalledWith({
			kind: "error",
			message: "denied",
			methods: C2_CONFIG.methods,
			canRetry: true,
		});
		seams.action?.({ kind: "newCode" });
		expect(device.start).toHaveBeenCalledTimes(2);
	});

	it("the script API enables device sign-in from the deployment configuration", async () => {
		const { device } = bothProviders();
		const fetchMock = vi.fn(async () =>
			Response.json({ methods: ["device"], standaloneDevice: { clientId: "client", scope: "read" } }),
		);
		vi.stubGlobal("fetch", fetchMock);
		const root = { location: { href: "https://api.example.test/", origin: "https://api.example.test" } };
		const api = installParrotAuth(root as unknown as Window, null);
		const ready = api.ready();

		await vi.waitFor(() => expect(device.start).toHaveBeenCalledTimes(1));
		expect(() => api.configure({ agent: "late" })).toThrow();
		device.contexts[0].publish("token", null);
		await expect(ready).resolves.toMatchObject({ token: "token" });
		expect(fetchMock).toHaveBeenCalledTimes(1);
	});
});

describe("Auth core device renewal", () => {
	it.each([
		[true, 1],
		[false, 0],
	])("renews a nearly expired grant early only when renewable=%s", async (renewable, renewals) => {
		const fake = provider();
		fake.provider.renewable = () => renewable;
		seams.device = () => fake.provider;
		const core = createAuthCore({
			...CONFIG,
			methods: ["device"],
			method: "device",
			standaloneDevice: { clientId: "client", scope: "read" },
		});
		const first = core.ready();
		fake.contexts[0].publish("nearly-expired", Date.now() + 10_000);
		await first;

		const next = core.ready();
		expect(fake.reauthenticate).toHaveBeenCalledTimes(renewals);
		if (renewals) fake.contexts[1].publish("renewed", Date.now() + 600_000);
		expect((await next).token).toBe(renewable ? "renewed" : "nearly-expired");
	});
});
