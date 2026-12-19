# TASK-6601: Nova model smoke probe: default_smoke wired as the engine default

**Feature**: FEAT-1050 — sdd-coder engine tech debt 2
**Spec**: `sdd/specs/sdd-coder-engine-tech-debt-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6599, TASK-6600
**Assigned-to**: unassigned
**Discovered-from**: `issue:506c047f5955`

---

## Context

Spec §1 G, §2 M8. `RosterProbe._probe_one` (roster.py:77) checks only the key and CLI rules for a nova seat, and the
engine builds its default probe without a smoke function (engine.py:609). A model id the endpoint does not serve (HTTP 404
on every dispatch in the FEAT-987 run) is still planned onto. The `SmokeFn` path exists; nothing implements it.

---

## Scope

**Ladder**: R7 · reuses the `SmokeFn` path of `RosterProbe` (roster.py:20, :124-255) and
`NovaCodeDispatcher._resolve_bedrock_api_key` / `_resolve_base_url` (dispatchers/nova.py:153, :185) · est. 45 LOC + tests

- `roster.py`: add `async def default_smoke(seat: RosterSeat, model: str) -> bool` (matches `SmokeFn`), `_LOGGER`,
  `_SMOKE_HTTP_TIMEOUT_S = 4.0` and `_UNKNOWN_MODEL_MARKERS`. Non-nova backend → `True`, no I/O. Nova → lazy imports,
  key and base URL from the dispatcher's own resolvers, one bounded `POST {base}/chat/completions` with `max_tokens: 1`.
- Mapping: 2xx → `True`; 401/403/404 → `False`; 400 whose body names the model as unknown/unsupported → `False`; key or
  base URL not resolvable → `False` (no request); 429, 5xx, other statuses, timeout, transport error → `True` + warning.
- `engine.py`: default probe `RosterProbe(smoke=default_smoke, smoke_timeout_s=roster.smoke_timeout_s)`. `test_roster.py`: §4 M8 tests, no network.

**NOT in scope**: the installer's probe (`installer.py:2008` keeps `smoke=None`); the nova probe key mismatch
(`issue:687f186ac426`); smoke for other backends; changing `RosterProbe`; exporting `default_smoke` from `__init__.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | `default_smoke` + its constants |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | default probe uses `default_smoke` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` | MODIFY | `default_smoke` tests + engine default-probe test |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified in a clone of `origin/dev` @ `623f007075` (no diff to `32640939fa` under `flows/dev_loop/`,
> `sdd/installer.py` and the sdd_coder tests). Use these exact names.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
import aiohttp  # LAZY inside default_smoke (dev_loop pattern: nodes/feature_handoff.py:426, replication.py:321)
from parrot.flows.dev_loop.dispatchers.nova import NovaCodeDispatcher  # nova.py:71 — LAZY inside default_smoke
from parrot.flows.dev_loop.models.nova import bare_model_id  # models/nova.py:82 — LAZY inside default_smoke
from parrot import conf  # tests: nova.py:39 reads conf.AWS_NOVA_API_KEY / conf.DEV_LOOP_NOVA_MANTLE_BASE_URL here
from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine  # tests
```

### Existing Signatures to Use
```python
SmokeFn = Callable[[RosterSeat, str], Awaitable[bool]]  # sdd_coder/roster.py:20
_CLI_RULES: Dict[str, str] = {"codex": "codex", "google_coding": "agy"}  # :26
class RosterProbe:  # :29 ; __init__(*, config_getter, which, smoke: Optional[SmokeFn] = None, smoke_timeout_s: int = 60)
    async def _probe_one(self, seat: RosterSeat, excluded: Set[ModelKey]) -> SeatProbeResult  # :77
    # :41 stores self._smoke / self._smoke_timeout_s; native seats return before any smoke (:78-87); agy lazy import :107
    # :165 ok = await asyncio.wait_for(self._smoke(seat, seat.model), timeout=self._smoke_timeout_s) (fallback: :224)
    # raise -> unavailable, reason f"{ExcClass}: {detail}"; False -> f"smoke call rejected model {seat.model!r}" (:198)
class RosterConfig(BaseModel):  # models.py:351 ; smoke_timeout_s: int = Field(default=60, ge=5, le=300)  # :356
# sdd_coder/engine.py — roster import block opens at :140 ("    RosterProbe," :142, "    available_seats," :143)
self.roster, self._probe = roster, probe or RosterProbe(smoke_timeout_s=roster.smoke_timeout_s)  # :609 (__init__)
# dispatchers/nova.py — both @staticmethod, both raise DispatchExecutionError when unresolvable
def _resolve_bedrock_api_key() -> str  # :153 ; reads conf.AWS_NOVA_API_KEY (:160)
def _resolve_base_url(model: Optional[str]) -> str  # :185 ; RUNTIME_OPENAI_MODELS -> bedrock-runtime URL, else
    # _resolve_mantle_base_url() (:170: DEV_LOOP_NOVA_MANTLE_BASE_URL, else DEV_LOOP_NOVA_MANTLE_REGION)
# Dispatch request: BedrockMantleClient (OpenAI SDK, openai_base.py:214) -> POST {base}/chat/completions,
# "Authorization: Bearer <key>", "model" = the seat's model id unchanged (agent_builder.py:288-291, llm.py:1099).
# sdd/installer.py:2008  results = asyncio.run(RosterProbe(smoke=None).probe(roster))  — stays as is
```

### Does NOT Exist
- ~~`default_smoke`, `_LOGGER`, `_SMOKE_HTTP_TIMEOUT_S`, `_UNKNOWN_MODEL_MARKERS` in roster.py~~ — added by this task (no
  `SmokeFn` implementation exists under `packages/*/src` today)
- No public `NovaCodeDispatcher.resolve_api_key` / `resolve_base_url` (use the underscored staticmethods); no timeout argument on `SmokeFn`.
- No `import aiohttp` in roster.py; `parrot.clients.amazon.nova.mantle` ships in `ai-parrot-client-amazon` — never import it here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py", "action": "MODIFY"}
  ],
  "contract_symbols": ["sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.__init__"]
}
```

---

## Implementation Notes

- **Why 4.0 s**: `RosterProbe` wraps each smoke call in `asyncio.wait_for(..., smoke_timeout_s)` (roster.py:165); its
  timeout makes the seat unavailable, and `smoke_timeout_s` is at least 5 (models.py:356). Below that bound a hung
  endpoint ends in default_smoke's own timeout (→ `True`, transient), never in the probe's.
- Never catch `asyncio.CancelledError` (the probe's wait_for cancels the coroutine). Never log the key. Unresolvable key
  or base URL → `False` (spec), never a raise: the reason is then the generic "smoke call rejected model ..."
  (roster.py:198) and the cause is in the warning log. A status the spec does not list keeps the seat.
- A 400 body may name the profile id (`us.moonshotai.kimi-k3`) or the bare id: match both. No temperature (`FIXED_TEMPERATURE_MODELS`).
- Existing tests: every `SddCoderEngine(...)` built without `probe=` has only native seats (test_procedure_cli.py:365,
  :424; test_coder_evidence.py:138). Toolkit tests with a nova seat never probe through the default engine (they list
  tools, swap `_engine`, or patch `plan` / `RosterProbe.probe`). If one does, pass `probe=noop_probe` (conftest.py:210).

---

## Implementation Blueprint

### Steps (in order)
1. Add `default_smoke` to roster.py — *why*: the missing `SmokeFn`, with the dispatcher's key, URL and model id.
2. Wire it as the engine default — *why*: `open` and `begin_execution` probe via `self._probe` (engine.py:800, :952, :1060).
3. Add the tests, run the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_CLI_RULES: Dict\[str, str\] = {"codex": "codex", "google_coding": "agy"}' roster.py) — :26
# AFTER it, before "class RosterProbe:" (:29), two blank lines around the block. TASK-6600 does not touch these lines.
_LOGGER = logging.getLogger(__name__)
_SMOKE_HTTP_TIMEOUT_S = 4.0
"""Bound of the nova smoke POST (FEAT-1050 M8); below RosterConfig.smoke_timeout_s's minimum (5 s)."""
_UNKNOWN_MODEL_MARKERS: tuple[str, ...] = (
    "isn't supported", "not supported", "unsupported", "does not exist", "not found", "unknown model", "invalid model",
)


async def default_smoke(seat: RosterSeat, model: str) -> bool:
    """Engine default ``SmokeFn`` (FEAT-1050 M8): does the seat's endpoint serve *model*?"""
    # FILL IN: Google-style docstring (Args, Returns, the status mapping) — bounded by AC-3
    if (seat.backend or "") != "nova":
        return True
    import aiohttp  # noqa: PLC0415 — lazy, like the dev_loop HTTP nodes

    from parrot.flows.dev_loop.dispatchers.nova import NovaCodeDispatcher  # noqa: PLC0415 — like agy in _probe_one
    from parrot.flows.dev_loop.models.nova import bare_model_id  # noqa: PLC0415

    try:
        api_key = NovaCodeDispatcher._resolve_bedrock_api_key()
        base_url = NovaCodeDispatcher._resolve_base_url(model)
    except Exception as exc:  # noqa: BLE001 — an unresolvable key or endpoint makes the seat unusable
        _LOGGER.warning("nova smoke: cannot resolve the endpoint for %r: %s", model, exc)
        return False
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_SMOKE_HTTP_TIMEOUT_S)) as session:
            async with session.post(url, json=payload, headers=headers) as resp:
                status = resp.status
                body = (await resp.text(errors="replace"))[:4000] if status == 400 else ""
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
        _LOGGER.warning("nova smoke: %s for %r failed (%s); transient, seat kept", url, model, type(exc).__name__)
        return True
    if 200 <= status < 300:
        return True
    text = body.lower()
    names_model = model.lower() in text or bare_model_id(model).lower() in text
    if status in (401, 403, 404) or (status == 400 and names_model and any(m in text for m in _UNKNOWN_MODEL_MARKERS)):
        _LOGGER.warning("nova smoke: %s answered HTTP %s for %r; seat unavailable", url, status, model)
        return False
    _LOGGER.warning("nova smoke: %s answered HTTP %s for %r; transient, seat kept", url, status, model)
    return True
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    available_seats,' engine.py) — :143, in the roster import block (:140); AFTER it:
    default_smoke,

# occurrences: 1 (verified: grep -c 'probe or RosterProbe(smoke_timeout_s=roster.smoke_timeout_s)' engine.py) — :609 on dev,
# shifted by earlier tasks' __init__ additions (find it by the anchor). REPLACES that line:
        self.roster = roster
        self._probe = probe or RosterProbe(smoke=default_smoke, smoke_timeout_s=roster.smoke_timeout_s)
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -c '^import itertools$' / '^import yaml$' test_roster.py) — :1 / :4 ; BEFORE :1 "import asyncio",
# BEFORE :4 "import aiohttp"
# occurrences: 1 (verified: grep -c 'from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey' test_roster.py) — :17
# AFTER it (never on :9, which TASK-6600 rewrites):
from parrot import conf
from parrot.flows.dev_loop.sdd_coder.roster import default_smoke

# APPEND at the end of the file (TASK-6600 adds its tests near :124, not here): these helpers, then the tests.
_NOVA_MODEL = "qwen.qwen3-coder-next"


class _FakeHttp:  # in-process stand-in for aiohttp.ClientSession and its response: no socket is ever opened
    def __init__(self, status: int, body: str, exc, posts: list) -> None:
        self.status, self._body, self._exc, self._posts = status, body, exc, posts

    async def __aenter__(self) -> "_FakeHttp":
        return self

    async def __aexit__(self, *exc_info) -> bool:
        return False

    def post(self, url, json=None, headers=None) -> "_FakeHttp":
        self._posts.append({"url": url, "json": json, "headers": headers})
        if self._exc is not None:
            raise self._exc
        return self

    async def text(self, encoding=None, errors="strict") -> str:
        return self._body


def _stub_http(monkeypatch, *, status: int = 200, body: str = "{}", exc=None) -> list:
    """Replace aiohttp.ClientSession with _FakeHttp; return the recorded posts."""
    posts: list = []
    monkeypatch.setattr(aiohttp, "ClientSession", lambda *args, **kwargs: _FakeHttp(status, body, exc, posts))
    return posts


@pytest.fixture
def nova_conf(monkeypatch):
    monkeypatch.setattr(conf, "AWS_NOVA_API_KEY", "test-key")
    monkeypatch.setattr(conf, "DEV_LOOP_NOVA_MANTLE_BASE_URL", "https://mantle.test/v1")


def _nova_seat() -> RosterSeat:
    return RosterSeat(label="q", backend="nova", model=_NOVA_MODEL)
```

### FILL IN checklist
- [ ] `default_smoke` Google-style docstring — bounded by AC-3
- [ ] each test body in the Test Specification — bounded by AC-1 to AC-5

---

## Acceptance Criteria

- [ ] AC-1 `default_smoke` exists in roster.py with the `SmokeFn` signature; a non-nova backend returns `True` and builds no session.
- [ ] AC-2 Nova: key and base URL from `NovaCodeDispatcher._resolve_bedrock_api_key()` / `_resolve_base_url(model)` (lazy
      import); one POST to `{base}/chat/completions`, `Authorization: Bearer <key>`, `max_tokens: 1`, bounded by `_SMOKE_HTTP_TIMEOUT_S`.
- [ ] AC-3 404, 401, 403 and a 400 naming the model as unknown/unsupported → `False`; unresolvable key or base URL → `False`
      with no request; 2xx → `True`; 429, 5xx, other statuses, timeouts, transport errors → `True` with a warning.
      Through `RosterProbe`, a 404 seat is unavailable with a reason (spec AC23).
- [ ] AC-4 `SddCoderEngine` without `probe=` builds `RosterProbe(smoke=default_smoke, smoke_timeout_s=roster.smoke_timeout_s)`;
      an explicit `probe=` wins; `grep -c 'RosterProbe(smoke=None)' packages/ai-parrot/src/parrot/sdd/installer.py` is still 1 (AC24).
- [ ] AC-5 No test performs a network call (every `default_smoke` test uses `_stub_http`); Validation Commands pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py -q`
- `pytest packages/ai-parrot/tests/memory/dynamics/test_coder_evidence.py -q`

---

## Test Specification

```python
# test_roster.py — spec §4 M8. The spec marks none "fails on dev"; all are new (on dev the default_smoke import fails).
@pytest.mark.parametrize("status,body,expected", [
    (200, "{}", True), (404, '{"message": "model does not exist"}', False),
    (400, f"model '{_NOVA_MODEL}' isn't supported on this route", False), (400, "'max_tokens' is not supported", True),
    (401, "", False), (403, "", False), (429, "", True), (503, "", True),
])
async def test_default_smoke_status_mapping(monkeypatch, nova_conf, status, body, expected):
    """Each HTTP status maps to the spec §2 M8 verdict, with exactly one POST."""
async def test_default_smoke_request_matches_nova_dispatcher(monkeypatch, nova_conf):
    """URL is https://mantle.test/v1/chat/completions, header Bearer test-key, body model + max_tokens 1."""
@pytest.mark.parametrize("exc", [aiohttp.ClientConnectionError("refused"), asyncio.TimeoutError()])
async def test_default_smoke_transport_error_keeps_seat(monkeypatch, nova_conf, exc):
    """A connection error or a timeout is transient: True."""
async def test_default_smoke_non_nova_backend_makes_no_request(monkeypatch):
    """A codex seat returns True and records no POST."""
async def test_default_smoke_missing_key_is_unavailable(monkeypatch, nova_conf):
    """conf.AWS_NOVA_API_KEY = None -> False and no POST."""
async def test_default_smoke_unserved_model_is_unavailable_with_reason(monkeypatch, nova_conf):
    """RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: None, smoke=default_smoke), 404 stub:
    the nova seat is unavailable and its reason names the model."""
def test_engine_default_probe_has_smoke(tmp_path):
    """SddCoderEngine(roster=RosterConfig(seats=[native seat], smoke_timeout_s=30), worktree_base_path=tmp/wt,
    telemetry_dir=tmp/t): _probe._smoke is default_smoke, _probe._smoke_timeout_s == 30; an explicit probe= wins."""
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-engine-tech-debt-2 --feature-id FEAT-1050`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/sdd-coder-engine-tech-debt-2.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close <TASK-ID> sdd-coder-engine-tech-debt-2 verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6601
- Feature: sdd-coder-engine-tech-debt-2
- Implementation SHA: 5f5b841d7be653e7c48e19f255cec59c567d42aa
- Closed at (UTC): 2026-12-19T02:28:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: minimax · Backend: nova · Model: minimax.minimax-m2.5 · Attempts: 1 · Duration: 125s · Tokens: 669865 in / 6246 out |
