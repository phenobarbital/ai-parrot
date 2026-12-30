import { afterEach, describe, it, expect, vi } from "vitest";
import { fetchPublicAuthConfig, resolveAuthConfig } from "./config";
import type { PublicAuthConfig } from "./types";

const API = "https://api.example.com";

afterEach(() => {
	vi.unstubAllGlobals();
});

describe("Auth config", () => {
	it("validates HTTPS/loopback and rejects scheme userinfo query fragment", async () => {
		expect(resolveAuthConfig({ apiBase: API }).apiBase).toBe(API);
		expect(resolveAuthConfig({ apiBase: "http://localhost:5000/" }).apiBase).toBe("http://localhost:5000");
		expect(resolveAuthConfig({ apiBase: "http://127.0.0.1:3000" }).apiBase).toBe("http://127.0.0.1:3000");

		const rejected = [
			"http://api.example.com",
			"ftp://api.example.com",
			"javascript:alert(1)",
			"file:///tmp/x",
			"not a url",
			"https://user:pw@api.example.com",
			"https://api.example.com/?token=1",
			"https://api.example.com/#frag",
			"https://api.example.com/?",
		];
		for (const base of rejected) {
			expect(() => resolveAuthConfig({ apiBase: base })).toThrow();
		}
		expect(() => resolveAuthConfig({})).toThrow("missing_api_base");
		expect(() => resolveAuthConfig({ apiBase: API, parentOrigin: "http://evil.example.com" })).toThrow(
			"invalid_parent_origin",
		);
	});

	it("explicit options override configured script defaults", async () => {
		const defaults: PublicAuthConfig = {
			methods: ["basic", "device"],
			loginBase: "https://defaults.example.com",
			standaloneDevice: { clientId: "server-client", scope: "read" },
			nativeDevice: null,
		};
		const resolved = resolveAuthConfig(
			{
				apiBase: API,
				loginBase: "https://login.example.com",
				deviceClientId: "explicit-client",
				deviceScope: "read profile",
			},
			defaults,
		);
		expect(resolved.loginBase).toBe("https://login.example.com");
		expect(resolved.authBase).toBe(API);
		expect(resolved.agentApiBase).toBe(API);
		expect(resolved.agentApiBaseDeclared).toBe(false);
		const ownAgent = resolveAuthConfig({ apiBase: API, agentApiBase: "https://agent.example.com" }, defaults);
		expect(ownAgent).toMatchObject({ agentApiBase: "https://agent.example.com", agentApiBaseDeclared: true });
		expect(resolved.standaloneDevice).toEqual({ clientId: "explicit-client", scope: "read profile" });

		const fromServer = resolveAuthConfig({ apiBase: API }, defaults);
		expect(resolveAuthConfig({ apiBase: API }).loginBase).toBeNull();
		expect(resolveAuthConfig({ apiBase: API }, { ...defaults, loginBase: null, hasLocalLogin: true }).loginBase).toBe(API);
		expect(fromServer.loginBase).toBe("https://defaults.example.com");
		expect(fromServer.standaloneDevice).toEqual({ clientId: "server-client", scope: "read" });

		const replacement = resolveAuthConfig({ apiBase: API, deviceClientId: "explicit-client" }, defaults);
		expect(replacement.standaloneDevice).toEqual({ clientId: "explicit-client", scope: "default read" });
	});

	it("uses the registered device fallback", () => {
		const cfg = resolveAuthConfig({ apiBase: API, deviceClientId: "public-client" });
		expect(cfg.standaloneDevice?.scope).toBe("default read");
	});

	it("explicit device scope applies to the advertised client", () => {
		const defaults: PublicAuthConfig = {
			methods: ["basic", "device"],
			loginBase: null,
			standaloneDevice: { clientId: "server-client", scope: "read" },
			nativeDevice: null,
		};
		const scoped = resolveAuthConfig({ apiBase: API, deviceScope: "read profile" }, defaults);
		expect(scoped.standaloneDevice).toEqual({ clientId: "server-client", scope: "read profile" });
		expect(resolveAuthConfig({ apiBase: API, deviceScope: "offline_access" }, defaults).methods).toEqual(["basic"]);
	});

	it("intersects enabled methods and disables incomplete C2", async () => {
		const defaults: PublicAuthConfig = {
			methods: ["basic", "azure"],
			loginBase: null,
			standaloneDevice: null,
			nativeDevice: null,
		};
		// C1-only: no device configuration anywhere, azure is server-advertised but C2 is incomplete.
		const c1Only = resolveAuthConfig({ apiBase: API, methods: ["basic", "device", "azure"] }, defaults);
		expect(c1Only.methods).toEqual(["basic"]);
		expect(c1Only.standaloneDevice).toBeNull();

		// Empty client ID disables C2 even when the server advertises a device profile.
		const emptyClient = resolveAuthConfig(
			{ apiBase: API, deviceClientId: "", methods: ["basic", "device"] },
			{ ...defaults, methods: ["basic", "device"], standaloneDevice: { clientId: "x", scope: "read" } },
		);
		expect(emptyClient.methods).toEqual(["basic"]);
		expect(emptyClient.standaloneDevice).toBeNull();

		// offline_access is never granted to a standalone device profile.
		const offline = resolveAuthConfig({ apiBase: API, deviceClientId: "pub", deviceScope: "read offline_access" });
		expect(offline.standaloneDevice).toBeNull();

		expect(() => resolveAuthConfig({ apiBase: API, methods: ["saml" as never] })).toThrow("unknown_method");
	});

	it("public discovery omits cookies and bearer", async () => {
		const fetchMock = vi.fn(
			async () =>
				new Response(
					JSON.stringify({
						methods: ["basic", "device", "sso-unknown"],
						loginBase: "https://login.example.com",
						standaloneDevice: { clientId: "pub-client", scope: "read" },
						nativeDevice: { clientId: "native-client" },
					}),
					{ status: 200, headers: { "content-type": "application/json" } },
				),
		);
		vi.stubGlobal("fetch", fetchMock);

		const config = await fetchPublicAuthConfig(API);
		expect(config).toEqual({
			methods: ["basic", "device"],
			loginBase: "https://login.example.com",
			hasLocalLogin: false,
			standaloneDevice: { clientId: "pub-client", scope: "read" },
			nativeDevice: { clientId: "native-client", scope: "default read" },
		});
		const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
		expect(url).toBe(`${API}/sdk/auth/v1/config.json`);
		expect(init.credentials).toBe("omit");
		expect(init.redirect).toBe("error");
		const headers = (init.headers ?? {}) as Record<string, string>;
		expect(Object.keys(headers).map((h) => h.toLowerCase())).not.toContain("authorization");
		expect(Object.keys(headers).map((h) => h.toLowerCase())).not.toContain("cookie");

		// Server errors and malformed bodies fail closed to null.
		vi.stubGlobal("fetch", vi.fn(async () => new Response("boom", { status: 500 })));
		expect(await fetchPublicAuthConfig(API)).toBeNull();
		vi.stubGlobal("fetch", vi.fn(async () => new Response("[]", { status: 200 })));
		expect(await fetchPublicAuthConfig(API)).toBeNull();

		// An insecure base is never fetched.
		const never = vi.fn();
		vi.stubGlobal("fetch", never);
		expect(await fetchPublicAuthConfig("http://api.example.com")).toBeNull();
		expect(never).not.toHaveBeenCalled();
	});
});
