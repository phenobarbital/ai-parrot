"""Load and merge optional agent datasets without registering tools."""

from __future__ import annotations

import copy
import os
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from parrot.auth.manifest import _expand_env_vars
from parrot.tools.dataset_manager.config import DatasetManagerConfig
from parrot.tools.spec import ToolkitSpec

__all__ = [
    "AgentDatasetsFileError",
    "load_agent_datasets_file",
    "merge_agent_datasets",
]

#: Public diagnostic identifier under which every file rejection is reported.
DATASETS_FILE_SLUG = "dataset_manager:datasets.yaml"

_DATASETS_FILENAME = "datasets.yaml"

#: Manifest grammar for environment references: ``${VAR}`` and ``${VAR:-default}``.
_ENV_VAR_RE = re.compile(r"\$\{([^}]+)\}")
#: A syntactically valid shell-style variable name (the only kind reported by name).
_VAR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

#: Fixed, input-independent rejection messages (one per error category).
_MESSAGES = {
    "unreadable": "datasets.yaml could not be read",
    "invalid_yaml": "datasets.yaml is not valid YAML",
    "circular_alias": "datasets.yaml contains a circular alias",
    "not_a_mapping": "datasets.yaml must contain a top-level mapping",
    "invalid_config": "datasets.yaml is not a valid dataset configuration",
    "name_interpolation": "datasource names must be literal",
    "unset_variable": "environment variable is not set",
    "incompatible_merge": "file configuration is incompatible with the inline definition",
}

#: Scalar config keys that may be contributed by the file when absent from the definition.
_SCALAR_KEYS = ("df_prefix", "generate_guide", "include_summary_stats", "auto_detect_types", "usage_rules")


class AgentDatasetsFileError(ValueError):
    """Expose only sanitized location and fixed error category.

    The message is derived from the error type alone: raw Pydantic messages and
    context, parser excerpts, exception text and tracebacks never reach it.
    """

    def __init__(self, message: str, *, location: str | None = None) -> None:
        super().__init__(message)
        self.location = location

    def __str__(self) -> str:
        if self.location:
            return f"{self.args[0]} at {self.location}"
        return str(self.args[0])


def _reject(kind: str, *, location: str | None = None) -> AgentDatasetsFileError:
    """Build a sanitized rejection without chaining the underlying exception."""
    return AgentDatasetsFileError(_MESSAGES[kind], location=location)


def _check_cycles(value: Any, active: set[int] | None = None) -> None:
    """Traverse the parsed YAML with an active stack; reject circular aliases."""
    if active is None:
        active = set()
    if isinstance(value, dict):
        marker = id(value)
        if marker in active:
            raise _reject("circular_alias")
        active.add(marker)
        try:
            for item in value.values():
                _check_cycles(item, active)
        finally:
            active.discard(marker)
    elif isinstance(value, list):
        marker = id(value)
        if marker in active:
            raise _reject("circular_alias")
        active.add(marker)
        try:
            for item in value:
                _check_cycles(item, active)
        finally:
            active.discard(marker)


def _check_literal_names(value: Any) -> None:
    """Reject environment interpolation in datasource names (mapping keys stay literal)."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "name" and isinstance(item, str) and _ENV_VAR_RE.search(item):
                raise _reject("name_interpolation")
            if key == "contexts" and isinstance(item, dict):
                for members in item.values():
                    if isinstance(members, list) and any(
                        isinstance(member, str) and _ENV_VAR_RE.search(member) for member in members
                    ):
                        raise _reject("name_interpolation")
            _check_literal_names(item)
    elif isinstance(value, list):
        for item in value:
            _check_literal_names(item)


def _check_unset_variables(value: Any) -> None:
    """Report unset variables by syntactically valid variable name only."""
    if isinstance(value, str):
        for match in _ENV_VAR_RE.finditer(value):
            spec = match.group(1)
            if ":-" in spec:
                continue  # a default is present, so the reference always resolves
            else:
                var_name = spec.strip()
                if _VAR_NAME_RE.fullmatch(var_name) and var_name not in os.environ:
                    raise _reject("unset_variable", location=f"variable {var_name}")
    elif isinstance(value, dict):
        for item in value.values():
            _check_unset_variables(item)
    elif isinstance(value, list):
        for item in value:
            _check_unset_variables(item)


def _sanitize_location(location: tuple[Any, ...]) -> str:
    """Render a Pydantic location with allowlisted schema fields and list indexes.

    Arbitrary components (discriminator tags, arbitrary keys) become placeholders.
    """
    parts: list[str] = []
    for component in location:
        if isinstance(component, int):
            parts.append(str(component))
        elif isinstance(component, str) and component in DatasetManagerConfig.model_fields:
            parts.append(component)
        else:
            parts.append("<field>")
    return ".".join(parts) or "<root>"


def load_agent_datasets_file(assets_dir: Path) -> DatasetManagerConfig | None:
    """Read datasets.yaml synchronously. Return None for absence or empty input.

    The whole mapping is validated before any configuration is exposed, so a bad
    sibling cannot partially register.

    Args:
        assets_dir: Directory that may contain a ``datasets.yaml`` file.

    Returns:
        The validated configuration, or ``None`` when the file is missing or empty.

    Raises:
        AgentDatasetsFileError: On an unreadable file, invalid YAML, a circular
            alias, a non-mapping top level, interpolation in datasource names,
            unset variables, or schema validation failure.
    """
    path = Path(assets_dir) / _DATASETS_FILENAME
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise _reject("unreadable") from None
    if not text.strip():
        return None
    try:
        data = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError):
        raise _reject("invalid_yaml") from None
    if data is None:
        return None
    if not isinstance(data, dict):
        raise _reject("not_a_mapping")
    try:
        _check_cycles(data)
        _check_literal_names(data)
        _check_unset_variables(data)
        expanded = _expand_env_vars(data)
    except RecursionError:
        raise _reject("invalid_yaml") from None
    try:
        return DatasetManagerConfig.model_validate(expanded)
    except RecursionError:
        raise _reject("invalid_yaml") from None
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        raise _reject("invalid_config", location=_sanitize_location(tuple(first.get("loc", ())))) from None


def _escape_identifier(name: str) -> str:
    """Escape a validated datasource identifier as single-line text."""
    return name.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")


def merge_agent_datasets(
    spec: ToolkitSpec | None,
    file_config: DatasetManagerConfig,
) -> tuple[ToolkitSpec | None, list[str]]:
    """Return the effective spec and shadowed names without mutating the input.

    File datasources are appended after inline ones, excluding colliding names;
    definition contexts win by name; file scalar flags and ``data_catalog``
    contribute only explicitly set values for keys absent from the definition.
    The merged projection onto ``DatasetManagerConfig.model_fields`` is
    validated; other definition keys (e.g. ``expose_admin_tools``) are preserved.

    Args:
        spec: The inline ``dataset_manager`` toolkit spec, or ``None``.
        file_config: The validated file configuration.

    Returns:
        ``(effective_spec, shadowed_names)``. The original ``spec`` object is
        returned unchanged when the file contributes nothing or the merge fails.
    """
    file_dump = file_config.model_dump(exclude_unset=True, mode="python")
    if not any(file_dump.get(key) for key in ("datasources", "contexts", "data_catalog")) and not any(
        key in file_dump for key in _SCALAR_KEYS
    ):
        return spec, []

    base_params: dict[str, Any] = copy.deepcopy(spec.params) if spec is not None else {}
    inline_sources = list(base_params.get("datasources") or [])
    inline_names = {
        entry.get("name") for entry in inline_sources if isinstance(entry, dict) and entry.get("name") is not None
    }
    file_sources = [dict(entry) for entry in file_dump.get("datasources") or []]
    shadowed = sorted(
        entry["name"] for entry in file_sources if isinstance(entry.get("name"), str) and entry["name"] in inline_names
    )
    kept_sources = [entry for entry in file_sources if entry.get("name") not in inline_names]

    inline_contexts = dict(base_params.get("contexts") or {})
    file_contexts = {
        name: sources for name, sources in (file_dump.get("contexts") or {}).items() if name not in inline_contexts
    }

    merged: dict[str, Any] = dict(base_params)
    merged["datasources"] = inline_sources + kept_sources
    if inline_contexts or file_contexts:
        merged["contexts"] = {**file_contexts, **inline_contexts}
    for key in _SCALAR_KEYS:
        if key in file_dump and key not in base_params:
            merged[key] = file_dump[key]
    if "data_catalog" in file_dump and "data_catalog" not in base_params:
        merged["data_catalog"] = file_dump["data_catalog"]

    if (
        not kept_sources
        and not file_contexts
        and not any(key in file_dump and key not in base_params for key in _SCALAR_KEYS)
        and not ("data_catalog" in file_dump and "data_catalog" not in base_params)
    ):
        return spec, shadowed

    # Validate the merged projection onto the schema fields; other definition keys
    # (constructor and server-managed options such as ``expose_admin_tools``) are preserved.
    projection = {key: merged[key] for key in DatasetManagerConfig.model_fields if key in merged}
    try:
        DatasetManagerConfig.model_validate(projection)
    except ValidationError:
        return spec, shadowed
    # Catalog compatibility with admin tools and contexts (mirrors the constructor rule).
    if merged.get("data_catalog") is not None and (merged.get("expose_admin_tools") or merged.get("contexts")):
        return spec, shadowed

    if spec is None:
        return ToolkitSpec(slug="dataset_manager", params=merged), shadowed
    return spec.model_copy(update={"params": merged}), shadowed
