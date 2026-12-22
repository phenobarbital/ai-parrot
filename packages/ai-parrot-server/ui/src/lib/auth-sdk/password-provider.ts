import type { AuthPanelAction, AuthProvider, LoginOutcome, LoginTransport, MfaChallenge, ProviderContext } from "./types";
import { loginWithPassword, logoutPassword, resendMfaCode, verifyMfa } from "./password-client";

const REFUSAL_MESSAGES: Record<string, string> = {
	bad_credentials: "The username or password was not accepted.",
	invalid_code: "The verification code was not accepted.",
	challenge_expired: "This sign-in challenge has expired.",
	rate_limited: "Too many attempts. Please wait and try again.",
	strong_factor_required: "A stronger verification method is required.",
	no_factor_available: "No supported verification method is available.",
	mfa_unavailable: "Verification is temporarily unavailable.",
	account_disabled: "This account is unavailable.",
	network: "The sign-in service could not be reached.",
	redirect: "The sign-in service returned an unexpected redirect.",
	cancelled: "The sign-in request was cancelled.",
	unknown: "The sign-in request could not be completed.",
	insecure_base: "Sign-in requires HTTPS.",
};

/** Readable text for a refusal code; text that is not a known code is returned unchanged. */
export function refusalText(reason: string): string {
	return Object.hasOwn(REFUSAL_MESSAGES, reason) ? REFUSAL_MESSAGES[reason] : reason;
}

function refusalMessage(reason: string, attemptsRemaining?: number): string {
	const message = REFUSAL_MESSAGES[reason] ?? REFUSAL_MESSAGES.unknown;
	return typeof attemptsRemaining === "number" ? `${message} Attempts remaining: ${attemptsRemaining}.` : message;
}

/** Creates the in-memory C1 password and MFA provider. */
export function createPasswordProvider(transport: LoginTransport): AuthProvider {
	let context: ProviderContext | null = null;
	let challenge: MfaChallenge | null = null;
	let token: string | null = null;

	function live(): ProviderContext | null {
		return context && !context.signal.aborted ? context : null;
	}

	function publish(session: Extract<LoginOutcome, { kind: "session" }>): void {
		const current = live();
		if (!current) return;
		token = session.token;
		challenge = null;
		current.publish(session.token, session.expiresAt);
		current.render({ kind: "signedIn" });
	}

	function handleOutcome(outcome: LoginOutcome): void {
		const current = live();
		if (!current) return;
		if (outcome.kind === "session") return publish(outcome);
		if (outcome.kind === "mfa") {
			challenge = outcome.challenge;
			current.render({ kind: "mfa", challenge });
			return;
		}
		if (outcome.reason === "challenge_expired") {
			challenge = null;
			current.render({ kind: "password", message: refusalMessage(outcome.reason) });
			return;
		}
		renderFailure(refusalMessage(outcome.reason, outcome.attemptsRemaining));
	}

	function renderFailure(message: string): void {
		const current = live();
		if (!current) return;
		if (challenge) {
			current.render({ kind: "mfa", challenge, message });
			return;
		}
		current.render({ kind: "password", message });
	}

	async function request(action: AuthPanelAction): Promise<void> {
		const current = live();
		if (!current) return;
		const scopedTransport: LoginTransport = { ...transport, signal: current.signal };
		try {
			if (action.kind === "password") {
				handleOutcome(await loginWithPassword(scopedTransport, action.username, action.password));
				return;
			}
			if (action.kind === "verify") {
				if (!challenge) {
					current.render({ kind: "password", message: REFUSAL_MESSAGES.challenge_expired });
					return;
				}
				handleOutcome(await verifyMfa(scopedTransport, challenge, action.provider, action.code));
				return;
			}
			if (action.kind === "resend" && challenge) handleOutcome(await resendMfaCode(scopedTransport, challenge));
		} catch {
			renderFailure(REFUSAL_MESSAGES.unknown);
		}
	}

	return {
		async start(next: ProviderContext): Promise<void> {
			context = next;
			challenge = null;
			next.render({ kind: "password" });
		},
		handle: request,
		async reauthenticate(next: ProviderContext): Promise<void> {
			context = next;
			challenge = null;
			token = null;
			next.render({ kind: "password", message: "Your session has expired. Sign in again." });
		},
		cancel(): void {
			challenge = null;
			context = null;
		},
		async signOut(): Promise<void> {
			const current = token;
			token = null;
			challenge = null;
			if (current) await logoutPassword(transport, current);
			live()?.render({ kind: "password" });
		},
	};
}
