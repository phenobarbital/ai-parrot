"""Strict data contracts for closure operations and claim recovery."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class EvidenceRef(BaseModel):
    """Resolve content-addressed references only under durable storage.

    Defined here, not in ``parrot.flows.dev_loop``: every ledger and worktree command imports this module, and
    importing anything below ``dev_loop`` loads that whole package.
    """

    model_config = ConfigDict(extra="forbid")

    artifact_id: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    relative_path: str = Field(min_length=1)
    size_bytes: int = Field(ge=0)
    media_type: str = Field(min_length=1)


def _hex(value: str, length: int) -> str:
    """Validate a lowercase hexadecimal identifier."""
    if len(value) != length or any(char not in "0123456789abcdef" for char in value):
        raise ValueError(f"expected {length} lowercase hexadecimal characters")
    return value


def _issue(value: str) -> str:
    """Validate a canonical ledger issue identifier."""
    if not value.startswith("issue:"):
        raise ValueError("expected a canonical issue identifier")
    _hex(value[6:], 12)
    return value


def _path(value: str) -> str:
    """Reject noncanonical or escaping repository-relative paths."""
    if not value or value.startswith("/") or "\\" in value or "\0" in value:
        raise ValueError("expected a relative repository path")
    if any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("expected a canonical repository path")
    return value


def _nonempty(value: str) -> str:
    """Reject empty and whitespace-only identities or reasons."""
    if not value.strip() or value != value.strip():
        raise ValueError("expected a nonempty value without surrounding whitespace")
    return value


def _task(value: str) -> str:
    """Validate a reserved task or brief hotfix identifier."""
    parts = value.split("-")
    if len(parts) == 2 and parts[0] == "TASK" and parts[1].isascii() and parts[1].isdigit() and 1 <= len(parts[1]) <= 5:
        return value
    if (
        value.startswith("HOTFIX-")
        and len(parts) >= 3
        and parts[-1].isascii()
        and parts[-1].isdigit()
        and 1 <= len(parts[-1]) <= 5
    ):
        key = value[7 : -(len(parts[-1]) + 1)]
        if (
            key
            and key[0].isascii()
            and key[0].isalnum()
            and all(c.isascii() and (c.isalnum() or c in "._-") for c in key)
        ):
            return value
    raise ValueError("invalid task identifier")


def _key(value: str) -> str:
    """Validate feature and execution keys, including inline UUIDs."""
    _nonempty(value)
    if value.startswith("inline:"):
        uuid = value[7:]
        pieces = uuid.split("-")
        if [len(piece) for piece in pieces] != [8, 4, 4, 4, 12]:
            raise ValueError("invalid inline UUID")
        _hex("".join(pieces), 32)
    return value


def _evidence(value: EvidenceRef) -> EvidenceRef:
    """Validate the repository-relative location of an evidence reference."""
    _path(value.relative_path)
    return value


class IssueExpectation(BaseModel):
    """Expected issue lifecycle revision and claimant."""

    model_config = ConfigDict(extra="forbid")
    status: Literal["open", "claimed"]
    lifecycle_event_id: str
    claimed_by: str | None

    @field_validator("lifecycle_event_id")
    @classmethod
    def _event(cls, value: str) -> str:
        return _hex(value, 12)

    @model_validator(mode="after")
    def _claim(self) -> IssueExpectation:
        if self.status == "open" and self.claimed_by is not None:
            raise ValueError("open issues cannot have a claimant")
        if self.status == "claimed":
            if self.claimed_by is None:
                raise ValueError("claimed issues require a claimant")
            _nonempty(self.claimed_by)
        return self


class IssueResolution(BaseModel):
    """Explicit per-issue resolution assertion."""

    model_config = ConfigDict(extra="forbid")
    issue_id: str
    outcome: Literal["resolved", "partial", "deferred"]
    reason: str
    task_ids: list[str]
    commit_shas: list[str]
    resolution_files: list[str]

    _issue_id = field_validator("issue_id")(_issue)
    _reason = field_validator("reason")(_nonempty)

    @field_validator("task_ids")
    @classmethod
    def _tasks(cls, values: list[str]) -> list[str]:
        return [_task(value) for value in values]

    @field_validator("commit_shas")
    @classmethod
    def _commits(cls, values: list[str]) -> list[str]:
        return [_hex(value, 40) for value in values]

    @field_validator("resolution_files")
    @classmethod
    def _files(cls, values: list[str]) -> list[str]:
        return [_path(value) for value in values]


class ClosureValidation(BaseModel):
    """Review and validation evidence bound to a Git revision."""

    model_config = ConfigDict(extra="forbid")
    head_sha: str
    checked_files: dict[str, str | None]
    verdict: dict[str, object] | None
    documentation_only: bool
    artifacts: list[EvidenceRef]
    review: EvidenceRef

    @field_validator("head_sha")
    @classmethod
    def _head(cls, value: str) -> str:
        return _hex(value, 40)

    @field_validator("checked_files")
    @classmethod
    def _checked(cls, values: dict[str, str | None]) -> dict[str, str | None]:
        for path, sha in values.items():
            _path(path)
            if sha is not None:
                _hex(sha, 40)
        return values

    @field_validator("artifacts")
    @classmethod
    def _artifacts(cls, values: list[EvidenceRef]) -> list[EvidenceRef]:
        return [_evidence(value) for value in values]

    _review = field_validator("review")(_evidence)


class ClosureIntent(BaseModel):
    """Immutable closure inputs and their recorded plan."""

    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    operation_id: str
    repository: str
    feature_key: str
    base_branch: str
    base_sha: str
    head_sha: str
    resolutions: list[IssueResolution]
    expectations: dict[str, IssueExpectation]
    validation: ClosureValidation
    file_manifest: dict[str, tuple[str, str] | None]
    plan: "ResolutionPlan"

    _repository = field_validator("repository", "base_branch")(_nonempty)
    _feature = field_validator("feature_key")(_key)

    @field_validator("operation_id")
    @classmethod
    def _operation(cls, value: str) -> str:
        return _hex(value, 64)

    @field_validator("base_sha", "head_sha")
    @classmethod
    def _sha(cls, value: str) -> str:
        return _hex(value, 40)

    @field_validator("expectations")
    @classmethod
    def _expectations(cls, values: dict[str, IssueExpectation]) -> dict[str, IssueExpectation]:
        for key in values:
            _issue(key)
        return values

    @field_validator("file_manifest")
    @classmethod
    def _manifest(cls, values: dict[str, tuple[str, str] | None]) -> dict[str, tuple[str, str] | None]:
        for path, entry in values.items():
            _path(path)
            if entry is not None:
                mode, sha = entry
                if mode not in {"100644", "100755", "120000", "160000"}:
                    raise ValueError("invalid Git file mode")
                _hex(sha, 40)
        return values


class ClosureReceipt(BaseModel):
    """Mutable progress and integration proof for a closure operation."""

    model_config = ConfigDict(extra="forbid")
    operation_id: str
    phase: Literal[
        "prepared", "pending_merge", "confirmed", "applied", "pending_delivery", "complete", "blocked", "superseded"
    ]
    issue_results: dict[str, str]
    event_ids: dict[str, str]
    pr_number: int | None = Field(gt=0)
    integration_sha: str | None
    observed_base_sha: str | None
    error_code: str | None
    detail: str

    @field_validator("operation_id")
    @classmethod
    def _operation(cls, value: str) -> str:
        return _hex(value, 64)

    @field_validator("integration_sha", "observed_base_sha")
    @classmethod
    def _sha(cls, value: str | None) -> str | None:
        return _hex(value, 40) if value is not None else None

    @field_validator("issue_results", "event_ids")
    @classmethod
    def _issue_keys(cls, values: dict[str, str]) -> dict[str, str]:
        for key in values:
            _issue(key)
        return values

    @field_validator("event_ids")
    @classmethod
    def _events(cls, values: dict[str, str]) -> dict[str, str]:
        for value in values.values():
            _hex(value, 12)
        return values

    @model_validator(mode="after")
    def _phase_evidence(self) -> "ClosureReceipt":
        """Require the integration proof and events that the recorded phase depends on."""
        proven = self.integration_sha is not None and self.observed_base_sha is not None
        if self.phase in {"confirmed", "applied", "pending_delivery", "complete"} and not proven:
            raise ValueError(f"closure receipt phase {self.phase} requires its integration proof")
        if self.phase in {"pending_delivery", "complete"} and not self.event_ids:
            raise ValueError(f"closure receipt phase {self.phase} requires applied events")
        return self


class ClaimBinding(BaseModel):
    """Recorded ownership observation, including incomplete legacy identities."""

    model_config = ConfigDict(extra="forbid")
    issue_id: str
    expectation: IssueExpectation
    execution_key: str
    host_id: str
    boot_id: str | None
    pid: int | None = Field(gt=0)
    process_start: str | None
    tmux_session: str | None
    tmux_pane: str | None
    phase: Literal["running", "launch_pending", "handed_off", "finished"]

    _issue_id = field_validator("issue_id")(_issue)
    _execution = field_validator("execution_key")(_key)
    _host = field_validator("host_id")(_nonempty)

    @field_validator("boot_id", "process_start", "tmux_session", "tmux_pane")
    @classmethod
    def _optional_identity(cls, value: str | None) -> str | None:
        return _nonempty(value) if value is not None else None


class GuardedMutationResult(BaseModel):
    """Result of a revision-guarded ledger mutation."""

    model_config = ConfigDict(extra="forbid")
    outcome: Literal["applied", "already_applied", "already_terminal", "conflict", "unknown_revision"]
    event_id: str | None
    detail: str

    @field_validator("event_id")
    @classmethod
    def _event(cls, value: str | None) -> str | None:
        return _hex(value, 12) if value is not None else None


class ResolutionCandidate(BaseModel):
    """Association and eligibility of a single issue."""

    model_config = ConfigDict(extra="forbid")
    issue_id: str
    sources: list[str]
    task_ids: list[str]
    resolution: IssueResolution | None
    eligible: bool
    reason_codes: list[str]

    _issue_id = field_validator("issue_id")(_issue)

    @field_validator("task_ids")
    @classmethod
    def _tasks(cls, values: list[str]) -> list[str]:
        return [_task(value) for value in values]


class ResolutionPlan(BaseModel):
    """Read-only closure planning result."""

    model_config = ConfigDict(extra="forbid")
    repository: str
    feature_key: str
    base_sha: str
    head_sha: str
    candidates: list[ResolutionCandidate]
    valid: bool

    _repository = field_validator("repository")(_nonempty)
    _feature = field_validator("feature_key")(_key)

    @field_validator("base_sha", "head_sha")
    @classmethod
    def _sha(cls, value: str) -> str:
        return _hex(value, 40)


class ClaimAudit(BaseModel):
    """Observed claim activity without implicit release authority."""

    model_config = ConfigDict(extra="forbid")
    issue_id: str
    expectation: IssueExpectation | None
    binding: ClaimBinding | None
    state: Literal["active", "inactive", "unknown", "handoff_pending", "closure_pending"]
    observed_at: datetime
    observations: dict[str, str]
    release_eligible: bool

    _issue_id = field_validator("issue_id")(_issue)

    @field_validator("observed_at")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None or value.utcoffset().total_seconds() != 0:
            raise ValueError("timestamp must be UTC-aware")
        return value


ClosureIntent.model_rebuild()
