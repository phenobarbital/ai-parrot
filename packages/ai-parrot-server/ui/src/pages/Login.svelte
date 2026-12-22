<!--
  Login page (TASK-2528) — route /login.

  Structurally adapted from navigator-frontend-next's
  src/lib/navauth/components/LoginForm.svelte + src/routes/login/+page.svelte
  (username/password/showPassword/loading/error $state shape) — rewritten
  against our own vendored shadcn primitives (Button/Card/Input/Label)
  instead of the source's DaisyUI classes, since DaisyUI was not vendored
  by TASK-2525.
-->
<script module lang="ts">
  import type { AuthMethod, ResolvedAuthConfig } from "$lib/auth-sdk/types";

  /** The verification context of the approval tab: a public user code and, optionally, a provider. */
  export interface DeviceApproval {
    userCode: string;
    provider: "azure" | "adfs" | null;
  }

  const USER_CODE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,30}[A-Za-z0-9])?$/;

  /**
   * Parse a single public user code and optional enabled provider. Duplicates and invalid values are
   * refused; every other parameter is ignored, so the query can never choose a destination.
   */
  export function parseDeviceApproval(search: string, methods: AuthMethod[]): DeviceApproval | null {
    const params = new URLSearchParams(search);
    const codes = params.getAll("user_code");
    const providers = params.getAll("provider");
    if (codes.length !== 1 || providers.length > 1 || !USER_CODE.test(codes[0])) return null;
    if (providers.length === 0) return { userCode: codes[0], provider: null };
    const provider = providers[0];
    if ((provider !== "azure" && provider !== "adfs") || !methods.includes(provider)) return null;
    return { userCode: codes[0], provider };
  }

  /** Fixed auth-origin continuation; upstream session and consent remain authoritative. */
  export function approvalUrl(config: ResolvedAuthConfig, approval: DeviceApproval): URL {
    if (approval.provider) {
      const url = new URL(`${config.authBase}/oauth2/login`);
      url.searchParams.set("provider", approval.provider);
      url.searchParams.set("device_user_code", approval.userCode);
      return url;
    }
    const url = new URL(`${config.authBase}/oauth2/device`);
    url.searchParams.set("user_code", approval.userCode);
    return url;
  }
</script>

<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import axios from "axios";

  import { config } from "$lib/config";
  import { fetchPublicAuthConfig, resolveAuthConfig } from "$lib/auth-sdk/config";
  import type { DeviceTokens } from "$lib/auth-sdk/device-client";
  import type { DeviceController } from "$lib/auth-sdk/device-provider";
  import DeviceSignIn from "$lib/components/auth/DeviceSignIn.svelte";
  import ProviderButtons, { type AuthMethodInfo } from "$lib/components/ProviderButtons.svelte";
  import MfaStep from "$lib/components/auth/MfaStep.svelte";
  import PasskeySignIn from "$lib/components/auth/PasskeySignIn.svelte";
  import { refusalText } from "$lib/auth-sdk/password-provider";
  import type { MfaChallenge } from "$lib/auth-sdk/types";
  import { isInAppPath, router } from "$lib/router.svelte";
  import { authStore } from "$lib/stores/auth.svelte";
  import { Button } from "$lib/ui/internal/shadcn/ui/button/index.js";
  import { Card, CardContent, CardHeader, CardTitle } from "$lib/ui/internal/shadcn/ui/card/index.js";
  import { Input } from "$lib/ui/internal/shadcn/ui/input/index.js";
  import { Label } from "$lib/ui/internal/shadcn/ui/label/index.js";

  interface Props {
    /** Full-page navigation to the upstream approval page. */
    redirect?: (url: string) => void;
  }

  let { redirect = (url: string) => window.location.assign(url) }: Props = $props();

  // Captured once: a `user_code` makes this the approval tab, which never starts another pairing.
  const search = window.location.search;
  const verifying = new URLSearchParams(search).has("user_code");
  const awaitsProvider = new URLSearchParams(search).has("provider");
  const apiBase = new URL(config.apiBaseUrl || "/", window.location.origin).href;
  const discovery = new AbortController();

  /** Resolved without discovery, so a fast sign-in can continue the approval; null on an insecure base. */
  function resolveLocal(): ResolvedAuthConfig | null {
    try {
      return resolveAuthConfig({ apiBase });
    } catch {
      return null;
    }
  }

  const localConfig = resolveLocal();
  let deviceConfig = $state<ResolvedAuthConfig | null>(null);
  /** Advertised by the server; `deviceConfig.methods` only covers the standalone client. */
  let offered = $state<AuthMethod[]>([]);
  let configSettled = $state(false);
  const approval = $derived(
    verifying && localConfig ? parseDeviceApproval(search, offered) : null,
  );
  const checkingLink = $derived(verifying && awaitsProvider && !configSettled);
  const invalidLink = $derived(verifying && !checkingLink && !approval);
  const approvalHref = $derived(approval && localConfig ? approvalUrl(localConfig, approval).toString() : "");

  async function loadDeviceConfig(): Promise<void> {
    if (localConfig) {
      const defaults = await fetchPublicAuthConfig(apiBase, discovery.signal);
      if (defaults) {
        try {
          deviceConfig = resolveAuthConfig({ apiBase }, defaults);
          offered = defaults.methods;
        } catch {
          deviceConfig = null;
        }
      }
    }
    configSettled = true;
  }

  /** Where a successful local sign-in goes: the upstream approval page, or the regular next path. */
  function completeLogin(): void {
    if (approvalHref) redirect(approvalHref);
    else router.navigate(nextTarget(), { replace: true });
  }

  async function handleDeviceSuccess(tokens: DeviceTokens, controller: DeviceController): Promise<void> {
    const trusted = deviceConfig;
    if (!trusted?.nativeDevice) throw new Error("unknown");
    const result = await authStore.adoptDeviceSession(tokens, controller, trusted, trusted.nativeDevice);
    if (!result.success) throw new Error(("error" in result && result.error) || "unknown");
    router.navigate(nextTarget(), { replace: true });
  }

  onDestroy(() => discovery.abort());

  let username = $state("");
  let password = $state("");
  let showPassword = $state(false);
  let loading = $state(false);
  let error = $state("");
  let challenge = $state<MfaChallenge | null>(null);
  let methods = $state<Record<string, AuthMethodInfo> | null>(null);
  // Gated: "webauthn" autofill token is only emitted once passkeys are confirmed
  // available, so the markup is unchanged when PasskeyAuth is disabled (AC01).
  let passkeyAvailable = $state(false);

  function nextTarget(): string {
    const params = new URLSearchParams(window.location.search);
    const next = params.get("next");
    return next && isInAppPath(next) && !next.startsWith(config.loginPath)
      ? next
      : config.homePath;
  }

  onMount(async () => {
    void loadDeviceConfig();
    // Discovery failure must never block the BasicAuth form — swallow and
    // just render the form alone.
    //
    // Deliberately bypasses `apiClient` (which carries the shared 401
    // interceptor): `/api/v1/auth/methods` is NOT in navigator-auth's
    // default exclude list (only /static/, /api/v1/login, /api/v1/logout,
    // /api/v1/forgot-password, /api/v1/reset-password are), so an
    // unauthenticated visitor landing on this page always gets a 401 here.
    // Routing that through `apiClient` would trigger
    // `AuthStore.handle401()`, which reads the CURRENT path (this login
    // page, including its own `?next=<intended>` query) and re-wraps it
    // into a fresh `?next=`, corrupting/losing the original redirect
    // target before the user ever submits the form. A bare axios call has
    // no interceptor to trip, so a 401 here just falls through to the
    // catch below like any other discovery failure.
    try {
      const { data } = await axios.get(`${config.apiBaseUrl}${config.authMethodsUrl}`, {
        withCredentials: config.apiWithCredentials,
      });
      methods = data;
    } catch {
      methods = null;
    }
  });

  async function handleSubmit(event: Event) {
    event.preventDefault();
    error = "";
    challenge = null;
    loading = true;

    const result = await authStore.login(username, password);
    password = "";
    loading = false;

    if (result.success) {
      completeLogin();
    } else if (result.mfa) {
      challenge = result.mfa;
    } else {
      error = refusalText(result.error || "Login failed");
    }
  }

  function clearMfa(): void {
    authStore.cancelMfa();
    const expired = challenge !== null && Date.now() >= challenge.expiresAt;
    challenge = null;
    error = expired ? refusalText("challenge_expired") : "";
    loading = false;
  }

  async function handleMfaVerify(provider: string, code: string): Promise<void> {
    const active = challenge;
    if (!active) return;
    error = "";
    loading = true;
    const result = await authStore.completeMfa(active, provider, code);

    if (challenge?.challenge !== active.challenge) return;
    if (challenge !== active) return;
    loading = false;
    if (result.success) {
      challenge = null;
      completeLogin();
    } else if (result.mfa) {
      challenge = { ...result.mfa, expiresAt: active.expiresAt };
    } else if (result.error === "challenge_expired") {
      clearMfa();
      error = refusalText(result.error);
    } else {
      error = refusalText(result.error || "MFA verification failed");
    }
  }

  async function handleMfaResend(): Promise<void> {
    const active = challenge;
    if (!active) return;
    error = "";
    loading = true;
    const result = await authStore.resendMfa(active);

    if (challenge?.challenge !== active.challenge) return;
    if (challenge !== active) return;
    loading = false;
    if (result.success) {
      challenge = null;
      completeLogin();
    } else if (result.mfa) {
      challenge = { ...result.mfa, expiresAt: active.expiresAt };
    } else if (result.error === "challenge_expired") {
      clearMfa();
      error = refusalText(result.error);
    } else {
      error = refusalText(result.error || "MFA resend failed");
    }
  }
</script>

<main class="bg-background text-foreground flex min-h-screen items-center justify-center p-4">
  <Card class="w-full max-w-sm">
    <CardHeader>
      <CardTitle class="text-xl">Sign in to AI-Parrot</CardTitle>
    </CardHeader>
    <CardContent class="flex flex-col gap-4">
      {#if error && !challenge}
        <div
          class="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
          role="alert"
        >
          {error}
        </div>
      {/if}

      {#if invalidLink}
        <div
          class="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
          role="alert"
        >
          This verification link is not valid. Start again from the device you are signing in.
        </div>
      {:else if approval}
        <p class="text-sm">Approve a device sign-in only if this code matches the one on your device:</p>
        <p class="text-center font-mono text-2xl tracking-widest" data-testid="approval-code">{approval.userCode}</p>
      {/if}

      {#if checkingLink}
        <p class="text-muted-foreground text-sm" role="status">Checking sign-in options…</p>
      {:else if approval?.provider}
        <Button href={approvalHref} rel="noreferrer" class="w-full">
          Continue with {approval.provider === "azure" ? "Microsoft Azure" : "ADFS"}
        </Button>
      {:else if challenge}
        <MfaStep
          {challenge}
          busy={loading}
          {error}
          onVerify={handleMfaVerify}
          onResend={handleMfaResend}
          onCancel={clearMfa}
        />
      {:else}
      <form class="flex flex-col gap-4" onsubmit={handleSubmit}>
        <div class="flex flex-col gap-1.5">
          <Label for="username">Username</Label>
          <Input
            id="username"
            type="text"
            bind:value={username}
            disabled={loading}
            required
            autocomplete={passkeyAvailable ? "username webauthn" : "username"}
          />
        </div>

        <div class="flex flex-col gap-1.5">
          <Label for="password">Password</Label>
          <div class="relative">
            <Input
              id="password"
              type={showPassword ? "text" : "password"}
              bind:value={password}
              disabled={loading}
              required
              autocomplete="current-password"
              class="pr-16"
            />
            <button
              type="button"
              class="text-muted-foreground hover:text-foreground absolute top-1/2 right-2 -translate-y-1/2 text-xs"
              onclick={() => (showPassword = !showPassword)}
              tabindex="-1"
              aria-label={showPassword ? "Hide password" : "Show password"}
            >
              {showPassword ? "Hide" : "Show"}
            </button>
          </div>
        </div>

        <Button type="submit" disabled={loading} class="w-full">
          {loading ? "Signing in…" : "Sign In"}
        </Button>
      </form>

      <PasskeySignIn
        {username}
        disabled={loading}
        onAvailable={() => (passkeyAvailable = true)}
        onSuccess={completeLogin}
      />

      <ProviderButtons {methods} verification={verifying && !invalidLink} />

      {#if approval}
        <Button variant="ghost" href={approvalHref} rel="noreferrer" class="w-full">
          Use another sign-in method
        </Button>
      {:else if !verifying && deviceConfig?.nativeDevice}
        <DeviceSignIn
          config={deviceConfig}
          profile={deviceConfig.nativeDevice}
          {offered}
          onSuccess={handleDeviceSuccess}
          onCancel={() => (error = "")}
        />
      {/if}
      {/if}
    </CardContent>
  </Card>
</main>
