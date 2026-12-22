<!--
  DeviceSignIn (FEAT-1069, M6) — native Device Flow initiation.
  Owns one controller per attempt: shows the pairing code and a user-activated verification link, then
  hands tokens and controller to `onSuccess`. Every other exit (cancel, new code, failure, unmount)
  cancels the controller.
-->
<script lang="ts">
  import { onDestroy } from "svelte";

  import type { AuthMethod, ResolvedAuthConfig, DeviceProfile } from "$lib/auth-sdk/types";
  import type { DeviceTokens } from "$lib/auth-sdk/device-client";
  import { createDeviceController, type DeviceController } from "$lib/auth-sdk/device-provider";
  import { Button } from "$lib/ui/internal/shadcn/ui/button/index.js";

  interface Props {
    config: ResolvedAuthConfig;
    profile: DeviceProfile;
    /** Methods the server advertises; `config.methods` drops federated ones without a standalone client. */
    offered: readonly AuthMethod[];
    onSuccess: (tokens: DeviceTokens, controller: DeviceController) => Promise<void>;
    onCancel: () => void;
  }

  let { config, profile, offered, onSuccess, onCancel }: Props = $props();

  type Method = "device" | "azure" | "adfs";
  type Phase = "choose" | "requesting" | "pairing" | "completing" | "error";

  const LABELS: Record<Method, string> = {
    device: "Sign in with another device",
    azure: "Device sign-in with Microsoft Azure",
    adfs: "Device sign-in with ADFS",
  };
  const ALL_METHODS: readonly Method[] = ["device", "azure", "adfs"];
  const FAILURES: Record<string, string> = {
    denied: "The sign-in request was denied.",
    expired: "The code expired before it was approved.",
  };

  // The dedicated native client enables generic pairing; federated choices need the server to offer them.
  const methods = $derived(ALL_METHODS.filter((m) => m === "device" || offered.includes(m)));

  let phase = $state<Phase>("choose");
  let selected = $state<Method>("device");
  let pairing = $state<{ userCode: string; url: string; expiresAt: number } | null>(null);
  let message = $state("");

  /** The controller this component still owns; null once handed over or discarded. */
  let owned: DeviceController | null = null;
  let abort: AbortController | null = null;
  let attempt = 0;

  function discard(): void {
    attempt += 1;
    abort?.abort();
    owned?.cancel();
    abort = null;
    owned = null;
    pairing = null;
  }

  async function start(method: Method): Promise<void> {
    discard();
    const current = attempt;
    const controller = createDeviceController(config, profile);
    const signal = new AbortController();
    owned = controller;
    abort = signal;
    selected = method;
    message = "";
    phase = "requesting";

    try {
      const tokens = await controller.start(
        method,
        (next, url) => {
          if (current !== attempt) return;
          pairing = { userCode: next.userCode, url, expiresAt: next.expiresAt };
          phase = "pairing";
        },
        signal.signal,
      );
      if (current !== attempt) return;
      // Ownership passes to the receiver, which keeps the controller on success: unmounting (the
      // navigation that follows a sign-in) must not cancel it.
      owned = null;
      pairing = null;
      phase = "completing";
      try {
        await onSuccess(tokens, controller);
      } catch (error) {
        controller.cancel();
        throw error;
      }
    } catch (error: unknown) {
      if (current !== attempt) return;
      discard();
      const reason = error instanceof Error ? error.message : "";
      message = FAILURES[reason] ?? "Device sign-in could not be completed.";
      phase = "error";
    }
  }

  function cancel(): void {
    discard();
    message = "";
    phase = "choose";
    onCancel();
  }

  onDestroy(discard);
</script>

<div class="flex flex-col gap-2" data-testid="device-signin">
  {#if phase === "choose"}
    {#each methods as method (method)}
      <Button type="button" variant="outline" class="w-full" onclick={() => start(method)}>
        {LABELS[method]}
      </Button>
    {/each}
  {:else if phase === "error"}
    <div
      class="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
      role="alert"
    >
      {message}
    </div>
    <Button type="button" variant="outline" class="w-full" onclick={() => start(selected)}>Get a new code</Button>
    <Button type="button" variant="ghost" class="w-full" onclick={cancel}>Cancel</Button>
  {:else if phase === "pairing" && pairing}
    <p class="text-sm">Confirm that the verification page shows this code:</p>
    <p class="text-center font-mono text-2xl tracking-widest" data-testid="device-user-code">{pairing.userCode}</p>
    <Button href={pairing.url} target="_blank" rel="noopener noreferrer" class="w-full">
      Open verification page
    </Button>
    <p class="text-muted-foreground text-xs" role="status">
      Waiting for approval. Keep this page open; the code expires at {new Date(pairing.expiresAt).toLocaleTimeString()}.
    </p>
    <Button type="button" variant="outline" class="w-full" onclick={() => start(selected)}>Get a new code</Button>
    <Button type="button" variant="ghost" class="w-full" onclick={cancel}>Cancel</Button>
  {:else if phase === "completing"}
    <p class="text-muted-foreground text-sm" role="status">Completing sign-in…</p>
  {:else}
    <p class="text-muted-foreground text-sm" role="status">Requesting a code…</p>
    <Button type="button" variant="ghost" class="w-full" onclick={cancel}>Cancel</Button>
  {/if}
</div>
