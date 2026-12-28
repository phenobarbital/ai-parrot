---
id: F026
query_id: Q052
type: read
intent: "Release tool: package table and independent versions."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-123]
---

# F026 — scripts/release.py: a hand-kept PACKAGES list of Package(dist, files, path, aliases)

## Summary

A distribution is registered for release by adding a `Package` to the `PACKAGES` list in `scripts/release.py`. Fields: `dist` (PyPI name), `files` (list of `(path, style)`; the first is the source of truth), `path` (package directory, used to detect changes since the last tag), `aliases`. Styles are `"python"` (`__version__ = "X.Y.Z"` in a `version.py`), `"toml"` (first `^version = "X.Y.Z"`), and `"cargo-lock:<crate>"`. Only `ai-parrot-client-*` directories are glob-discovered; every other package is listed by hand, and a comment says the list mirrors `*_VERSION_FILE` variables in the Makefile. `CORE = PACKAGES[0]`; the git tag is the core version.

## Citations

- path: `scripts/release.py`
  lines: 4-6
  symbol: `module docstring`
  excerpt: |
    Every distribution under ``packages/`` carries its own independent version.
    Most read it from a ``version.py`` (``dynamic = ["version"]`` +
    ``[tool.setuptools.dynamic] version = {attr = ...}``); ``navrules`` is a

- path: `scripts/release.py`
  lines: 25-29
  symbol: `release trigger`
  excerpt: |
    ``.github/workflows/release.yml`` fires on ``release: [created]``, builds all
    distributions and publishes them to PyPI with ``skip-existing: true`` — so a
    package whose version did not move is simply skipped rather than failing the
    whole deploy. The git tag is the **core** ``ai-parrot`` version (tags observed

- path: `scripts/release.py`
  lines: 66-71
  symbol: `_PATTERNS`
  excerpt: |
    _PATTERNS = {
        "python": (re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE),
                   '__version__ = "{v}"'),
        "toml": (re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE),
                 'version = "{v}"'),
    }

- path: `scripts/release.py`
  lines: 105-119
  symbol: `Package`
  excerpt: |
    @dataclass
    class Package:
        dist: str
        files: list[tuple[str, str]]
        path: str
        aliases: list[str] = field(default_factory=list)

- path: `scripts/release.py`
  lines: 158-163
  symbol: `PACKAGES (core)`
  excerpt: |
    # Mirrors the *_VERSION_FILE variables in the Makefile. Keep both in sync when
    # a package is added — `status` fails loudly if a path disappears.
    PACKAGES: list[Package] = [
        Package("ai-parrot",
                [("packages/ai-parrot/src/parrot/version.py", "python")],
                "packages/ai-parrot", aliases=["core", "parrot"]),

- path: `scripts/release.py`
  lines: 170-172
  symbol: `PACKAGES (embeddings)`
  excerpt: |
        Package("ai-parrot-embeddings",
                [("packages/ai-parrot-embeddings/src/parrot/embeddings/version.py", "python")],
                "packages/ai-parrot-embeddings", aliases=["embeddings"]),

- path: `scripts/release.py`
  lines: 188-190
  symbol: `PACKAGES (formdesigner)`
  excerpt: |
        Package("parrot-formdesigner",
                [("packages/parrot-formdesigner/src/parrot_formdesigner/version.py", "python")],
                "packages/parrot-formdesigner", aliases=["formdesigner"]),

- path: `scripts/release.py`
  lines: 221-228
  symbol: `client glob`
  excerpt: |
        *[
            Package(p.name,
                    [(f"packages/{p.name}/pyproject.toml", "toml")],
                    f"packages/{p.name}",
                    aliases=[p.name.removeprefix("ai-parrot-")])
            for p in sorted((REPO_ROOT / "packages").glob("ai-parrot-client-*"))
            if (p / "pyproject.toml").is_file()
        ],

- path: `scripts/release.py`
  lines: 241
  symbol: `CORE`
  excerpt: |
    CORE = PACKAGES[0]

- path: `scripts/release.py`
  lines: 206-209
  symbol: `parrot-codec comment`
  excerpt: |
        # Omitting this package is what stranded parrot_codec at 0.1.0 while
        # every sibling advanced: PyPI refuses new files on a release older than
        # 14 days, so once 0.1.0 aged out, each build matrix leg produced wheels
        # that could never upload and the 400 failed the whole deploy step.

## Notes

- Version-file convention for namespace satellites: `packages/<dist>/src/parrot/<owned subpackage>/version.py` (embeddings, integrations, server, advisors, semantic; visualizations uses `parrot/outputs/formats/version.py`). Top-level-package satellites use `src/<pkg>/version.py`.
- The `Package.path` change detection means files under `packages/ai-parrot/src/parrot/sdd/` count as core changes today.
- The comment at 206-209 records the cost of leaving a built distribution out of this list.
- Lines 252-511 (bump/pin-sync/commit/tag logic, including how sibling pins are synchronised) were not read.
- [cross-lane: type=grep, intent=Makefile *_VERSION_FILE variables that release.py says must be kept in sync when a package is added]
