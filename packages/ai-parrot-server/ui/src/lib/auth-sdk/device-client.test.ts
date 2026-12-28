import { describe, expect, it, vi } from "vitest";
import type { DeviceProfile, ResolvedAuthConfig } from "./types";
import {
	createPkce,
	deviceVerificationUrl,
	pollDeviceToken,
	refreshDeviceToken,
	requestDeviceCode,
	revokeDeviceToken,
} from "./device-client";

const config: ResolvedAuthConfig = {
	apiBase: "https://api.example.test",
	authBase: "https://auth.example.test",
	loginBase: "https://login.example.test/base",
	agentApiBase: "https://api.example.test",
	agent: null,
	methods: ["device", "azure", "adfs"],
	method: null,
	standaloneDevice: { clientId: "public-client", scope: "read" },
	nativeDevice: null,
	parentOrigin: null,
};
const profile: DeviceProfile = { clientId: "public-client", scope: "read" };

function reply(body: unknown, status = 200): Response {
	return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("Device client", () => {
	it("PKCE S256 and configured public profile", async () => {
		const pkce = await createPkce();
		expect(pkce.verifier).toMatch(/^[A-Za-z0-9_-]{43}$/);
		expect(pkce.challenge).toMatch(/^[A-Za-z0-9_-]{43}$/);
		const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
			reply({ device_code: "private", user_code: "ABCD-EFGH", expires_in: 300, interval: 5 }),
		);
		await requestDeviceCode(config, profile, pkce.challenge, new AbortController().signal);
		const [, init] = fetchMock.mock.calls[0];
		expect(init?.credentials).toBe("omit");
		const body = new URLSearchParams(init?.body as string);
		expect(body.get("client_id")).toBe("public-client");
		expect(body.get("scope")).toBe("read");
		expect(body.get("code_challenge")).toBe(pkce.challenge);
		expect(body.get("code_challenge_method")).toBe("S256");
		fetchMock.mockRestore();
	});

	it("validates pairing token response and protocol status", async () => {
		const fetchMock = vi.spyOn(globalThis, "fetch");
		fetchMock.mockResolvedValueOnce(reply({ user_code: "only-public", expires_in: 30, interval: 1 }));
		await expect(requestDeviceCode(config, profile, "challenge", new AbortController().signal)).rejects.toThrow("device_config");
		fetchMock.mockResolvedValueOnce(reply({ error: "authorization_pending" }, 400));
		await expect(
			pollDeviceToken(
				config,
				profile,
				{ deviceCode: "private", userCode: "PUBLIC", verificationUriComplete: null, expiresAt: Date.now() + 1_000, intervalMs: 1_000 },
				"verifier",
				new AbortController().signal,
			),
		).resolves.toEqual({ kind: "pending" });
		fetchMock.mockRestore();
	});

	it("generic and Azure ADFS link fixed origin with public code only", () => {
		const pairing = { deviceCode: "private-device-code", userCode: "PUBLIC-CODE", verificationUriComplete: "https://elsewhere.test/device", expiresAt: 1, intervalMs: 1 };
		for (const method of ["device", "azure", "adfs"] as const) {
			const url = new URL(deviceVerificationUrl(config, pairing, method));
			expect(url.origin).toBe("https://login.example.test");
			expect(url.pathname).toBe("/base/login");
			expect(url.toString()).not.toContain(pairing.deviceCode);
			expect(url.searchParams.get("user_code")).toBe("PUBLIC-CODE");
		}
		expect(new URL(deviceVerificationUrl(config, pairing, "azure")).searchParams.get("provider")).toBe("azure");
		const shared = { ...config, loginBase: config.authBase };
		expect(deviceVerificationUrl(shared, pairing, "adfs")).toBe(
			"https://auth.example.test/oauth2/login?provider=adfs&device_user_code=PUBLIC-CODE",
		);
	});

	it("uses an upstream verification link only for the trusted origin and paired user code", () => {
		const upstream = { ...config, loginBase: null };
		const pairing = { deviceCode: "private", userCode: "PUBLIC", expiresAt: 1, intervalMs: 1 };
		const link = (verificationUriComplete: string | null) =>
			deviceVerificationUrl(upstream, { ...pairing, verificationUriComplete }, "device");
		const complete = "https://auth.example.test/verify?user_code=PUBLIC";
		expect(link(complete)).toBe(complete);
		for (const uri of [null, "invalid", complete.replace("auth.", "other."), complete.replace("PUBLIC", "OTHER"),
			complete + "&device_code=private", complete + "#fragment", complete.replace("auth.", "user@auth.")]) {
			expect(link(uri)).toBe("https://auth.example.test/oauth2/device?user_code=PUBLIC");
		}
	});

	it("transient network redirects cancellation errors sanitized", async () => {
		const fetchMock = vi.spyOn(globalThis, "fetch");
		fetchMock.mockRejectedValueOnce(new TypeError("private DNS failure"));
		await expect(
			pollDeviceToken(config, profile, { deviceCode: "private", userCode: "public", verificationUriComplete: null, expiresAt: 1, intervalMs: 1 }, "v", new AbortController().signal),
		).resolves.toEqual({ kind: "failed", reason: "network" });
		fetchMock.mockResolvedValueOnce(new Response(null, { status: 302, headers: { Location: "https://other.example.test" } }));
		await expect(
			pollDeviceToken(config, profile, { deviceCode: "private", userCode: "public", verificationUriComplete: null, expiresAt: 1, intervalMs: 1 }, "v", new AbortController().signal),
		).resolves.toEqual({ kind: "failed", reason: "unexpected" });
		fetchMock.mockRestore();
	});

	it("refresh omitted replacement and revoke behavior", async () => {
		const fetchMock = vi.spyOn(globalThis, "fetch");
		fetchMock.mockResolvedValueOnce(reply({ token_type: "Bearer", access_token: "access", expires_in: 60 }));
		await expect(refreshDeviceToken(config, profile, "refresh", new AbortController().signal)).resolves.toMatchObject({
			accessToken: "access",
			refreshToken: "refresh",
		});
		fetchMock.mockResolvedValueOnce(new Response(null, { status: 200 }));
		await expect(revokeDeviceToken(config, profile, "access", "access_token")).resolves.toBe(true);
		const body = new URLSearchParams(fetchMock.mock.calls[1][1]?.body as string);
		expect(body.get("token")).toBe("access");
		expect(body.get("token_type_hint")).toBe("access_token");
		fetchMock.mockRestore();
	});
});
