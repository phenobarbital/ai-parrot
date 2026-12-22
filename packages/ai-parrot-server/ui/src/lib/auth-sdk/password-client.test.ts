import { afterEach, beforeEach, describe, it, expect, vi } from "vitest";
import { loginWithPassword, logoutPassword, resendMfaCode, verifyMfa } from "./password-client";
import type { LoginTransport, MfaChallenge } from "./types";

// Fixtures mirror the navigator-auth envelopes used by the FEAT-1130 login client (recovered from Navigator da4afef6a).
const API = "https://api.example.com";
const NOW = 1_800_000_000_000;
const CHALLENGE = "ch_0123456789";
const SESSION_TOKEN = "h.p.s";
const CHALLENGE_TTL_S = 300;

const json = (status: number, body: unknown): Response =>
	new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const offeredChallenge = (overrides: Partial<MfaChallenge> = {}): MfaChallenge => ({
	challenge: CHALLENGE,
	providers: ["totp", "backup"],
	preferred: "totp",
	expiresAt: NOW + CHALLENGE_TTL_S * 1000,
	...overrides,
});

/** A fake fetch whose single response is produced by `respond`; calls are recorded on the mock. */
function fakeFetch(respond: (url: string, init?: RequestInit) => Promise<Response> | Response) {
	return vi.fn(async (url: string, init?: RequestInit) => respond(url, init));
}

function transportFor(fetchMock: ReturnType<typeof fakeFetch>, overrides: Partial<LoginTransport> = {}): LoginTransport {
	return {
		base: API,
		credentials: "omit",
		fetchImpl: fetchMock as unknown as typeof fetch,
		...overrides,
	};
}

const sentBody = (fetchMock: ReturnType<typeof fakeFetch>, index = 0): unknown =>
	JSON.parse(String(fetchMock.mock.calls[index]?.[1]?.body));

beforeEach(() => {
	vi.useFakeTimers({ now: NOW });
});

afterEach(() => {
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

describe("Password client", () => {
	it("posts BasicAuth JSON with correct header and credentials", async () => {
		const fetchMock = fakeFetch(() =>
			json(200, { token: SESSION_TOKEN, expires_in: 3600, username: "jdoe@example.com" }),
		);
		const outcome = await loginWithPassword(transportFor(fetchMock), "jdoe@example.com", "pa55");

		expect(fetchMock).toHaveBeenCalledTimes(1);
		const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
		expect(url).toBe(`${API}/api/v1/login`);
		expect(url).not.toContain("pa55");
		expect(url).not.toContain("jdoe");
		expect(init.method).toBe("POST");
		expect(init.credentials).toBe("omit");
		expect(init.redirect).toBe("manual");
		const headers = init.headers as Record<string, string>;
		expect(headers["X-Auth-Method"]).toBe("BasicAuth");
		expect(headers["Content-Type"]).toBe("application/json");
		expect(Object.keys(headers).map((h) => h.toLowerCase())).not.toContain("authorization");
		expect(sentBody(fetchMock)).toEqual({ username: "jdoe@example.com", password: "pa55" });

		expect(outcome).toEqual({
			kind: "session",
			token: SESSION_TOKEN,
			expiresAt: NOW + 3600 * 1000,
			envelope: { token: SESSION_TOKEN, expires_in: 3600, username: "jdoe@example.com" },
		});
	});

	it("distinguishes MFA challenge from ordinary 401", async () => {
		const mfa = fakeFetch(() =>
			json(401, {
				mfa_required: true,
				challenge: CHALLENGE,
				providers: ["totp", "backup", "unknown-factor"],
				preferred: "totp",
				expires_in: CHALLENGE_TTL_S,
			}),
		);
		expect(await loginWithPassword(transportFor(mfa), "jdoe", "pa55")).toEqual({
			kind: "mfa",
			challenge: {
				challenge: CHALLENGE,
				providers: ["totp", "backup"],
				preferred: "totp",
				username: "jdoe",
				expiresAt: NOW + CHALLENGE_TTL_S * 1000,
			},
		});

		const plain = fakeFetch(() => json(401, { error: "invalid_credentials" }));
		expect(await loginWithPassword(transportFor(plain), "jdoe", "wrong")).toEqual({
			kind: "refused",
			reason: "bad_credentials",
		});

		const noChallenge = fakeFetch(() => json(401, { mfa_required: true, providers: ["totp"], expires_in: 300 }));
		expect(await loginWithPassword(transportFor(noChallenge), "jdoe", "pa55")).toEqual({
			kind: "refused",
			reason: "unknown",
		});
	});

	it("verifies only offered live TOTP email backup factors", async () => {
		// A factor that was not offered on the challenge is never sent.
		const notOffered = fakeFetch(() => json(200, { token: SESSION_TOKEN }));
		expect(await verifyMfa(transportFor(notOffered), offeredChallenge(), "email", "123456")).toEqual({
			kind: "refused",
			reason: "unknown",
		});
		expect(notOffered).not.toHaveBeenCalled();

		// An unknown provider name is never sent either.
		expect(await verifyMfa(transportFor(notOffered), offeredChallenge({ providers: ["sms"] }), "sms", "1")).toEqual({
			kind: "refused",
			reason: "unknown",
		});
		expect(notOffered).not.toHaveBeenCalled();

		// An expired challenge is refused without a request.
		const expired = fakeFetch(() => json(200, { token: SESSION_TOKEN }));
		vi.setSystemTime(NOW + CHALLENGE_TTL_S * 1000);
		expect(await verifyMfa(transportFor(expired), offeredChallenge(), "totp", "123456")).toEqual({
			kind: "refused",
			reason: "challenge_expired",
		});
		expect(expired).not.toHaveBeenCalled();
		vi.setSystemTime(NOW);

		// A live, offered factor is sent with {challenge, provider, code} and no remember_device.
		const verify = fakeFetch(() => json(200, { token: SESSION_TOKEN, expires_in: 600 }));
		const outcome = await verifyMfa(transportFor(verify), offeredChallenge(), "totp", "123456");
		const [url, init] = verify.mock.calls[0] as unknown as [string, RequestInit];
		expect(url).toBe(`${API}/auth/mfa/verify`);
		expect(init.credentials).toBe("omit");
		expect(sentBody(verify)).toEqual({ challenge: CHALLENGE, provider: "totp", code: "123456" });
		expect(outcome).toMatchObject({ kind: "session", token: SESSION_TOKEN, expiresAt: NOW + 600 * 1000 });

		// A wrong code keeps the attempts left.
		const wrong = fakeFetch(() => json(401, { error: "invalid_code", attempts_remaining: 2 }));
		expect(await verifyMfa(transportFor(wrong), offeredChallenge(), "backup", "000000")).toEqual({
			kind: "refused",
			reason: "invalid_code",
			attemptsRemaining: 2,
		});
	});

	it("resend never extends original expiry", async () => {
		const challenge = offeredChallenge();
		const resend = fakeFetch(() => json(202, { expires_in: CHALLENGE_TTL_S }));

		// Resend 100 s into the window: the server's fresh lifetime must not move the deadline.
		vi.setSystemTime(NOW + 100_000);
		const outcome = await resendMfaCode(transportFor(resend), challenge);
		expect(resend.mock.calls[0]?.[0]).toBe(`${API}/auth/mfa/challenge`);
		expect(sentBody(resend)).toEqual({ challenge: CHALLENGE });
		expect(outcome).toEqual({ kind: "mfa", challenge });
		expect(outcome.kind === "mfa" && outcome.challenge.expiresAt).toBe(NOW + CHALLENGE_TTL_S * 1000);

		// Past the original deadline there is no request at all.
		vi.setSystemTime(NOW + CHALLENGE_TTL_S * 1000 + 1);
		expect(await resendMfaCode(transportFor(resend), challenge)).toEqual({
			kind: "refused",
			reason: "challenge_expired",
		});
		expect(resend).toHaveBeenCalledTimes(1);
	});

	it("gives up on a hung login, verify or resend after 15 s", async () => {
		const hang = fakeFetch(
			(_url, init) =>
				new Promise<Response>((_resolve, reject) => {
					init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
				}),
		);
		const pending = [
			loginWithPassword(transportFor(hang), "jdoe", "pa55"),
			verifyMfa(transportFor(hang), offeredChallenge(), "totp", "123456"),
			resendMfaCode(transportFor(hang), offeredChallenge()),
		];
		await vi.advanceTimersByTimeAsync(15_000);
		for (const outcome of await Promise.all(pending)) {
			expect(outcome).toEqual({ kind: "refused", reason: "network" });
		}
		expect(vi.getTimerCount()).toBe(0);
	});

	it("sanitizes malformed failures redirects cancellation and logout", async () => {
		// A 200 without a token is never a session.
		const noToken = fakeFetch(() => json(200, { username: "jdoe" }));
		expect(await loginWithPassword(transportFor(noToken), "jdoe", "pa55")).toEqual({
			kind: "refused",
			reason: "unknown",
		});

		// A redirect is refused, never followed.
		const redirect = fakeFetch(
			() => new Response(null, { status: 302, headers: { location: "https://evil.example.com/steal" } }),
		);
		expect(await loginWithPassword(transportFor(redirect), "jdoe", "pa55")).toEqual({
			kind: "refused",
			reason: "redirect",
		});

		// A network failure is a network refusal.
		const offline = fakeFetch(() => {
			throw new TypeError("Failed to fetch");
		});
		expect(await loginWithPassword(transportFor(offline), "jdoe", "pa55")).toEqual({
			kind: "refused",
			reason: "network",
		});

		// A proxy HTML error body never reaches the outcome.
		const html = fakeFetch(() => new Response("<html>secret-body-xyz</html>", { status: 502 }));
		const htmlOutcome = await loginWithPassword(transportFor(html), "jdoe", "pa55");
		expect(htmlOutcome).toEqual({ kind: "refused", reason: "unknown" });
		expect(JSON.stringify(htmlOutcome)).not.toContain("secret-body");

		// An already-aborted signal sends nothing.
		const controller = new AbortController();
		controller.abort();
		const preAborted = fakeFetch(() => json(200, { token: SESSION_TOKEN }));
		expect(
			await loginWithPassword(transportFor(preAborted, { signal: controller.signal }), "jdoe", "pa55"),
		).toEqual({ kind: "refused", reason: "cancelled" });
		expect(preAborted).not.toHaveBeenCalled();

		// Cancelling an in-flight request resolves as cancelled.
		const inFlightController = new AbortController();
		const inFlight = fakeFetch(
			(_url, init) =>
				new Promise<Response>((_resolve, reject) => {
					init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
				}),
		);
		const pending = loginWithPassword(
			transportFor(inFlight, { signal: inFlightController.signal }),
			"jdoe",
			"pa55",
		);
		inFlightController.abort();
		expect(await pending).toEqual({ kind: "refused", reason: "cancelled" });

		// An insecure base throws before anything is sent.
		const insecure = fakeFetch(() => json(200, { token: SESSION_TOKEN }));
		await expect(
			loginWithPassword(transportFor(insecure, { base: "http://api.example.com" }), "jdoe", "pa55"),
		).rejects.toThrow("insecure_base");
		expect(insecure).not.toHaveBeenCalled();

		// Logout: confirmed only on 2xx; server errors, network failures and insecure bases are unconfirmed.
		expect(await logoutPassword(transportFor(fakeFetch(() => json(202, { message: "ok" }))), SESSION_TOKEN)).toBe(
			true,
		);
		expect(await logoutPassword(transportFor(fakeFetch(() => json(500, {}))), SESSION_TOKEN)).toBe(false);
		expect(
			await logoutPassword(
				transportFor(
					fakeFetch(() => {
						throw new TypeError("Failed to fetch");
					}),
				),
				SESSION_TOKEN,
			),
		).toBe(false);
		const logoutInsecure = fakeFetch(() => json(202, {}));
		expect(await logoutPassword(transportFor(logoutInsecure, { base: "http://api.example.com" }), SESSION_TOKEN)).toBe(
			false,
		);
		expect(logoutInsecure).not.toHaveBeenCalled();

		// Logout sends GET with the bearer and gives up after 5 s.
		const logoutCall = fakeFetch(() => json(202, {}));
		await logoutPassword(transportFor(logoutCall), SESSION_TOKEN);
		const [logoutUrl, logoutInit] = logoutCall.mock.calls[0] as unknown as [string, RequestInit];
		expect(logoutUrl).toBe(`${API}/api/v1/logout`);
		expect(logoutInit.method).toBe("GET");
		expect((logoutInit.headers as Record<string, string>).Authorization).toBe(`Bearer ${SESSION_TOKEN}`);

		const hang = fakeFetch(() => new Promise<Response>(() => {}));
		const pendingLogout = logoutPassword(transportFor(hang), SESSION_TOKEN);
		await vi.advanceTimersByTimeAsync(5_000);
		expect(await pendingLogout).toBe(false);
	});
});

describe("Password client account name and transport", () => {
	it("keeps the password step's username on the session MFA produces", async () => {
		const fetchMock = fakeFetch(() => json(200, { token: SESSION_TOKEN, expires_in: 60 }));
		const outcome = await verifyMfa(transportFor(fetchMock), offeredChallenge({ username: "jdoe" }), "totp", "123456");
		expect(outcome).toMatchObject({ kind: "session", envelope: { username: "jdoe" } });
	});

	it("refuses plain HTTP unless the caller marks its own origin", async () => {
		const fetchMock = fakeFetch(() => json(200, { token: SESSION_TOKEN }));
		const transport = transportFor(fetchMock, { base: "http://parrot.lan:8080" });
		await expect(loginWithPassword(transport, "jdoe", "pa55")).rejects.toThrow("insecure_base");
		expect(fetchMock).not.toHaveBeenCalled();
		const outcome = await loginWithPassword({ ...transport, allowInsecure: true }, "jdoe", "pa55");
		expect(outcome.kind).toBe("session");
	});
});
