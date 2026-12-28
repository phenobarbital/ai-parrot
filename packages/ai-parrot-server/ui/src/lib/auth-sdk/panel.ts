/**
 * FEAT-1069 M2/M5 — accessible standalone authentication panel (BasicAuth, MFA and device pairing).
 *
 * Ported from the FEAT-1130 Navigator sign-in panel (recovered from Navigator commit da4afef6a,
 * src/lib/troc-auth/standalone/panel.ts) and adapted to the AuthPanelState / AuthPanelAction contract in
 * ./types. The panel is a closed Shadow DOM tree with its own stylesheet, so the host page cannot restyle it
 * and it cannot restyle the host page. It never calls fetch, never reads or writes storage and never
 * publishes a token: it renders the state it is given and reports user actions through onAction.
 * Every server- or user-supplied string is written with textContent; the markup is static.
 */
import { preferredFactor } from "./password-client";
import css from "./panel.css?inline";
import type { AuthMethod, AuthPanel, AuthPanelAction, AuthPanelState, MfaChallenge } from "./types";

const MFA_PROVIDERS = ["totp", "email", "backup"] as const;
type MfaProvider = (typeof MFA_PROVIDERS)[number];

/** User-facing copy. The panel runs inside third-party HTML, so the strings live beside the markup. */
const COPY = {
	title: "Sign in to Navigator",
	close: "Close",
	chooseHelp: "Choose how you want to sign in.",
	chooseLabel: "Sign-in methods",
	methods: {
		basic: "User name and password",
		device: "Navigator device sign-in",
		azure: "Microsoft Azure",
		adfs: "SSO Login",
	} as Record<AuthMethod, string>,
	username: "User name or email",
	password: "Password",
	signIn: "Sign in",
	cancel: "Cancel",
	signedIn: "Signed in",
	signOut: "Sign out",
	required: "Enter your user name and password.",
	stepTitle: "Two-step verification",
	stepHelp: {
		totp: "Enter the 6-digit code from your authenticator app.",
		email: "Enter the 6-digit code that we sent to your email.",
		backup: "Enter one of your backup codes. Each code works one time.",
	} as Record<MfaProvider, string>,
	codeLabel: "Code",
	backupLabel: "Backup code",
	use: {
		backup: "Use a backup code",
		totp: "Use your authenticator app",
		email: "Use the code from your email",
	} as Record<MfaProvider, string>,
	resend: "Send a new code",
	verify: "Verify",
	codeRequired: "Enter the code.",
	waiting: "Waiting for the sign-in to finish.",
	unavailable: "Two-step verification is not available now. Try again later.",
	failed: "Something went wrong. Try again.",
	pairHelp: "Open the sign-in page and check that it shows this code.",
	codeName: "Sign-in code",
	verifyLink: "Open the sign-in page",
	newCode: "Get a new code",
	otherMethod: "Use another sign-in method",
} as const;

const TEMPLATE = `<style></style><div class="root">
<div class="chip" hidden><span class="chip-text" role="status"></span><button type="button" class="link chip-out"></button></div>
<section class="panel" role="dialog" aria-modal="true" aria-labelledby="pa-title" aria-describedby="pa-status" hidden>
<div class="head"><h2 id="pa-title" class="title"></h2><button type="button" class="close"><span aria-hidden="true">&times;</span></button></div>
<p id="pa-status" class="msg" aria-live="polite"></p>
<div class="choose" hidden><p class="choose-help"></p><div class="methods" role="group"></div></div>
<form class="pw" novalidate hidden>
<label for="pa-user"></label>
<input id="pa-user" name="username" type="text" autocomplete="username" autocapitalize="off" spellcheck="false" aria-describedby="pa-status">
<label for="pa-pass"></label>
<input id="pa-pass" name="password" type="password" autocomplete="current-password" aria-describedby="pa-status">
<button type="submit" class="primary"></button>
<button type="button" class="link cancel-pw"></button>
</form>
<form class="code" novalidate hidden>
<h3 class="subtitle"></h3>
<p class="code-help"></p>
<label for="pa-code" class="code-label"></label>
<input id="pa-code" name="code" type="text" spellcheck="false" aria-describedby="pa-status">
<button type="submit" class="primary"></button>
<div class="links"></div>
<button type="button" class="link cancel-code"></button>
</form>
<div class="pair" hidden>
<p class="pair-help"></p>
<output class="user-code"></output>
<a class="verify-link" target="_blank" rel="noopener noreferrer"></a>
</div>
<div class="idle" hidden><button type="button" class="primary new-code" hidden></button><button type="button" class="link cancel-idle"></button></div>
<button type="button" class="link other-method" hidden></button>
</section></div>`;

const isMfaProvider = (value: string): value is MfaProvider =>
	(MFA_PROVIDERS as readonly string[]).includes(value);

const isKnownMethod = (value: string): value is AuthMethod =>
	Object.prototype.hasOwnProperty.call(COPY.methods, value);

/** The app's rule: e-mail when preferred or the only primary factor, else TOTP; backup is the fallback. */
/** The verification page must be HTTPS (HTTP only on loopback, for development) and carry no userinfo. */
function safeLink(value: string): string | null {
	try {
		const url = new URL(value);
		const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
		const secure = url.protocol === "https:" || (url.protocol === "http:" && loopback);
		return secure && !url.username && !url.password ? url.href : null;
	} catch {
		return null;
	}
}

function queryDom(shadow: ShadowRoot) {
	const q = <E extends Element>(selector: string): E => {
		const found = shadow.querySelector(selector);
		if (!found) throw new Error(`auth panel markup is missing ${selector}`);
		return found as E;
	};
	return {
		style: q<HTMLStyleElement>("style"),
		chip: q<HTMLElement>(".chip"),
		chipText: q<HTMLElement>(".chip-text"),
		chipOut: q<HTMLButtonElement>(".chip-out"),
		dialog: q<HTMLElement>(".panel"),
		title: q<HTMLElement>(".title"),
		close: q<HTMLButtonElement>(".close"),
		status: q<HTMLElement>("#pa-status"),
		choose: q<HTMLElement>(".choose"),
		chooseHelp: q<HTMLElement>(".choose-help"),
		methods: q<HTMLElement>(".methods"),
		pw: q<HTMLFormElement>("form.pw"),
		user: q<HTMLInputElement>("#pa-user"),
		userLabel: q<HTMLLabelElement>("label[for=pa-user]"),
		pass: q<HTMLInputElement>("#pa-pass"),
		passLabel: q<HTMLLabelElement>("label[for=pa-pass]"),
		pwSubmit: q<HTMLButtonElement>("form.pw button[type=submit]"),
		pwCancel: q<HTMLButtonElement>(".cancel-pw"),
		code: q<HTMLFormElement>("form.code"),
		codeTitle: q<HTMLElement>(".subtitle"),
		codeHelp: q<HTMLElement>(".code-help"),
		codeLabel: q<HTMLLabelElement>(".code-label"),
		codeInput: q<HTMLInputElement>("#pa-code"),
		codeSubmit: q<HTMLButtonElement>("form.code button[type=submit]"),
		links: q<HTMLElement>(".links"),
		codeCancel: q<HTMLButtonElement>(".cancel-code"),
		idle: q<HTMLElement>(".idle"),
		idleCancel: q<HTMLButtonElement>(".cancel-idle"),
		pair: q<HTMLElement>(".pair"),
		pairHelp: q<HTMLElement>(".pair-help"),
		userCode: q<HTMLOutputElement>(".user-code"),
		verifyLink: q<HTMLAnchorElement>(".verify-link"),
		newCode: q<HTMLButtonElement>(".new-code"),
		otherMethod: q<HTMLButtonElement>(".other-method"),
	};
}

/**
 * Mounts one closed Shadow DOM panel on document.body and returns its controller. Rendering follows the
 * state the core supplies; user actions (method choice, password, verification code, resend, new device code,
 * cancel, sign-out) go to onAction. Escape and the close button emit `cancel`, collapse the panel and return focus
 * to the element that had it before the panel opened.
 */
export function mountAuthPanel(document: Document, onAction: (action: AuthPanelAction) => void): AuthPanel {
	const host = document.createElement("div");
	host.setAttribute("data-parrot-auth", "panel");
	const shadow = host.attachShadow({ mode: "closed" });
	shadow.innerHTML = TEMPLATE;
	const dom = queryDom(shadow);
	dom.style.textContent = css;
	dom.title.textContent = COPY.title;
	dom.close.setAttribute("aria-label", COPY.close);
	dom.chooseHelp.textContent = COPY.chooseHelp;
	dom.methods.setAttribute("aria-label", COPY.chooseLabel);
	dom.userLabel.textContent = COPY.username;
	dom.passLabel.textContent = COPY.password;
	dom.pwSubmit.textContent = COPY.signIn;
	dom.pwCancel.textContent = COPY.cancel;
	dom.codeTitle.textContent = COPY.stepTitle;
	dom.codeSubmit.textContent = COPY.verify;
	dom.codeCancel.textContent = COPY.cancel;
	dom.idleCancel.textContent = COPY.cancel;
	dom.chipOut.textContent = COPY.signOut;
	dom.pairHelp.textContent = COPY.pairHelp;
	dom.userCode.setAttribute("aria-label", COPY.codeName);
	dom.verifyLink.textContent = COPY.verifyLink;
	dom.newCode.textContent = COPY.newCode;
	dom.otherMethod.textContent = COPY.otherMethod;
	(document.body ?? document.documentElement).appendChild(host);

	// One signal owns every listener this controller adds; destroy() aborts them all.
	const lifecycle = new AbortController();
	const on = <E extends Event>(target: EventTarget, type: string, listener: (event: E) => void) =>
		target.addEventListener(type, listener as EventListener, { signal: lifecycle.signal });

	let destroyed = false;
	let signedIn = false;
	let shownKind: AuthPanelState["kind"] | null = null;
	let returnFocus: HTMLElement | null = null;
	let challengeId: string | null = null;
	let offered: MfaProvider[] = [];
	let provider: MfaProvider = "totp";
	let switchable: AuthMethod[] = [];

	function emit(action: AuthPanelAction) {
		if (!destroyed) onAction(action);
	}

	function clearSecrets() {
		dom.pass.value = "";
		dom.codeInput.value = "";
	}

	function clearPairing() {
		dom.userCode.textContent = "";
		dom.verifyLink.removeAttribute("href");
		dom.verifyLink.hidden = true;
	}

	function enableAll() {
		for (const button of shadow.querySelectorAll<HTMLButtonElement>("button")) button.disabled = false;
	}

	function setStatus(text: string | undefined, tone: "error" | "info") {
		dom.status.textContent = text ?? "";
		dom.status.dataset.tone = tone;
		const invalid = tone === "error" && Boolean(text);
		for (const input of [dom.user, dom.pass, dom.codeInput]) {
			if (invalid && !input.closest("[hidden]")) input.setAttribute("aria-invalid", "true");
			else input.removeAttribute("aria-invalid");
		}
	}

	function openDialog() {
		if (!dom.dialog.hidden) return;
		const active = document.activeElement;
		returnFocus = active instanceof HTMLElement && !host.contains(active) ? active : null;
		dom.dialog.hidden = false;
	}

	function restoreFocus() {
		const target = returnFocus;
		returnFocus = null;
		if (target?.isConnected) target.focus();
	}

	/** Esc, the close button and Cancel: drop transient secrets, collapse, hand focus back, report cancel. */
	function collapse() {
		if (destroyed) return;
		clearSecrets();
		clearPairing();
		setStatus("", "error");
		render({ kind: "signedOut" });
		emit({ kind: "cancel" });
	}

	function focusables(): HTMLElement[] {
		return Array.from(dom.dialog.querySelectorAll<HTMLElement>("button, input, a[href]")).filter(
			(el) => !el.closest("[hidden]") && !(el as HTMLButtonElement).disabled,
		);
	}

	on<KeyboardEvent>(dom.dialog, "keydown", (key) => {
		if (key.key === "Escape") {
			key.preventDefault();
			collapse();
			return;
		}
		if (key.key !== "Tab") return;
		const items = focusables();
		if (items.length === 0) return;
		const first = items[0];
		const last = items[items.length - 1];
		const active = shadow.activeElement;
		if (key.shiftKey && (active === first || !items.includes(active as HTMLElement))) {
			key.preventDefault();
			last.focus();
		} else if (!key.shiftKey && active === last) {
			key.preventDefault();
			first.focus();
		}
	});

	on(dom.close, "click", () => collapse());
	on(dom.pwCancel, "click", () => collapse());
	on(dom.codeCancel, "click", () => collapse());
	on(dom.idleCancel, "click", () => collapse());
	on(dom.newCode, "click", () => {
		dom.newCode.disabled = true;
		emit({ kind: "newCode" });
	});
	// Only shows the chooser; the current attempt ends when another method is picked.
	on(dom.otherMethod, "click", () => {
		clearSecrets();
		const buttons = renderChoose(switchable);
		for (const section of [dom.pw, dom.code, dom.pair, dom.idle, dom.otherMethod]) section.hidden = true;
		dom.choose.hidden = false;
		setStatus("", "info");
		shownKind = "choose";
		(buttons[0] ?? dom.close).focus();
	});
	on(dom.chipOut, "click", () => {
		dom.chipOut.disabled = true;
		emit({ kind: signedIn ? "signOut" : "signIn" });
	});

	on<SubmitEvent>(dom.pw, "submit", (event) => {
		event.preventDefault();
		const username = dom.user.value.trim();
		const password = dom.pass.value;
		if (!username || !password) {
			setStatus(COPY.required, "error");
			(username ? dom.pass : dom.user).focus();
			return;
		}
		dom.pass.value = ""; // the password never stays in the DOM after a submit
		const submit = dom.pwSubmit;
		submit.disabled = true;
		emit({ kind: "password", username, password });
	});

	on<SubmitEvent>(dom.code, "submit", (event) => {
		event.preventDefault();
		const code = dom.codeInput.value.replace(/\s+/g, "");
		if (!code) {
			setStatus(COPY.codeRequired, "error");
			dom.codeInput.focus();
			return;
		}
		dom.codeInput.value = "";
		dom.codeSubmit.disabled = true;
		emit({ kind: "verify", provider, code });
	});

	function linkButton(text: string, className: string, onClick: () => void): HTMLButtonElement {
		const button = document.createElement("button");
		button.type = "button";
		button.className = `link ${className}`;
		button.textContent = text;
		on(button, "click", onClick);
		return button;
	}

	function switchProvider(next: MfaProvider) {
		provider = next;
		refreshCodeForm();
		dom.codeInput.focus();
	}

	function resend(button: HTMLButtonElement) {
		button.disabled = true;
		emit({ kind: "resend" });
	}

	/** Labels, input mode and the switch links follow the provider currently chosen for the challenge. */
	function refreshCodeForm() {
		const backup = provider === "backup";
		dom.codeHelp.textContent = COPY.stepHelp[provider];
		dom.codeLabel.textContent = backup ? COPY.backupLabel : COPY.codeLabel;
		dom.codeInput.setAttribute("inputmode", backup ? "text" : "numeric");
		dom.codeInput.setAttribute("autocomplete", backup ? "off" : "one-time-code");
		dom.codeInput.maxLength = backup ? 12 : 6;
		dom.codeInput.value = "";
		const links: HTMLButtonElement[] = [];
		for (const other of offered) {
			if (other !== provider) links.push(linkButton(COPY.use[other], "switch", () => switchProvider(other)));
		}
		if (provider === "email") {
			const resendButton = linkButton(COPY.resend, "resend", () => resend(resendButton));
			links.push(resendButton);
		}
		dom.links.replaceChildren(...links);
	}

	function renderChoose(methods: AuthMethod[]): HTMLButtonElement[] {
		const seen = new Set<AuthMethod>();
		const buttons: HTMLButtonElement[] = [];
		for (const method of methods) {
			if (!isKnownMethod(method) || seen.has(method)) continue;
			seen.add(method);
			const button = document.createElement("button");
			button.type = "button";
			button.className = "method";
			button.dataset.method = method;
			button.textContent = COPY.methods[method];
			on(button, "click", () => emit({ kind: "select", method }));
			buttons.push(button);
		}
		dom.methods.replaceChildren(...buttons);
		return buttons;
	}

	/** Returns false when the challenge offers no known factor; the caller then shows the unavailable line. */
	function renderMfa(challenge: MfaChallenge): boolean {
		const known = challenge.providers.filter(isMfaProvider);
		offered = known.filter((item, index) => known.indexOf(item) === index);
		if (offered.length === 0) return false;
		if (challengeId !== challenge.challenge) {
			challengeId = challenge.challenge;
			provider = preferredFactor(challenge.preferred, offered) ?? "totp";
		} else if (!offered.includes(provider)) {
			provider = preferredFactor(challenge.preferred, offered) ?? "totp";
		}
		refreshCodeForm();
		return true;
	}

	function render(state: AuthPanelState): void {
		if (destroyed) return;
		// Every transition drops transient secrets and re-enables the buttons the core has not yet answered.
		clearSecrets();
		clearPairing();
		enableAll();
		if (state.kind === "signedIn" || state.kind === "signedOut") {
			signedIn = state.kind === "signedIn";
			dom.chipText.hidden = !signedIn;
			dom.chipText.textContent = state.kind === "signedIn" ? state.message ?? COPY.signedIn : "";
			dom.chipOut.textContent = signedIn ? COPY.signOut : "Sign In";
			dom.chipOut.disabled = false;
			dom.chip.hidden = false;
			if (!dom.dialog.hidden) {
				dom.dialog.hidden = true;
				shownKind = null;
				restoreFocus();
			}
			return;
		}
		dom.chip.hidden = true;
		const wasHidden = dom.dialog.hidden;
		openDialog();

		// Each branch fills its own section; `shown` is what the dialog displays for this state.
		let shown: AuthPanelState["kind"] = state.kind;
		let focusTarget: HTMLElement = dom.close;
		let message: string | undefined;
		let tone: "error" | "info" = "error";

		switch (state.kind) {
			case "choose": {
				const buttons = renderChoose(state.methods);
				focusTarget = buttons[0] ?? dom.close;
				break;
			}
			case "password": {
				message = state.message;
				focusTarget = dom.user.value ? dom.pass : dom.user;
				break;
			}
			case "mfa": {
				if (renderMfa(state.challenge)) {
					message = state.message;
					focusTarget = dom.codeInput;
				} else {
					// A challenge without a known factor cannot be completed here: show the unavailable line only.
					shown = "error";
					message = COPY.unavailable;
					focusTarget = dom.idleCancel;
				}
				break;
			}
			case "pair": {
				tone = "info";
				message = state.message ?? COPY.waiting;
				dom.userCode.textContent = state.userCode;
				const href = safeLink(state.verificationUrl);
				if (href) {
					dom.verifyLink.href = href;
					dom.verifyLink.hidden = false;
					focusTarget = dom.verifyLink;
				} else {
					tone = "error";
					message = COPY.failed;
					focusTarget = dom.idleCancel;
				}
				break;
			}
			case "waiting": {
				tone = "info";
				message = state.message ?? COPY.waiting;
				focusTarget = dom.idleCancel;
				break;
			}
			case "error": {
				message = state.message;
				focusTarget = dom.idleCancel;
				break;
			}
			default:
				break;
		}

		dom.choose.hidden = shown !== "choose";
		dom.pw.hidden = shown !== "password";
		dom.code.hidden = shown !== "mfa";
		dom.idle.hidden = !(shown === "waiting" || shown === "pair" || shown === "error");
		dom.pair.hidden = shown !== "pair";
		dom.newCode.hidden = !(state.kind === "pair" || (state.kind === "error" && state.canRetry));
		switchable = state.kind === "choose" ? [] : (state.methods ?? []);
		dom.otherMethod.hidden = switchable.length < 2;
		setStatus(message, tone);
		if (wasHidden || shownKind !== shown) focusTarget.focus();
		shownKind = shown;
	}

	return {
		render,
		destroy() {
			if (destroyed) return;
			clearSecrets();
			clearPairing();
			destroyed = true;
			lifecycle.abort();
			if (document.activeElement && host.contains(document.activeElement)) restoreFocus();
			returnFocus = null;
			challengeId = null;
			offered = [];
			host.remove();
		},
	};
}
