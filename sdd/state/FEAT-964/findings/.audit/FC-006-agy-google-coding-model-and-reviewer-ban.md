---
id: FC-006
query_id: Q015
type: read
intent: "Read the google_coding (agy) dispatcher head: how a model such as gemini-4-hydrogen is passed to the agy binary."
executed_at: 2026-12-04T11:45:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-006 — agy accepts `gemini-4-hydrogen` as a development backend; the Gemini/agy family is banned from reviewer/judge roles only

## Summary

`GoogleCodingDispatcher` drives the `agy` CLI and appends `--model <profile.model>` unless the model is
`auto`, plus `--effort <profile.effort>` when set. The dev-loop catalog lists `gemini-4-hydrogen` among the
selectable `google_coding` models (default `auto`, env `DEV_LOOP_GOOGLE_CODING_MODEL`) with
`roles=("development",)`. The ban is role-scoped: `JUDGE_BACKENDS = ("claude-code", "codex", "mantle")` and
`PRIMARY_REVIEW_BACKENDS = ("claude-code", "codex")` exclude `gemini`/`google_coding`, and the comments say
both "remain fully supported DEVELOPMENT backends". So generating benchmark code with agy is allowed;
using agy/Gemini to *judge* the four candidates is not. The shipped sdd-coder roster has no `google_coding`
seat today (its `gemini` seat is `google-compat` / `gemini-3.6-flash`).

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py`
  lines: 540-545
  symbol: `GoogleCodingDispatcher`
  excerpt: |
    540         if profile.model and profile.model != "auto":
    541             cmd.extend(["--model", profile.model])
    544         if profile.effort:
    545             cmd.extend(["--effort", profile.effort])

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/models/google_coding.py`
  lines: 24-26
  symbol: `GoogleCodingDispatchProfile`
  excerpt: |
    24     model: str = "auto"
    26     effort: Optional[Literal["low", "medium", "high", "xhigh", "max"]] = None

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: 279-291
  symbol: `BACKENDS (google_coding entry)`
  excerpt: |
    280         id="google_coding",
    283         model_env="DEV_LOOP_GOOGLE_CODING_MODEL",
    284         default_model="auto",
    285         models=("auto", "gemini-3.8-flash", "gemini-4-hydrogen", "gemini-4-neon"),
    286         requires="`agy` CLI on $PATH, authenticated",
    287         roles=("development",),

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: 39-45
  symbol: `JUDGE_BACKENDS`
  excerpt: |
    41 # "gemini"/"google_coding" were removed with their review dispatchers:
    42 # the Gemini/agy family is banned from every reviewer role (see
    43 # ``JudgeBackend``'s own comment and CLAUDE.md). Both remain fully
    44 # supported DEVELOPMENT backends.
    45 JUDGE_BACKENDS: Tuple[str, ...] = ("claude-code", "codex", "mantle")

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: 98-102
  symbol: `PRIMARY_REVIEW_BACKENDS`
  excerpt: |
    100 # as ``JUDGE_BACKENDS`` above — a banned reviewer is banned in every
    101 # review role, not just on the panel.
    102 PRIMARY_REVIEW_BACKENDS: Tuple[str, ...] = ("claude-code", "codex")

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py`
  lines: 972-976
  symbol: `JudgeBackend`
  excerpt: |
    972 #: * ``"gemini"`` and ``"google_coding"`` (the ``agy`` CLI) are dev-agent
    973 #:   backends that are BANNED as reviewers. See ``CLAUDE.md``
    974 #:   ("Adversarial Second Opinion"): ``agy`` was withdrawn on 2026-09-01
    975 #:   after returning a fabricated review — an invented 188-test pytest

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py`
  lines: 268-271
  symbol: `build_dispatcher`
  excerpt: |
    268     if spec.agent == "google_coding":
    269         dispatcher = GoogleCodingDispatcher(**common)
    270         profile = GoogleCodingDispatchProfile(model=spec.model or config_getter("DEV_LOOP_GOOGLE_CODING_MODEL", "auto"))

## Notes

- The catalog `models=` tuple is a console pick-list; whether the installed `agy` (1.5.3, per operator
  notes) actually accepts `--model gemini-4-hydrogen` on this account is a live question, not answered by
  code. The dispatcher passes any string through.
- `effort` for `google_coding` profile accepts low|medium|high|xhigh|max; the template comment says
  `google_coding (low|medium|high)` — a small doc/code mismatch, out of scope.
- A fabricated-evidence history for agy means its generated code in the benchmark must be validated by
  executing tests, never by its own report.
