#!/usr/bin/env bash
# SubagentStop / Stop hook — run the shared diff-scoped lint pass + pylint after an sdd-worker finishes.
#
# Registered in .claude/settings.json for both events:
#   * SubagentStop  fires when sdd-worker runs as a delegated subagent;
#   * Stop          fires when it was launched standalone
#                   (`claude --agent sdd-worker`), where it IS the main agent.
# Both payloads carry `agent_type`, so one script covers both and no-ops for
# every other agent.
#
# Per-edit formatting is deliberately NOT used: sdd-worker commits after each
# task, and reformatting mid-task would interleave style churn with the task's
# own diff. Running once at the end produces a single, reviewable style commit.
#
# This hook never edits, stages or commits anything itself. The one writer is
# `parrot sdd lint apply`, which confines every edit to the lines the branch
# changed against the flow's own base (`origin/<base_branch>`, read from the
# per-spec / per-brief index that belongs to this worktree's branch). When the
# base, the index or the CLI cannot be resolved the lint pass is reported as
# skipped: there is no repository-default, remote-default, parent-commit or
# direct formatter fallback. pylint still runs read-only.
#
# Budget: 140 s lint cap (the 120 s engine deadline plus startup), 5 s kill grace and the 150 s pylint
# cap add up to 295 s, under the 300 s hook timeout.
#
# Never blocks: always exits 0, so a formatting problem cannot trap the worker.
# Skip with PARROT_SKIP_SDD_FORMAT=1.
set -uo pipefail

INPUT=$(cat)
[[ "${PARROT_SKIP_SDD_FORMAT:-}" == "1" ]] && exit 0
command -v jq >/dev/null 2>&1 || exit 0

AGENT_TYPE=$(echo "$INPUT" | jq -r '.agent_type // empty')
CWD=$(echo "$INPUT" | jq -r '.cwd // empty')

# Only sdd-worker. Any other agent (or a plain session) is none of our business.
[[ "$AGENT_TYPE" == "sdd-worker" ]] || exit 0
[[ -n "$CWD" && -d "$CWD" ]] || exit 0
cd "$CWD" || exit 0
git rev-parse --git-dir >/dev/null 2>&1 || exit 0

note() { echo "[sdd-worker-format] $*" >&2; }

# --- Never format on top of an unfinished git operation --------------------
GIT_DIR=$(git rev-parse --git-dir)
if [[ -d "$GIT_DIR/rebase-merge" || -d "$GIT_DIR/rebase-apply" \
      || -f "$GIT_DIR/MERGE_HEAD" || -f "$GIT_DIR/CHERRY_PICK_HEAD" ]]; then
    note "merge/rebase in progress — skipping."
    exit 0
fi

BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
case "$BRANCH" in
    main|master|dev|staging)
        note "on protected branch '$BRANCH' — skipping (workers run on feature branches)."
        exit 0
        ;;
esac

ROOT=$(git rev-parse --show-toplevel 2>/dev/null)
COMMON_ROOT=$(cd "$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)/.." 2>/dev/null && pwd)
# Git prints root-relative paths: work from the checkout root whatever subdirectory the payload names.
cd "$ROOT" || exit 0

# --- Resolve a tool: PATH first, then the venv chain -----------------------
# A worktree has no .venv of its own and a worker PATH often lacks the shared one.
find_tool() {
    local name="$1" candidate
    if command -v "$name" >/dev/null 2>&1; then
        command -v "$name"
        return 0
    fi
    for candidate in "$CWD/.venv/bin" "${CLAUDE_PROJECT_DIR:-}/.venv/bin" \
                     "${COMMON_ROOT:-/nonexistent}/.venv/bin"; do
        if [[ -n "$candidate" && -x "$candidate/$name" ]]; then
            echo "$(cd "$candidate" && pwd)/$name"
            return 0
        fi
    done
    return 1
}

# --- The flow's own base: exactly one index that belongs to this branch ----
# Feature branch  feat-<FEAT-ID>-<slug>  matches sdd/tasks/index/<slug>.json;
# a brief branch  hotfix-<KEY>-<slug> / fix-<KEY>-<slug>  matches sdd/briefs/<slug>.index.json.
MATCH_COUNT=0
BASE_BRANCH=""
for idx in "$ROOT"/sdd/tasks/index/*.json "$ROOT"/sdd/briefs/*.index.json; do
    [[ -f "$idx" && "$(basename "$idx")" != "_orphans.json" ]] || continue
    hit=$(jq -r --arg b "$BRANCH" '
        select(type == "object")
        | (.feature // "") as $s | (.feature_id // "") as $f
        | select($s != "" and (
            $b == "feat-\($f)-\($s)"
            or ((($b | startswith("hotfix-")) or ($b | startswith("fix-"))) and ($b | endswith("-\($s)")))))
        | "M:" + (.base_branch // "")' "$idx" 2>/dev/null)
    if [[ -n "$hit" ]]; then
        MATCH_COUNT=$((MATCH_COUNT + 1))
        BASE_BRANCH="${hit#M:}"
    fi
done

SUMMARY=""
BASE_REF=""
if (( MATCH_COUNT == 0 )); then
    note "no SDD index matches branch '$BRANCH' — lint skipped."
    SUMMARY="lint skipped: no flow index matches branch ${BRANCH}."
elif (( MATCH_COUNT > 1 )); then
    note "$MATCH_COUNT SDD indexes match branch '$BRANCH' (ambiguous) — lint skipped."
    SUMMARY="lint skipped: ${MATCH_COUNT} flow indexes match branch ${BRANCH} (ambiguous)."
elif [[ -z "$BASE_BRANCH" ]]; then
    note "the matching index declares no base_branch — lint skipped."
    SUMMARY="lint skipped: the flow index declares no base_branch."
elif ! git rev-parse --verify --quiet "refs/remotes/origin/${BASE_BRANCH}^{commit}" >/dev/null 2>&1; then
    note "origin/${BASE_BRANCH} does not resolve — lint skipped."
    SUMMARY="lint skipped: origin/${BASE_BRANCH} does not resolve."
else
    BASE_REF="origin/${BASE_BRANCH}"
fi

# --- The one shared lint pass (sole source / index / commit writer) --------
if [[ -n "$BASE_REF" ]]; then
    if ! PARROT=$(find_tool parrot); then
        note "parrot CLI not found — lint skipped."
        SUMMARY="lint skipped: the parrot CLI was not found."
    else
        ERR_FILE=$(mktemp 2>/dev/null || echo /dev/null)
        # The outer cap covers what --deadline-s cannot: interpreter startup, config load, a hang before the pass.
        LINT_OUT=$(timeout -k 5 140 "$PARROT" sdd lint apply --worktree "$ROOT" --base "$BASE_REF" \
            --deadline-s 120 2>"$ERR_FILE")
        LINT_RC=$?
        [[ "$ERR_FILE" != "/dev/null" ]] && { [[ -s "$ERR_FILE" ]] && head -n 20 "$ERR_FILE" >&2; rm -f "$ERR_FILE"; }

        # The report is read on EVERY exit code: exit 1 does not mean the pass completed.
        REPORT=$(printf '%s\n' "$LINT_OUT" | sed -n '/^[[:space:]]*{/,$p')
        FAILURES=""
        PARSED=0
        if [[ -n "$REPORT" ]] && printf '%s' "$REPORT" | jq -e 'type == "object"' >/dev/null 2>&1; then
            PARSED=1
            FAILURES=$(printf '%s' "$REPORT" | jq -r '
                (.skipped // [])[]
                | select(test("^.*?: (scope_unavailable|invalid_config|dirty_worktree|stale_snapshot|tool_unavailable|tool_failed|interrupted_pass|deadline_exceeded)( |$)"))')
            TOOL_ERROR=$(printf '%s' "$REPORT" | jq -r '.tool_error // empty')
            [[ -n "$TOOL_ERROR" ]] && FAILURES="${FAILURES:+$FAILURES$'\n'}tool_error: $TOOL_ERROR"
            NERRORS=$(printf '%s' "$REPORT" | jq -r '(.errors // []) | length')
            SKIP_LINES=$(printf '%s' "$REPORT" | jq -r '(.skipped // [])[]')
            [[ -n "$SKIP_LINES" ]] && { note "lint skipped entries:"; printf '  %s\n' "$SKIP_LINES" >&2; }
        fi

        (( LINT_RC == 124 || LINT_RC == 137 )) && FAILURES="timed out after 140s"
        if (( LINT_RC == 2 )) || (( PARSED == 0 )) || [[ -n "$FAILURES" ]]; then
            note "lint pass NOT performed (exit ${LINT_RC}):"
            [[ -n "$FAILURES" ]] && printf '  %s\n' "$FAILURES" >&2
            SUMMARY="lint not performed (exit ${LINT_RC}): ${FAILURES:-no readable report}"
            SUMMARY="${SUMMARY//$'\n'/; }"
        elif (( LINT_RC == 1 )); then
            note "lint pass completed with ${NERRORS} correctness error(s)."
            SUMMARY="lint pass on ${BRANCH} against ${BASE_REF}: ${NERRORS} correctness error(s) reported."
        else
            note "lint pass completed against ${BASE_REF}."
            SUMMARY="lint pass on ${BRANCH} against ${BASE_REF} completed."
        fi
    fi
fi

# --- pylint (informational — never blocks, never edits) --------------------
# Files: this branch's diff against the resolved base plus anything uncommitted.
PYLINT_SUMMARY=""
FILES=()
if [[ -n "$BASE_REF" ]]; then
    MB=$(git merge-base HEAD "$BASE_REF" 2>/dev/null)
    CHANGED=""
    [[ -n "$MB" ]] && CHANGED=$(git diff --name-only --diff-filter=ACMR "$MB"...HEAD 2>/dev/null)
    UNCOMMITTED=$(git status --porcelain | awk '{print $NF}')
    mapfile -t FILES < <(printf '%s\n%s\n' "$CHANGED" "$UNCOMMITTED" \
        | grep -E '\.py$' \
        | grep -vE '(^|/)(\.venv|build|dist|node_modules|__pycache__)/' \
        | sort -u \
        | while read -r f; do [[ -n "$f" && -f "$f" ]] && echo "$f"; done)
fi

if (( ${#FILES[@]} == 0 )); then
    note "no changed Python files to lint with pylint."
elif PYLINT=$(find_tool pylint); then
    # Cap the file count: pylint imports what it lints, and a very wide feature
    # branch would otherwise stall the Stop event for minutes.
    LINT_FILES=("${FILES[@]:0:40}")
    (( ${#FILES[@]} > 40 )) && note "pylint: limiting to the first 40 of ${#FILES[@]} files."

    RC_ARG=()
    [[ -f "$ROOT/.pylintrc" ]] && RC_ARG=(--rcfile "$ROOT/.pylintrc")
    PYLINT_OUT=$(timeout 150 "$PYLINT" "${RC_ARG[@]}" --jobs=4 --score=y \
        --output-format=text "${LINT_FILES[@]}" 2>&1)
    PYLINT_RC=$?

    if (( PYLINT_RC == 124 )); then
        PYLINT_SUMMARY="pylint timed out after 150s — run it manually."
        note "$PYLINT_SUMMARY"
    else
        SCORE=$(echo "$PYLINT_OUT" | grep -oE 'rated at [-0-9.]+' | tail -1 | awk '{print $3}')
        ERRORS=$(echo "$PYLINT_OUT" | grep -cE '^[^ ]+:[0-9]+:[0-9]+: E[0-9]{4}')
        WARNS=$(echo "$PYLINT_OUT" | grep -cE '^[^ ]+:[0-9]+:[0-9]+: [WC][0-9]{4}')
        PYLINT_SUMMARY="pylint ${SCORE:-n/a}/10 — ${ERRORS} error(s), ${WARNS} warning(s) across ${#LINT_FILES[@]} file(s)."
        note "$PYLINT_SUMMARY"
        if (( ERRORS > 0 )); then
            note "pylint errors (E-class) — these are real defects, not style:"
            echo "$PYLINT_OUT" | grep -E '^[^ ]+:[0-9]+:[0-9]+: E[0-9]{4}' | head -20 >&2
        fi
    fi
else
    note "pylint not found — skipped."
fi

# Surface the outcome to the agent/user rather than burying it in the log.
jq -cn --arg msg "sdd-worker post-run format: ${SUMMARY} ${PYLINT_SUMMARY}" \
    '{systemMessage: $msg}' 2>/dev/null || true

exit 0
