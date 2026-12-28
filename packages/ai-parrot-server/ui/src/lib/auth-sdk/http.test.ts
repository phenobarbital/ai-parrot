import { describe, expect, it, vi } from "vitest";

import { createAuthHttp } from "./http";
import { installParrotAuth } from "./entry";
import type { AuthCore } from "./core";
import type { AuthCredentials } from "./types";

const credentials: AuthCredentials = {
	token: "secret-token",
	token_type: "Bearer",
	expires_at: 123,
	api_base: "https://api.example.test",
	agent: { name: "analyst", api_base: "https://api.example.test" },
	source: "standalone",
};

function coreStub(overrides: Partial<AuthCore> = {}): AuthCore {
	return {
		ready: vi.fn(async () => credentials),
		refresh: vi.fn(async () => credentials),
		selectMethod: vi.fn(async () => undefined),
		signOut: vi.fn(async () => undefined),
		current: vi.fn(() => credentials),
		allowedOrigins: vi.fn(() => ["https://api.example.test"]),
		...overrides,
	};
}

function response(config: unknown, status: number, data: unknown): never {
	throw { config, response: { status, data } };
}

describe("Auth HTTP", () => {
	it("origin-scoped bearer and sanitized diagnostics", async () => {
		let seen: { headers?: unknown } | undefined;
		const http = createAuthHttp(coreStub());
		http.defaults.adapter = async (config) => {
			seen = config;
			return response(config, 401, { code: "needs_login", token: "leak-me" });
		};

		await expect(http.get("/private")).rejects.toMatchObject({ code: "needs_login", status: 401 });
		expect(seen?.headers).toMatchObject({ Authorization: "Bearer secret-token" });
		const failure = await http.get("/private").catch((error) => error);
		expect(JSON.stringify(failure)).not.toContain("secret-token");
		expect(JSON.stringify(failure)).not.toContain("leak-me");
		await expect(http.get("https://evil.example.test/private")).rejects.toMatchObject({ code: "origin_not_allowed" });
	});

	it("safe GET HEAD single retry and no unsafe retry", async () => {
		const refresh = vi.fn(async () => credentials);
		const core = coreStub({ refresh });
		const http = createAuthHttp(core);
		let calls = 0;
		http.defaults.adapter = async (config) => {
			calls += 1;
			if (calls === 1) return response(config, 401, { code: "expired" });
			return { config, status: 200, statusText: "OK", headers: {}, data: { ok: true } };
		};
		expect((await http.get("/read")).data).toEqual({ ok: true });
		expect(calls).toBe(2);
		expect(refresh).toHaveBeenCalledOnce();

		const unsafe = createAuthHttp(core);
		let unsafeCalls = 0;
		unsafe.defaults.adapter = async (config) => {
			unsafeCalls += 1;
			return response(config, 401, { code: "expired" });
		};
		await expect(unsafe.post("/write", { value: "kept" })).rejects.toMatchObject({ status: 401 });
		expect(unsafeCalls).toBe(1);
	});

	it("retries a late 401 with the newer session and drops a rejected POST credential", async () => {
		const refresh = vi.fn(async () => credentials);
		const invalidate = vi.fn();
		let token = "t1";
		const current = () => ({ ...credentials, token });
		const http = createAuthHttp(coreStub({ refresh, invalidate, current }));
		let calls = 0;
		http.defaults.adapter = async (config) => {
			calls += 1;
			if (calls === 1) {
				token = "t2";
				return response(config, 401, { code: "expired" });
			}
			return { config, status: 200, statusText: "OK", headers: {}, data: {} };
		};
		await http.get("/read");
		expect(refresh).not.toHaveBeenCalled();

		http.defaults.adapter = async (config) => response(config, 401, { code: "expired" });
		await expect(http.post("/write")).rejects.toMatchObject({ status: 401 });
		expect(invalidate).toHaveBeenCalledWith("t2");
	});

	it("fetch streaming and policy deny retain status", async () => {
		const refresh = vi.fn(async () => credentials);
		const core = coreStub({ refresh });
		const stream = createAuthHttp(core);
		let seenResponseType: unknown;
		stream.defaults.adapter = async (config) => {
			seenResponseType = config.responseType;
			return response(config, 401, { code: "stream_expired" });
		};
		await expect(stream.get("/events", { responseType: "stream" })).rejects.toMatchObject({ status: 401 });
		expect(seenResponseType).toBe("stream");
		expect(refresh).not.toHaveBeenCalled();

		const policy = createAuthHttp(coreStub({ refresh }));
		policy.defaults.adapter = async (config) => response(config, 401, { policy: "denied", code: "policy_denied" });
		await expect(policy.get("/restricted")).rejects.toMatchObject({ status: 401, code: "policy_denied" });
	});

	it("ready agent query and path validation", async () => {
		const http = createAuthHttp(coreStub());
		http.defaults.adapter = async (config) => ({
			config,
			status: 200,
			statusText: "OK",
			headers: {},
			data: { path: config.url, body: config.data },
		});
		const query = await http.get("/api/v2/services/queries/sales");
		expect(query.data.path).toBe("/api/v2/services/queries/sales");
		const post = await http.post("/api/v1/agents/chat/analyst", { message: "hello" });
		expect(post.data.body).toContain("hello");
	});

	it("ParrotAuth TrocAuth repeated install aliases are same object", async () => {
		const script = document.createElement("script");
		script.src = "https://api.example.test/sdk/auth/v1/parrot-auth.js";
		script.dataset.agent = "analyst";
		const first = installParrotAuth(window, script);
		const second = installParrotAuth(window, script);
		expect(first).toBe(second);
		const globals = window as Window & { ParrotAuth?: unknown; TrocAuth?: unknown };
		expect(globals.ParrotAuth).toBe(globals.TrocAuth);
		expect(first.TrocAuthError).toBeDefined();
		expect(first.ApiError).toBeDefined();
		await expect(first.query("bad/path")).rejects.toMatchObject({ code: "invalid_slug" });
		await expect(first.agent("hello", undefined, { agent: "bad/path" })).rejects.toMatchObject({ code: "invalid_agent" });
	});

	it("agent posts query to the agent base of the grant", async () => {
		const root = { location: { href: "https://page.example.test/", origin: "https://page.example.test" } };
		const api = installParrotAuth(root as unknown as Window, null);
		api.configure({ apiBase: "https://api.example.test", agentApiBase: "https://agent.example.test", agent: "analyst" });
		const grant = { ...credentials, agent: { name: "analyst", api_base: "https://agent.example.test" } };
		vi.spyOn(api, "ready").mockResolvedValue(grant);
		const post = vi.spyOn(api.http, "post").mockResolvedValue({ data: "answer" });

		await expect(api.agent("hello")).resolves.toBe("answer");
		expect(post).toHaveBeenCalledWith(
			"/api/v1/agents/chat/analyst",
			{ query: "hello", context: undefined, session_id: undefined, output_mode: undefined },
			{ baseURL: "https://agent.example.test" },
		);
	});

	it("an offline copy installs without a base and accepts configure", () => {
		const root = { location: { href: "file:///tmp/page.html", origin: "null" } };
		const api = installParrotAuth(root as unknown as Window, null);
		expect(() => api.configure({ apiBase: "https://api.example.test" })).not.toThrow();
	});
});
