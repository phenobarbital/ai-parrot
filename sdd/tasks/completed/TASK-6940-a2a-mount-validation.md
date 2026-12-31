# TASK-6940: Validate A2A mounts before registration and bind dedicated listeners to the configured host

**Feature**: FEAT-1102 — A2A caller isolation and terminal task integrity
**Spec**: `sdd/specs/transport-lifecycle.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6938, TASK-6939
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2 (Integration mounts), manager half. `IntegrationBotManager._start_a2a_bot` mounts an agent
even when no security field is configured (`has_security` false → no middleware), excludes its paths from the
Navigator auth chain, publishes its card in the discovery registry and, for a dedicated port, binds
`0.0.0.0`. After TASK-6939 such a mount would answer 401 to everything; it must not be mounted at all. The
same applies to the A2A companion of an MSAgent bot.

**Private work.** This feature is under coordinated disclosure (advisory GHSA-chw9-6998-pjgr). Commit only in
this repository; never push to, or open a pull request on, any other remote.

---

## Scope

**Ladder**: R7 · reuses `_wire_a2a_security` (`packages/ai-parrot-integrations/src/parrot/integrations/manager.py:579`) · est. 45 LOC (module total, shared with TASK-6938)

- Add `IntegrationBotManager._validate_a2a_mount(config) -> None`, raising `ValueError` for absent, disabled or
  unusable authentication.
- `_start_a2a_bot`: validate BEFORE the directory route, base-path bookkeeping, auth exclusions, discovery
  entry or any listener. On `ValueError`: log a safe error and return; other integrations continue.
- `_start_a2a_bot`: always wire security (the validated config has it); bind a dedicated port to `config.host`.
- `_start_msagent_bot`: apply the same validation to the companion, independently of the primary bot.
- Tests.

**NOT in scope**: the `host` field itself (TASK-6938); the server guard (TASK-6939); `_wire_a2a_security`
internals beyond what validation needs; the example application in another repository.

---

## Files to Create / Modify

| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/integrations/manager.py` | MODIFY | `_validate_a2a_mount`, validated startup, host bind |
| `tests/integrations/test_a2a_startup.py` | MODIFY | Invalid mounts skipped; host bind |
| `tests/integrations/test_msagent_startup.py` | MODIFY | Companion validation |
| `tests/integrations/test_a2a_discovery.py` | MODIFY | No discovery entry for a skipped mount |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# already imported in manager.py: web (aiohttp, :19), A2AAgentConfig, MSAgentIntegrationConfig (:38), Any
from parrot.integrations.a2a.models import A2AAgentConfig                       # a2a/models.py:10
from parrot.integrations.msagentsdk.models import MSAgentIntegrationConfig      # msagentsdk/models.py:175
# lazily imported inside _wire_a2a_security: A2ASecurityMiddleware, SecurityPolicy, JWTAuthenticator,
# MTLSAuthenticator, InMemoryCredentialProvider  (parrot.a2a.security)
```

### Existing Signatures to Use

```python
# packages/ai-parrot-integrations/src/parrot/integrations/manager.py
def _wire_a2a_security(self, app: web.Application, config: Any, base_path: str) -> None:        # :579
#   reads jwt_secret, mtls_ca_cert, api_key, hmac_secret, basic_credentials, security_policy via getattr
#   builds SecurityPolicy(**(security_policy or {}))
async def _start_a2a_bot(self, name: str, config: A2AAgentConfig) -> None:                      # :724
#   order today: _get_agent → import A2AServer → broker → app = self.bot_manager.get_app()
#   → app.setdefault("a2a_discovery_registry", {}) → /a2a/directory route → base-path set
#   → AUTH_EXCLUDE_LIST_KEY exclusions → A2AServer(...) → has_security = bool(...)
#   → dedicated port: web.TCPSite(runner, "0.0.0.0", config.port)   |   shared app
#   → app["a2a_discovery_registry"][name] = card → self.a2a_bots[name] = a2a_server
async def _start_msagent_bot(self, name: str, config: MSAgentIntegrationConfig) -> None:        # :916
#   companion block (~:1000): companion_has_security = bool(config.jwt_secret or config.api_key)

# packages/ai-parrot-server/src/parrot/a2a/security.py:218
class SecurityPolicy(BaseModel):
    require_auth: bool = Field(True, ...)        # :225
    allowed_schemes: List[AuthScheme] = ...      # :226

# A2AAgentConfig (after TASK-6938): jwt_secret, api_key, mtls_ca_cert, hmac_secret, basic_credentials,
# security_policy, port, host. Secrets already include the environment fallback (__post_init__).
# MSAgentIntegrationConfig carries only jwt_secret and api_key of those.
```

### Does NOT Exist

- `IntegrationBotManager._validate_a2a_mount` — this task adds it.
- `A2AAgentConfig.has_security`, `A2AAgentConfig.is_secured()` — none; compute from the fields.
- `A2AServer.add_security` — none.
- A "development" or "anonymous" switch that allows an unauthenticated mount — none, and none is added
  (spec §2: "No anonymous execution mode").

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-integrations/src/parrot/integrations/manager.py", "action": "MODIFY"},
    {"path": "tests/integrations/test_a2a_startup.py", "action": "MODIFY"},
    {"path": "tests/integrations/test_msagent_startup.py", "action": "MODIFY"},
    {"path": "tests/integrations/test_a2a_discovery.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/manager.py#IntegrationBotManager",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py#A2AAgentConfig",
    "sym:packages/ai-parrot-server/src/parrot/a2a/security.py#SecurityPolicy"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Validation uses the EFFECTIVE config (after environment fallback), read with `getattr(config, name, None)`
  because the MSAgent config lacks most fields.
- A whitespace-only secret is empty. `basic_credentials` must be a non-empty mapping with non-empty passwords.
- `security_policy` with `require_auth` false is "disabled" → invalid. `allowed_schemes` containing `"none"` → invalid.
- Error messages name the agent and the reason category only. Never include a secret or its length.
- A skipped mount leaves no trace: no route, no auth-exclusion pattern, no base path reserved, no discovery
  entry, no listener, no `self.a2a_bots` entry.

---

## Implementation Blueprint

### Steps (in order)

1. Add `_validate_a2a_mount` directly above `_wire_a2a_security`.
2. In `_start_a2a_bot`, call it right after the `A2AServer` import guard and before `app = self.bot_manager.get_app()`
   side effects — because every later statement mutates shared app state.
3. Remove the `has_security` conditionals: security is always wired on a validated mount.
4. Replace the literal bind address with `config.host`.
5. In `_start_msagent_bot`, validate before the companion's exclusion patterns are appended.
6. Tests.

### `packages/ai-parrot-integrations/src/parrot/integrations/manager.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c '    def _wire_a2a_security(self, app: web.Application, config: Any, base_path: str) -> None:' <file>) — :579
# Insert directly ABOVE that line:
    def _validate_a2a_mount(self, config: A2AAgentConfig | MSAgentIntegrationConfig) -> None:
        """Raise ``ValueError`` before registration for absent, disabled or unusable authentication.

        Args:
            config: The effective A2A or MSAgent integration config (after environment fallback).

        Raises:
            ValueError: With a safe reason; never contains credential material.
        """

        def _usable(value: Any) -> bool:
            return isinstance(value, str) and bool(value.strip())

        basic = getattr(config, "basic_credentials", None)
        has_credential = any(
            (
                _usable(getattr(config, "jwt_secret", None)),
                _usable(getattr(config, "api_key", None)),
                _usable(getattr(config, "mtls_ca_cert", None)),
                _usable(getattr(config, "hmac_secret", None)),
                isinstance(basic, dict) and bool(basic) and all(_usable(k) and _usable(v) for k, v in basic.items()),
            )
        )
        if not has_credential:
            raise ValueError("no usable authentication is configured")
        policy = getattr(config, "security_policy", None) or {}
        if policy.get("require_auth", True) is not True:
            raise ValueError("authentication is disabled by security_policy")
        # FILL IN: reject `allowed_schemes` that contains "none" (string or AuthScheme.NONE) or that names no
        # scheme for which a credential above is configured — bounded by "Reject ... unsupported provider settings".
        # FILL IN: for a dedicated listener (getattr(config, "port", None)) whose host is not loopback, nothing
        # more is needed here: a usable credential is already required — add a one-line comment saying so (AC4).
```

```python
# In _start_a2a_bot (occurrences: 1 for the def line, :724) — insert AFTER the `except ImportError:` block that
# guards `from parrot.a2a.server import A2AServer`, BEFORE the "Build credential broker" comment:
        try:
            self._validate_a2a_mount(config)
        except ValueError as exc:
            self.logger.error("A2A bot '%s' not mounted: %s", name, exc)
            return

# Replace `site = web.TCPSite(runner, "0.0.0.0", config.port)` (occurrences: 1) with:
                site = web.TCPSite(runner, config.host, config.port)

# Delete the `has_security = bool(...)` statement and both `if has_security:` lines, keeping their bodies
# (un-indented one level): `self._wire_a2a_security(target_app, config, base_path)` always runs.
```

```python
# In _start_msagent_bot — the companion block. Anchor (occurrences: 1):
#   `            companion_has_security = bool(config.jwt_secret or config.api_key)`
# FILL IN: move validation to the START of the companion block, before `exclude_list` patterns for
# `companion_path` are appended: call self._validate_a2a_mount(config); on ValueError log
# "A2A companion for '%s' not mounted: %s" and skip ONLY the companion (the primary MSAgent bot keeps
# starting) — bounded by AC5. Then drop `companion_has_security` and always call
# self._wire_a2a_security(app, config, companion_path). Read lines ~960-1030 first to find the block start.
```

**Why this shape**: one predicate for both entry points; failing before any side effect is what makes "no
partial registration" true.

### Tests (MODIFY)

```python
# tests/integrations/test_a2a_startup.py — anchor `class TestA2ABotSecurity:` (occurrences: 1, :127).
# Append a new class; reuse the file's existing manager/app fixtures (read them first).
class TestA2AMountValidation:
    """TASK-6940 — AC4/AC5."""

    @pytest.mark.parametrize("fields", [
        {},                                              # absent
        {"api_key": "   "},                              # empty secret
        {"api_key": "k", "security_policy": {"require_auth": False}},   # disabled
        {"basic_credentials": {"user": ""}},             # unusable
    ])
    async def test_mount_requires_usable_auth(self, fields) -> None:
        # FILL IN: start the bot with these config fields; assert name not in manager.a2a_bots, no route under
        # the base path, AUTH_EXCLUDE_LIST_KEY unchanged, discovery registry has no entry, "a2a_base_paths"
        # does not contain the path — bounded by AC5.
        ...

    async def test_env_fallback_counts_as_configured(self, monkeypatch) -> None:
        # FILL IN: secret supplied only through the {NAME}_API_KEY fallback → mounted.
        ...

    async def test_dedicated_port_binds_configured_host(self) -> None:
        # FILL IN: patch web.TCPSite, start with port set and default host → called with "127.0.0.1";
        # with host="0.0.0.0" → called with "0.0.0.0" — bounded by AC4.
        ...

    async def test_unrelated_bot_still_starts(self) -> None:
        # FILL IN: one invalid and one valid A2A config → only the valid one is in manager.a2a_bots.
        ...
```

`tests/integrations/test_msagent_startup.py` (anchor `class TestMSAgentBotA2ACompanion:`, occurrences 1, :189):
add a test that a companion without `jwt_secret`/`api_key` is skipped while the primary bot starts, and one
that an `api_key`-only companion is mounted with security wired.
`tests/integrations/test_a2a_discovery.py` (anchor `class TestDiscoveryRegistryInitialization:`, occurrences
1, :32): add a test that a skipped mount has no directory entry, and migrate existing tests in the three files
that start an A2A bot without credentials to pass a runtime-generated `api_key`.

### FILL IN checklist

- [ ] `allowed_schemes` rule and the dedicated-listener comment in `_validate_a2a_mount`.
- [ ] Companion block rewrite in `_start_msagent_bot`.
- [ ] Four test bodies plus the MSAgent and discovery tests.
- [ ] Existing tests in the three files migrated to configured credentials.

---

## Acceptance Criteria

Covers: AC4, AC5, AC18

- [ ] A mount with absent, empty, disabled or unusable authentication registers no route, exclusion,
      discovery entry or listener; other integrations still start.
- [ ] The A2A companion of an MSAgent bot follows the same rule without stopping the primary bot.
- [ ] A dedicated listener binds `config.host` (loopback by default).
- [ ] No public symbol, file or dependency beyond the spec is added.

## Validation Commands

- `pytest tests/integrations/test_a2a_startup.py -q`
- `pytest tests/integrations/test_msagent_startup.py -q`
- `pytest tests/integrations/test_a2a_discovery.py -q`

Run with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src:packages/ai-parrot-server/src`.

---

## Test Specification

See the blueprint. Credentials are generated at runtime (`secrets.token_urlsafe`); no real listener is bound
(`web.TCPSite` is patched).

---

## Agent Instructions

1. Read this file and spec §2 Integration Points and §3 Module 2.
2. Verify the Codebase Contract; TASK-6938 (`A2AAgentConfig.host`) and TASK-6939 must be merged.
3. Implement exactly the four files above.
4. Run every Validation Command.
5. Commit only these files: `feat(transport-lifecycle): TASK-6940 — validate A2A mounts before registration`.
6. Do not push to any remote other than this repository's `origin`.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-31
**Notes**: Invalid mounts register nothing; companion is skipped alone; dedicated listeners bind `config.host`.
46 tests in the three integration files pass.
Reuse Assessment | mount validation | SecurityPolicy, _wire_a2a_security | shared app state, companion
Decision | R7 | no validator existed | new private predicate
Close | omitted: none | unverified: real TLS/mTLS listener | residual: mTLS on the shared app is accepted on config
alone, whether the host serves TLS with client certificates is not checked.

**Deviations from spec**: stricter than the task blueprint, following spec §3 Module 2 ("verify the configured
provider can actually resolve its principal"): basic-only mounts are rejected (basic credentials are never
registered with the provider), HMAC/mTLS require the policy to allow their scheme, mTLS is rejected for a
dedicated port (plain TCP), and any set-but-blank secret rejects the mount. One existing scoping test now calls the
second agent with its own API key; one test asserting an open mount was removed.
