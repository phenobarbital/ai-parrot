import { fireEvent, render, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DevicePairing, DeviceTokens } from "$lib/auth-sdk/device-client";
import { createDeviceController, type DeviceController } from "$lib/auth-sdk/device-provider";
import type { AuthMethod, ResolvedAuthConfig } from "$lib/auth-sdk/types";

import DeviceSignIn from "./DeviceSignIn.svelte";

vi.mock("$lib/auth-sdk/device-provider", () => ({ createDeviceController: vi.fn() }));

const PROFILE = { clientId: "native", scope: "read" };
const TOKENS: DeviceTokens = { accessToken: "access", refreshToken: "refresh", expiresAt: Date.now() + 60_000 };
const PAIRING: DevicePairing = {
  deviceCode: "private-device-code",
  userCode: "BCDF-GHJK",
  verificationUriComplete: "https://evil.example/approve",
  expiresAt: Date.now() + 60_000,
  intervalMs: 1_000,
};
const URL_SHOWN = "https://agents.example/login?user_code=BCDF-GHJK";

interface Attempt {
  controller: DeviceController;
  method: string;
  signal: AbortSignal;
  pair: () => void;
  resolve: (tokens: DeviceTokens) => void;
  reject: (error: Error) => void;
}

let attempts: Attempt[] = [];

function fakeController(): DeviceController {
  const attempt = {} as Attempt;
  attempt.controller = {
    start: vi.fn((method, onPairing, signal) => {
      attempt.method = method;
      attempt.signal = signal;
      attempt.pair = () => onPairing(PAIRING, URL_SHOWN);
      return new Promise<DeviceTokens>((resolve, reject) => {
        attempt.resolve = resolve;
        attempt.reject = reject;
      });
    }),
    refresh: vi.fn(),
    current: vi.fn(() => null),
    cancel: vi.fn(),
    signOut: vi.fn(),
  };
  attempts.push(attempt);
  return attempt.controller;
}

function setup(methods: AuthMethod[] = ["basic", "device", "azure", "adfs"], onSuccess = vi.fn(async () => {})) {
  const onCancel = vi.fn();
  // Native-only deployment: the resolved methods cover the standalone client and stay at BasicAuth.
  const config = { methods: ["basic"] } as unknown as ResolvedAuthConfig;
  const view = render(DeviceSignIn, { props: { config, profile: PROFILE, offered: methods, onSuccess, onCancel } });
  return { view, onSuccess, onCancel };
}

async function pair(view: ReturnType<typeof setup>["view"]): Promise<Attempt> {
  await fireEvent.click(view.getByRole("button", { name: "Sign in with another device" }));
  const attempt = attempts.at(-1)!;
  attempt.pair();
  await view.findByTestId("device-user-code");
  return attempt;
}

describe("DeviceSignIn", () => {
  beforeEach(() => {
    attempts = [];
    vi.mocked(createDeviceController).mockReset().mockImplementation(fakeController);
  });

  it("shows only enabled device Azure ADFS options", () => {
    const { view } = setup(["basic", "azure"]);

    expect(view.getByRole("button", { name: "Sign in with another device" })).toBeTruthy();
    expect(view.getByRole("button", { name: "Device sign-in with Microsoft Azure" })).toBeTruthy();
    expect(view.queryByRole("button", { name: "Device sign-in with ADFS" })).toBeNull();
    expect(createDeviceController).not.toHaveBeenCalled();
  });

  it("starts the selected provider pairing", async () => {
    const { view } = setup();
    await fireEvent.click(view.getByRole("button", { name: "Device sign-in with ADFS" }));

    expect(attempts[0].method).toBe("adfs");
  });

  it("opens validated verification link and handoff controller on success", async () => {
    const { view, onSuccess } = setup();
    const attempt = await pair(view);

    const link = view.getByRole("link", { name: "Open verification page" });
    expect(link.getAttribute("href")).toBe(URL_SHOWN);
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(view.getByTestId("device-user-code").textContent).toBe("BCDF-GHJK");
    expect(view.container.innerHTML).not.toContain("private-device-code");

    attempt.resolve(TOKENS);
    await waitFor(() => expect(onSuccess).toHaveBeenCalledWith(TOKENS, attempt.controller));
    view.unmount();

    expect(attempt.controller.cancel).not.toHaveBeenCalled();
  });

  it("destroys the controller when the grant is not accepted", async () => {
    const onSuccess = vi.fn(async () => {
      throw new Error("unknown");
    });
    const { view } = setup(undefined, onSuccess);
    const attempt = await pair(view);
    attempt.resolve(TOKENS);

    expect((await view.findByRole("alert")).textContent).toContain("could not be completed");
    expect(attempt.controller.cancel).toHaveBeenCalled();
  });

  it("explains a denial and offers a new code", async () => {
    const { view, onSuccess } = setup();
    const attempt = await pair(view);
    attempt.reject(new Error("denied"));

    expect((await view.findByRole("alert")).textContent).toContain("denied");
    expect(attempt.controller.cancel).toHaveBeenCalled();
    await fireEvent.click(view.getByRole("button", { name: "Get a new code" }));
    expect(attempts).toHaveLength(2);
    expect(onSuccess).not.toHaveBeenCalled();
  });

  it("cancel or unmount discards stale pairing", async () => {
    const { view, onSuccess, onCancel } = setup();
    const first = await pair(view);
    await fireEvent.click(view.getByRole("button", { name: "Cancel" }));

    expect(first.signal.aborted).toBe(true);
    expect(first.controller.cancel).toHaveBeenCalled();
    expect(onCancel).toHaveBeenCalledOnce();
    expect(view.queryByTestId("device-user-code")).toBeNull();

    // Late results of the cancelled attempt change nothing.
    first.pair();
    first.resolve(TOKENS);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(view.queryByTestId("device-user-code")).toBeNull();
    expect(onSuccess).not.toHaveBeenCalled();

    const second = await pair(view);
    view.unmount();
    expect(second.signal.aborted).toBe(true);
    expect(second.controller.cancel).toHaveBeenCalled();
  });
});
