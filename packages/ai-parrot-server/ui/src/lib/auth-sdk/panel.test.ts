// FEAT-1069 M2: the standalone C1 panel in jsdom. The closed shadow root is captured from attachShadow so the
// tests can reach the controls the same way a user would, and no fetch, storage or network is involved.
import { afterEach, describe, expect, it, vi } from "vitest";
import { mountAuthPanel } from "./panel";
import type { AuthPanelAction, MfaChallenge } from "./types";

const TOTP_BACKUP: MfaChallenge = {
  challenge: "ch_totp",
  providers: ["totp", "backup"],
  preferred: "totp",
  expiresAt: 1_800_000_300_000,
};

const EMAIL: MfaChallenge = {
  challenge: "ch_email",
  providers: ["email", "backup"],
  preferred: "email",
  expiresAt: 1_800_000_300_000,
};

function mount(onAction = vi.fn<(action: AuthPanelAction) => void>()) {
  const spy = vi.spyOn(Element.prototype, "attachShadow");
  const panel = mountAuthPanel(document, onAction);
  const root = spy.mock.results[0].value as ShadowRoot;
  spy.mockRestore();
  const $ = <E extends Element = HTMLElement>(selector: string) => {
    const found = root.querySelector(selector);
    if (!found) throw new Error(`missing ${selector}`);
    return found as E;
  };
  const shown = (selector: string) => !$(selector).closest("[hidden]");
  return { panel, onAction, root, $, shown };
}

function keydown(target: Element, key: string, shiftKey = false) {
  const event = new KeyboardEvent("keydown", { key, shiftKey, bubbles: true, cancelable: true });
  target.dispatchEvent(event);
  return event;
}

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

describe("Auth panel", () => {
  it("renders chooser and BasicAuth fields safely", () => {
    const { panel, onAction, $, shown, root } = mount();
    panel.render({ kind: "choose", methods: ["basic", "device", "device"] });
    const labels = Array.from(root.querySelectorAll<HTMLButtonElement>(".methods button")).map(
      (button) => button.textContent,
    );
    // Only the supplied methods appear, once each; azure and adfs were not enabled.
    expect(labels).toEqual(["User name and password", "Navigator device sign-in"]);
    expect(shown(".choose")).toBe(true);
    expect(shown("form.pw")).toBe(false);

    $<HTMLButtonElement>(".methods button[data-method=basic]").click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "select", method: "basic" });

    const hostile = "<img src=x onerror=alert(1)> stop";
    panel.render({ kind: "password", message: hostile });
    expect(shown("form.pw")).toBe(true);
    expect($("#pa-status").textContent).toBe(hostile);
    expect(root.querySelector("img")).toBeNull();
    expect($("label[for=pa-user]").textContent).toBe("User name or email");
    expect($("#pa-user").getAttribute("autocomplete")).toBe("username");
    expect($<HTMLInputElement>("#pa-pass").type).toBe("password");
    expect($("#pa-pass").getAttribute("autocomplete")).toBe("current-password");
    expect($("#pa-status").getAttribute("aria-live")).toBe("polite");
    expect($("#pa-user").getAttribute("aria-invalid")).toBe("true");
  });

  it("submits credentials, clears the password and wires cancel and sign-out", () => {
    const { panel, onAction, $, root } = mount();
    panel.render({ kind: "password" });
    $<HTMLInputElement>("#pa-user").value = "  jdoe ";
    $<HTMLInputElement>("#pa-pass").value = "pa55";
    $<HTMLButtonElement>("form.pw button[type=submit]").click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "password", username: "jdoe", password: "pa55" });
    expect($<HTMLInputElement>("#pa-pass").value).toBe("");

    panel.render({ kind: "password" });
    $<HTMLInputElement>("#pa-user").value = "";
    $<HTMLButtonElement>("form.pw button[type=submit]").click();
    expect($("#pa-status").textContent).toBe("Enter your user name and password.");
    expect(onAction).toHaveBeenCalledTimes(1);

    $<HTMLButtonElement>(".cancel-pw").click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "cancel" });

    expect($(".chip-out").textContent).toBe("Sign In");
    expect($(".chip-out").closest("[hidden]")).toBeNull();
    $<HTMLButtonElement>(".chip-out").click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "signIn" });

    panel.render({ kind: "choose", methods: ["basic"] });
    panel.render({ kind: "signedIn", message: "Signed in as jdoe" });
    expect($("[role=status]").textContent).toBe("Signed in as jdoe");
    $<HTMLButtonElement>(".chip-out").click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "signOut" });
    expect(root.querySelector(".chip")?.closest("[hidden]")).toBeNull();
  });

  it("renders offered MFA factors and emits verify/resend", () => {
    const { panel, onAction, $, shown, root } = mount();
    panel.render({ kind: "mfa", challenge: TOTP_BACKUP });
    expect(shown("form.code")).toBe(true);
    expect($(".code-help").textContent).toBe("Enter the 6-digit code from your authenticator app.");
    expect($<HTMLInputElement>("#pa-code").getAttribute("autocomplete")).toBe("one-time-code");
    // Only the factors the challenge offers: backup appears as a switch, email does not, and no resend.
    const switches = Array.from(root.querySelectorAll<HTMLButtonElement>(".switch")).map((b) => b.textContent);
    expect(switches).toEqual(["Use a backup code"]);
    expect(root.querySelector(".resend")).toBeNull();

    $<HTMLInputElement>("#pa-code").value = "123 456";
    $<HTMLButtonElement>("form.code button[type=submit]").click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "verify", provider: "totp", code: "123456" });

    panel.render({ kind: "mfa", challenge: TOTP_BACKUP });
    $<HTMLButtonElement>(".switch").click();
    expect($(".code-label").textContent).toBe("Backup code");
    expect($<HTMLInputElement>("#pa-code").getAttribute("autocomplete")).toBe("off");

    $<HTMLButtonElement>("form.code button[type=submit]").click();
    expect($("#pa-status").textContent).toBe("Enter the code.");
    expect(onAction).toHaveBeenCalledTimes(1);

    panel.render({ kind: "mfa", challenge: EMAIL, message: "Check your inbox." });
    expect($("#pa-status").textContent).toBe("Check your inbox.");
    const resend = $<HTMLButtonElement>(".resend");
    resend.click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "resend" });
    expect(resend.disabled).toBe(true);
    panel.render({ kind: "mfa", challenge: EMAIL });
    expect($<HTMLButtonElement>(".resend").disabled).toBe(false);
  });

  it("focus and Escape restore host focus", () => {
    const host = document.createElement("button");
    host.textContent = "Open";
    document.body.appendChild(host);
    host.focus();
    const { panel, onAction, $, root } = mount();
    panel.render({ kind: "password" });
    expect(root.activeElement).toBe($("#pa-user"));

    keydown($("#pa-user"), "Escape");
    expect(onAction).toHaveBeenLastCalledWith({ kind: "cancel" });
    expect(document.activeElement).toBe(host);
    expect($("[role=dialog]").closest("[hidden]")).not.toBeNull();
  });

  it("traps Tab inside the open panel", () => {
    const { panel, root, $ } = mount();
    panel.render({ kind: "password" });
    const cancel = $<HTMLButtonElement>(".cancel-pw");
    const submit = $<HTMLButtonElement>("form.pw button[type=submit]");
    submit.focus();
    expect(keydown(submit, "Tab").defaultPrevented).toBe(false);
    cancel.focus();
    expect(keydown(cancel, "Tab").defaultPrevented).toBe(true);
    expect(root.activeElement).toBe($(".close"));
    expect(keydown($(".close"), "Tab", true).defaultPrevented).toBe(true);
    expect(root.activeElement).toBe(cancel);
  });

  it("destroy clears listeners and does not leak inputs", () => {
    const onAction = vi.fn<(action: AuthPanelAction) => void>();
    const { panel, root, $ } = mount(onAction);
    panel.render({ kind: "mfa", challenge: TOTP_BACKUP });
    $<HTMLInputElement>("#pa-code").value = "654321";
    const cancel = $<HTMLButtonElement>(".cancel-code");

    panel.destroy();
    expect(document.body.children.length).toBe(0);
    expect($<HTMLInputElement>("#pa-code").value).toBe("");

    cancel.click();
    panel.render({ kind: "password" });
    panel.destroy();
    expect(onAction).not.toHaveBeenCalled();
    expect(root.querySelector("form.pw")?.closest("[hidden]")).not.toBeNull();
  });

  it("shows the waiting and error states with a cancel control and no secrets", () => {
    const { panel, onAction, $, shown } = mount();
    panel.render({ kind: "waiting" });
    expect(shown("[role=dialog]")).toBe(true);
    expect($("#pa-status").textContent).toBe("Waiting for the sign-in to finish.");
    expect(shown(".idle")).toBe(true);
    $<HTMLButtonElement>(".cancel-idle").click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "cancel" });

    panel.render({ kind: "error", message: "Too many tries." });
    expect($("#pa-status").dataset.tone).toBe("error");
    expect($("#pa-status").textContent).toBe("Too many tries.");
    expect(shown("form.pw")).toBe(false);
    expect(shown("form.code")).toBe(false);
  });

  it("an MFA challenge without a known factor shows only the unavailable line", () => {
    const { panel, $, shown } = mount();
    panel.render({ kind: "mfa", challenge: { ...TOTP_BACKUP, providers: ["sms"] } });
    expect(shown("form.code")).toBe(false);
    expect($("#pa-status").textContent).toBe("Two-step verification is not available now. Try again later.");
  });

  const PAIR = {
    kind: "pair" as const,
    userCode: "ABCD-EFGH",
    verificationUrl: "https://login.example.test/login?user_code=ABCD-EFGH&provider=azure",
    expiresAt: 1_800_000_300_000,
  };

  it("renders the pairing code with a safe link, a new code control and cancel", () => {
    const { panel, onAction, $, shown, root } = mount();
    panel.render(PAIR);
    const link = $<HTMLAnchorElement>(".verify-link");
    expect($(".user-code").textContent).toBe("ABCD-EFGH");
    expect(link.href).toBe(PAIR.verificationUrl);
    expect(link.target).toBe("_blank");
    expect(link.rel).toBe("noopener noreferrer");
    expect(root.activeElement).toBe(link);
    expect(shown(".other-method")).toBe(false);

    $<HTMLButtonElement>(".new-code").click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "newCode" });
    $<HTMLButtonElement>(".cancel-idle").click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "cancel" });
    expect($(".user-code").textContent).toBe("");
    expect(link.hasAttribute("href")).toBe(false);
  });

  it("refuses an unsafe verification link", () => {
    const { panel, $, shown } = mount();
    for (const verificationUrl of ["javascript:alert(1)", "http://evil.example.test/", "https://a:b@example.test/"]) {
      panel.render({ ...PAIR, verificationUrl });
      expect(shown(".verify-link")).toBe(false);
      expect($(".verify-link").hasAttribute("href")).toBe(false);
    }
  });

  it("offers another method during pairing without ending it until one is picked", () => {
    const { panel, onAction, $, shown } = mount();
    panel.render({ ...PAIR, methods: ["basic", "azure", "adfs"] });
    $<HTMLButtonElement>(".other-method").click();
    expect(shown(".choose")).toBe(true);
    expect(shown(".pair")).toBe(false);
    expect(onAction).not.toHaveBeenCalled();
    $<HTMLButtonElement>(".methods button[data-method=basic]").click();
    expect(onAction).toHaveBeenLastCalledWith({ kind: "select", method: "basic" });
  });

  it("shows a new code control on a retryable error only", () => {
    const { panel, shown } = mount();
    panel.render({ kind: "error", message: "Denied." });
    expect(shown(".new-code")).toBe(false);
    panel.render({ kind: "error", message: "Denied.", canRetry: true });
    expect(shown(".new-code")).toBe(true);
  });
});
