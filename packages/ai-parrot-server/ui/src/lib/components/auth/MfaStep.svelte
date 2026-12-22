<script lang="ts">
  import { tick, untrack } from "svelte";

  import type { MfaChallenge } from "$lib/auth-sdk/types";
  import { Button } from "$lib/ui/internal/shadcn/ui/button/index.js";
  import { Input } from "$lib/ui/internal/shadcn/ui/input/index.js";
  import { Label } from "$lib/ui/internal/shadcn/ui/label/index.js";

  interface Props {
    challenge: MfaChallenge;
    busy: boolean;
    error: string;
    onVerify: (provider: string, code: string) => void;
    onResend: () => void;
    onCancel: () => void;
  }

  const MFA_PROVIDERS = ["totp", "email", "backup"] as const;
  type MfaProvider = (typeof MFA_PROVIDERS)[number];

  const PROVIDER_LABELS: Record<MfaProvider, string> = {
    totp: "Authenticator app",
    email: "Email",
    backup: "Backup code",
  };

  const CODE_LABELS: Record<MfaProvider, string> = {
    totp: "Authenticator code",
    email: "Email code",
    backup: "Backup code",
  };

  let { challenge, busy, error, onVerify, onResend, onCancel }: Props = $props();
  let provider = $state<MfaProvider>("totp");
  let code = $state("");
  let validation = $state("");
  let expired = $state(false);
  let codeInput = $state<HTMLInputElement | null>(null);

  const offered = $derived(
    MFA_PROVIDERS.filter((candidate) => challenge.providers.includes(candidate)),
  );

  function chooseInitialProvider(): MfaProvider {
    if (challenge.preferred && offered.includes(challenge.preferred as MfaProvider)) {
      return challenge.preferred as MfaProvider;
    }
    if (offered.includes("totp")) return "totp";
    if (offered.includes("email")) return "email";
    return offered[0] ?? "totp";
  }

  function focusCode(): void {
    void tick().then(() => codeInput?.focus());
  }

  function expire(): void {
    if (expired) return;
    expired = true;
    code = "";
    validation = "The verification challenge has expired.";
    onCancel();
  }

  function selectProvider(selected: MfaProvider): void {
    provider = selected;
    code = "";
    validation = "";
    focusCode();
  }

  function submit(event: SubmitEvent): void {
    event.preventDefault();
    if (Date.now() >= challenge.expiresAt) {
      expire();
      return;
    }
    const submitted = code.trim();
    if (!submitted) {
      validation = "Enter the code.";
      focusCode();
      return;
    }
    validation = "";
    code = "";
    onVerify(provider, submitted);
  }

  function cancel(): void {
    code = "";
    validation = "";
    onCancel();
  }

  function resend(): void {
    code = "";
    validation = "";
    onResend();
  }

  // A resend replaces the object but keeps the challenge: the chosen factor must survive it.
  const challengeId = $derived(challenge.challenge);

  $effect(() => {
    challengeId;
    untrack(resetStep);
  });

  function resetStep(): void {
    provider = chooseInitialProvider();
    code = "";
    validation = "";
    expired = Date.now() >= challenge.expiresAt;
    if (expired) {
      onCancel();
    } else {
      focusCode();
    }
  }

  $effect(() => {
    const remaining = challenge.expiresAt - Date.now();
    if (remaining <= 0) {
      expire();
      return;
    }
    const timer = window.setTimeout(expire, remaining);
    return () => window.clearTimeout(timer);
  });
</script>

<section class="flex flex-col gap-4" aria-labelledby="mfa-title">
  <div class="flex flex-col gap-1">
    <h2 id="mfa-title" class="text-lg font-semibold">Two-step verification</h2>
    <p class="text-muted-foreground text-sm">Use one of the verification methods offered for this sign-in.</p>
  </div>

  {#if error || validation}
    <div
      class="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
      role="alert"
    >
      {error || validation}
    </div>
  {/if}

  {#if offered.length === 0}
    <div
      class="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
      role="alert"
    >
      Two-step verification is not available now. Try again later.
    </div>
    <Button type="button" variant="outline" onclick={cancel}>Back to sign in</Button>
  {:else}
    <form class="flex flex-col gap-4" onsubmit={submit}>
      {#if offered.length > 1}
        <fieldset class="flex flex-col gap-2" disabled={busy || expired}>
          <legend class="text-sm font-medium">Verification method</legend>
          <div class="flex flex-wrap gap-2">
            {#each offered as factor (factor)}
              <Button
                type="button"
                variant={provider === factor ? "default" : "outline"}
                aria-pressed={provider === factor}
                onclick={() => selectProvider(factor)}
              >
                {PROVIDER_LABELS[factor]}
              </Button>
            {/each}
          </div>
        </fieldset>
      {/if}

      <div class="flex flex-col gap-1.5">
        <Label for="mfa-code">{CODE_LABELS[provider]}</Label>
        <Input
          id="mfa-code"
          bind:ref={codeInput}
          bind:value={code}
          type="text"
          inputmode={provider === "backup" ? "text" : "numeric"}
          autocomplete={provider === "backup" ? "off" : "one-time-code"}
          disabled={busy || expired}
          aria-invalid={Boolean(error || validation)}
          required
        />
      </div>

      <Button type="submit" disabled={busy || expired} class="w-full">
        {busy ? "Verifying…" : "Verify"}
      </Button>

      <div class="flex flex-wrap justify-between gap-2">
        {#if provider === "email"}
          <Button type="button" variant="link" disabled={busy || expired} onclick={resend}>
            Send a new code
          </Button>
        {/if}
        <Button type="button" variant="link" onclick={cancel}>Cancel</Button>
      </div>
    </form>
  {/if}
</section>
