"""YAML extractor for FormSchema generation.

Parses YAML form definitions into FormSchema instances. Supports both the
legacy format (used by existing form YAML files) and the new format with
full i18n, constraints, and dependency rules.

Uses yaml_rs (Rust) when available, falls back to PyYAML.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ..core.constraints import (
    ConditionOperator,
    DependencyOperation,
    DependencyRule,
    FieldCondition,
    FieldConstraints,
    PostDependency,
)
from ..core.options import FieldOption
from ..core.relations import EntityRef, RelationSpec
from ..core.repeat import RepeatConfig
from ..core.resolution import resolve_rule_references
from ..core.schema import FormField, FormSchema, FormSection, SubmitAction
from ..core.types import FieldType, LocalizedString

# Try yaml_rs first, then PyYAML
try:
    from parrot.yaml_rs import loads as yaml_loads

    _YAML_BACKEND = "yaml_rs"
except ImportError:
    try:
        import yaml

        yaml_loads = yaml.safe_load
        _YAML_BACKEND = "pyyaml"
    except ImportError:
        yaml_loads = None
        _YAML_BACKEND = "none"


# Map legacy FieldType values to new FieldType enum values
_LEGACY_FIELD_TYPE_MAP: dict[str, FieldType] = {
    "text": FieldType.TEXT,
    "textarea": FieldType.TEXT_AREA,
    "text_area": FieldType.TEXT_AREA,
    "number": FieldType.NUMBER,
    "integer": FieldType.INTEGER,
    "boolean": FieldType.BOOLEAN,
    "toggle": FieldType.BOOLEAN,
    "date": FieldType.DATE,
    "datetime": FieldType.DATETIME,
    "time": FieldType.TIME,
    "choice": FieldType.SELECT,
    "select": FieldType.SELECT,
    "multichoice": FieldType.MULTI_SELECT,
    "multi_select": FieldType.MULTI_SELECT,
    "file": FieldType.FILE,
    "image": FieldType.IMAGE,
    "color": FieldType.COLOR,
    "url": FieldType.URL,
    "email": FieldType.EMAIL,
    "phone": FieldType.PHONE,
    "password": FieldType.PASSWORD,
    "hidden": FieldType.HIDDEN,
    "group": FieldType.GROUP,
    "array": FieldType.ARRAY,
    # New field types (FEAT-167)
    "signature": FieldType.SIGNATURE,
    "dynamic_select": FieldType.DYNAMIC_SELECT,
    "transfer_list": FieldType.TRANSFER_LIST,
    "remote_response": FieldType.REMOTE_RESPONSE,
    "availability": FieldType.AVAILABILITY,
    "location": FieldType.LOCATION,
    "place": FieldType.PLACE,
    "tags": FieldType.TAGS,
    "nps": FieldType.NPS,
    "likert": FieldType.LIKERT,
    "ranking": FieldType.RANKING,
    # Phase 3 — FEAT-170
    "rest": FieldType.REST,
}

# FEAT-448 codex F3 — every FieldType is addressable by its own value.
# The hand-written map above kept only the aliases and the types someone
# remembered; `field_type: search` silently produced a TEXT field. Deriving
# the base mapping from the enum means a new type is reachable from YAML the
# moment it exists, and the literals above survive only as ALIASES (hyphenated
# spellings and legacy names), which is the one thing a derived map cannot
# know. Enum values win nothing here — they are identical where they overlap —
# but the merge order keeps the aliases authoritative if that ever changes.
_LEGACY_FIELD_TYPE_MAP = {**{ft.value: ft for ft in FieldType}, **_LEGACY_FIELD_TYPE_MAP}

# Map legacy validation rule names to FieldConstraints attributes
_LEGACY_VALIDATION_MAP = {
    "min_length": "min_length",
    "max_length": "max_length",
    "min_value": "min_value",
    "max_value": "max_value",
    "pattern": "pattern",
    "min_items": "min_items",
    "max_items": "max_items",
}


class YamlExtractor:
    """Parses YAML form definitions into FormSchema instances.

    Supports two YAML formats:

    Legacy format (backward compatible):
        - Fields use ``name`` and ``type`` keys
        - Validation rules use legacy names (min_length, max_length, etc.)
        - FieldType values use old names (choice, multichoice, toggle, textarea)
        - Section-level ``name`` and ``title`` keys

    New format:
        - Fields use ``field_id`` and ``field_type`` keys
        - Constraints use the ``constraints`` block
        - Dependency rules use ``depends_on`` block
        - Labels/titles can be i18n dicts

    Example:
        extractor = YamlExtractor()
        schema = extractor.extract_from_string(yaml_content)
        schema = extractor.extract_from_file("/path/to/form.yaml")
    """

    def extract(self, content: str) -> FormSchema:
        """Parse YAML string content into a FormSchema.

        Alias for extract_from_string for API consistency.

        Args:
            content: YAML string to parse.

        Returns:
            FormSchema representing the parsed YAML.
        """
        return self.extract_from_string(content)

    def extract_from_string(self, content: str) -> FormSchema:
        """Parse YAML string content into a FormSchema.

        Args:
            content: YAML string to parse.

        Returns:
            FormSchema representing the parsed YAML.

        Raises:
            ImportError: If no YAML parser is available.
            ValueError: If the YAML content is invalid or missing required fields.
        """
        if yaml_loads is None:
            raise ImportError("No YAML parser available. Install yaml_rs or PyYAML: pip install pyyaml")
        data = yaml_loads(content)
        if not isinstance(data, dict):
            raise ValueError("YAML content must be a mapping (dict) at the top level")
        return self._parse_schema(data)

    def extract_from_file(self, path: str | Path) -> FormSchema:
        """Load and parse a YAML form definition file.

        Args:
            path: Path to the YAML file.

        Returns:
            FormSchema representing the parsed YAML.

        Raises:
            FileNotFoundError: If the path does not exist.
            ImportError: If no YAML parser is available.
        """
        file_path = Path(path)
        content = file_path.read_text(encoding="utf-8")
        return self.extract_from_string(content)

    def _parse_schema(self, data: dict[str, Any]) -> FormSchema:
        """Parse a dict (from YAML) into a FormSchema.

        Args:
            data: Dict parsed from YAML content.

        Returns:
            FormSchema instance.
        """
        form_id = data.get("form_id", "unnamed_form")
        title = self._parse_localized(data.get("title", form_id))
        description = self._parse_localized(data.get("description")) if "description" in data else None
        version = str(data.get("version", "1.0"))
        cancel_allowed = data.get("cancel_allowed", True)
        meta = data.get("meta") or data.get("metadata")
        voice_block = data.get("voice")
        llm_validation_block = data.get("llm_validation")

        # Parse sections
        sections: list[FormSection] = []
        for section_data in data.get("sections", []):
            sections.append(self._parse_section(section_data))

        # Parse submit action
        submit: SubmitAction | None = None
        if "submit" in data and data["submit"]:
            submit = self._parse_submit_action(data["submit"])
        elif "submit_action" in data and data["submit_action"]:
            # Legacy key
            submit = SubmitAction(
                action_type="tool_call",
                action_ref=data["submit_action"],
            )

        form = FormSchema(
            form_id=form_id,
            version=version,
            title=title,
            description=description,
            sections=sections,
            submit=submit,
            cancel_allowed=cancel_allowed,
            voice=voice_block,
            llm_validation=llm_validation_block,
            meta=meta,
        )
        # FEAT-393: mint UIDs (free — model default_factory) and resolve
        # authored field_id rule references to field_uid before returning,
        # so no unresolved rule ever reaches the registry/storage.
        return resolve_rule_references(form)

    def _parse_section(self, data: dict[str, Any]) -> FormSection:
        """Parse a section dict into a FormSection.

        Supports both legacy (``name``) and new (``section_id``) key formats.

        Args:
            data: Section dict from YAML.

        Returns:
            FormSection instance.
        """
        # Support both legacy "name" and new "section_id"
        section_id = data.get("section_id") or data.get("name", "section")
        title = self._parse_localized(data.get("title"))
        description = self._parse_localized(data.get("description"))
        meta = data.get("meta")

        # Parse depends_on if present
        depends_on = None
        if "depends_on" in data and data["depends_on"]:
            depends_on = self._parse_dependency_rule(data["depends_on"])

        fields: list[FormField] = []
        for field_data in data.get("fields", []):
            parsed = self._parse_field(field_data)
            if parsed is not None:
                fields.append(parsed)

        return FormSection(
            section_id=section_id,
            title=title,
            description=description,
            fields=fields,
            depends_on=depends_on,
            meta=meta,
        )

    def _parse_field(self, data: Any) -> FormField | None:
        """Parse a field dict into a FormField.

        Supports two formats:
        - ``{ name: "field", type: "text", ... }`` (legacy)
        - ``{ field_name: { type: "text", ... } }`` (legacy alternate)
        - ``{ field_id: "field", field_type: "text", ... }`` (new)

        Args:
            data: Field dict from YAML.

        Returns:
            FormField instance, or None if data is invalid.
        """
        if not isinstance(data, dict):
            return None

        # Determine field_id and config
        if "field_id" in data:
            # New format
            field_id = data["field_id"]
            field_config = data
        elif "name" in data:
            # Legacy format with explicit name
            field_id = data["name"]
            field_config = data
        else:
            # Legacy alternate: { field_name: { type: "text", ... } }
            field_id = next(iter(data))
            inner = data[field_id]
            if isinstance(inner, str):
                inner = {"type": inner}
            field_config = dict(inner)
            field_config["name"] = field_id

        # Parse field type
        raw_type = field_config.get("field_type") or field_config.get("type", "text")
        field_type = _LEGACY_FIELD_TYPE_MAP.get(str(raw_type).lower(), FieldType.TEXT)

        # Parse label
        label_raw = field_config.get("label", field_id.replace("_", " ").title())
        label = self._parse_localized(label_raw)

        # Parse description and placeholder
        description = self._parse_localized(field_config.get("description"))
        placeholder = self._parse_localized(field_config.get("placeholder"))

        # Required
        required = field_config.get("required", False)
        default = field_config.get("default")
        read_only = field_config.get("read_only", False)

        # Parse constraints: new-style "constraints" block + legacy "validation" block
        constraints = self._parse_constraints(field_config)

        # Parse options/choices
        options = self._parse_options(field_config)

        # Parse relation (FEAT-456)
        relation = self._parse_relation(field_config, field_id)

        # Parse depends_on
        depends_on = None
        if "depends_on" in field_config and field_config["depends_on"]:
            depends_on = self._parse_dependency_rule(field_config["depends_on"])

        # Parse post_depends (FEAT-234)
        post_depends: list[PostDependency] | None = None
        raw_post = field_config.get("post_depends")
        if raw_post and isinstance(raw_post, list):
            parsed_posts = [self._parse_post_dependency(pd) for pd in raw_post if isinstance(pd, dict)]
            parsed_posts = [p for p in parsed_posts if p is not None]
            post_depends = parsed_posts or None

        # Parse children (GROUP fields)
        children = None
        if "children" in field_config and field_config["children"]:
            children = [self._parse_field(child) for child in field_config["children"] if child is not None]
            children = [c for c in children if c is not None]

        # Parse item_template (ARRAY fields)
        item_template = None
        if "item_template" in field_config and field_config["item_template"]:
            item_template = self._parse_field(field_config["item_template"])

        meta = field_config.get("meta")
        # FEAT-649: spoken/visible help text and LLM plausibility opt-in (None inherits the form default).
        hint = self._parse_localized(field_config.get("hint")) if "hint" in field_config else None
        llm_validation = field_config.get("llm_validation")
        if llm_validation is not None and not isinstance(llm_validation, bool):
            logging.getLogger(__name__).warning(
                "Field %r: llm_validation must be a boolean, got %r; ignoring", field_id, llm_validation
            )
            llm_validation = None

        # A malformed block raises, as `relation` does: a Loop must not degrade to a plain list in silence.
        raw_repeat = field_config.get("repeat")
        repeat = RepeatConfig.model_validate(raw_repeat) if raw_repeat is not None else None

        return FormField(
            field_id=field_id,
            field_type=field_type,
            label=label,
            description=description,
            placeholder=placeholder,
            hint=hint,
            llm_validation=llm_validation,
            required=required,
            default=default,
            read_only=read_only,
            constraints=constraints if constraints and self._has_constraints(constraints) else None,
            options=options or None,
            relation=relation,
            depends_on=depends_on,
            post_depends=post_depends,
            children=children or None,
            item_template=item_template,
            repeat=repeat,
            meta=meta,
        )

    def _parse_relation(self, field_config: dict[str, Any], field_id: str) -> RelationSpec | None:
        """Parse an optional ``relation:`` block into a ``RelationSpec``
        (FEAT-456).

        Keys mirror ``RelationSpec`` exactly: ``cardinality``, ``mode``,
        ``target: {namespace, entity, key_field}``, ``display_field``,
        ``inverse_field``, ``on_delete``, ``filters``. A malformed block
        raises rather than silently degrading to a plain (non-relational)
        field — a mistyped relation must be caught, not swallowed.

        Args:
            field_config: Field configuration dict.
            field_id: The owning field's id, used in error messages.

        Returns:
            A ``RelationSpec`` instance, or ``None`` if no ``relation:``
            block is present.

        Raises:
            TypeError: If the ``relation:`` or ``relation.target`` block is
                not a mapping.
            ValueError: If the block is present but does not parse into a
                valid ``RelationSpec``. The error names ``field_id``.
        """
        raw = field_config.get("relation")
        if not raw:
            return None
        if not isinstance(raw, dict):
            raise TypeError(f"Field {field_id!r}: 'relation' block must be a mapping")

        raw = dict(raw)
        target_raw = raw.pop("target", None)
        if not isinstance(target_raw, dict):
            raise TypeError(f"Field {field_id!r}: relation.target must be a mapping " "with 'namespace' and 'entity'")

        try:
            target = EntityRef(**target_raw)
            return RelationSpec(target=target, **raw)
        except Exception as exc:
            raise ValueError(f"Field {field_id!r}: invalid relation block: {exc}") from exc

    def _parse_constraints(self, field_config: dict[str, Any]) -> FieldConstraints | None:
        """Parse constraints from both new and legacy formats.

        New format: ``constraints: { min_length: 2, pattern: "..." }``
        Legacy format: ``validation: { min_length: 2, pattern: "..." }``

        Args:
            field_config: Field configuration dict.

        Returns:
            FieldConstraints instance or None.
        """
        kwargs: dict[str, Any] = {}

        # New-style constraints block
        constraints_data = field_config.get("constraints", {}) or {}
        if isinstance(constraints_data, dict):
            for key, value in constraints_data.items():
                if key in (
                    "min_length",
                    "max_length",
                    "min_value",
                    "max_value",
                    "step",
                    "pattern",
                    "pattern_message",
                    "min_items",
                    "max_items",
                    "allowed_mime_types",
                    "max_file_size_bytes",
                ):
                    kwargs[key] = value

        # Legacy validation block
        validation_data = field_config.get("validation", {}) or {}
        if isinstance(validation_data, dict):
            for key, value in validation_data.items():
                if key == "message":
                    continue
                mapped = _LEGACY_VALIDATION_MAP.get(key)
                if mapped and mapped not in kwargs:
                    kwargs[mapped] = value

        if not kwargs:
            return None
        return FieldConstraints(**kwargs)

    def _parse_options(self, field_config: dict[str, Any]) -> list[FieldOption] | None:
        """Parse options from 'options' or legacy 'choices' keys.

        Args:
            field_config: Field configuration dict.

        Returns:
            List of FieldOption or None.
        """
        # New-style: options list
        raw_options = field_config.get("options")
        # Legacy: choices list
        raw_choices = field_config.get("choices")
        source = raw_options or raw_choices
        if not source or not isinstance(source, list):
            return None

        options: list[FieldOption] = []
        for item in source:
            if isinstance(item, str):
                options.append(FieldOption(value=item, label=item))
            elif isinstance(item, dict):
                value = item.get("value", item.get("id", ""))
                label = self._parse_localized(item.get("label") or item.get("title") or value)
                desc = self._parse_localized(item.get("description"))
                options.append(
                    FieldOption(
                        value=str(value),
                        label=label,
                        description=desc,
                        disabled=item.get("disabled", False),
                        icon=item.get("icon"),
                    )
                )
        return options if options else None

    def _parse_dependency_rule(self, data: dict[str, Any]) -> DependencyRule | None:
        """Parse a depends_on block into a DependencyRule.

        Args:
            data: Dependency rule dict from YAML.

        Returns:
            DependencyRule instance or None.
        """
        if not isinstance(data, dict):
            return None

        conditions_data = data.get("conditions", [])
        conditions: list[FieldCondition] = []
        for cond in conditions_data:
            if isinstance(cond, dict):
                # FEAT-393: an empty/missing field_id used to silently
                # produce field_id="" — now a hard error, since a build-time
                # resolution pass (core.resolution.resolve_rule_references)
                # can no longer resolve a rule reference that was never real.
                field_id = cond.get("field_id")
                if not field_id:
                    raise ValueError("dependency condition is missing 'field_id'")
                op_str = str(cond.get("operator", "eq")).lower()
                try:
                    operator = ConditionOperator(op_str)
                except ValueError:
                    operator = ConditionOperator.EQ
                value = cond.get("value")
                conditions.append(
                    FieldCondition(
                        field_id=field_id,
                        operator=operator,
                        value=value,
                    )
                )

        if not conditions:
            return None

        logic = data.get("logic", "and")
        effect = data.get("effect", "show")

        # Parse inline operations (FEAT-234 — TASK-1523)
        operations: list[DependencyOperation] | None = None
        raw_ops = data.get("operations")
        if raw_ops and isinstance(raw_ops, list):
            parsed_ops = [self._parse_dependency_operation(op) for op in raw_ops if isinstance(op, dict)]
            parsed_ops = [o for o in parsed_ops if o is not None]
            operations = parsed_ops or None

        return DependencyRule(
            conditions=conditions,
            logic=logic,
            effect=effect,
            operations=operations,
        )

    def _parse_dependency_operation(self, data: dict[str, Any]) -> DependencyOperation | None:
        """Parse an operation block into a DependencyOperation (FEAT-234).

        Args:
            data: Operation dict from YAML.

        Returns:
            DependencyOperation instance or None.
        """
        if not isinstance(data, dict):
            return None
        op = data.get("op")
        operands = data.get("operands", [])
        target = data.get("target", "")
        options = data.get("options")
        if not op or not target:
            return None
        try:
            return DependencyOperation(
                op=op,
                operands=list(operands) if operands else [],
                target=target,
                options=options,
            )
        except Exception:  # noqa: BLE001
            return None

    def _parse_post_dependency(self, data: dict[str, Any]) -> PostDependency | None:
        """Parse a post_depends entry into a PostDependency (FEAT-234).

        Args:
            data: PostDependency dict from YAML.

        Returns:
            PostDependency instance or None.
        """
        if not isinstance(data, dict):
            return None
        target = data.get("target", "")
        effect = data.get("effect", "show")
        logic = data.get("logic", "and")
        if not target:
            return None

        # Parse optional conditions
        conditions: list[FieldCondition] | None = None
        raw_conds = data.get("conditions")
        if raw_conds and isinstance(raw_conds, list):
            parsed_conds = []
            for cond in raw_conds:
                if isinstance(cond, dict):
                    # FEAT-393: same hard-error rule as _parse_dependency_rule.
                    field_id = cond.get("field_id")
                    if not field_id:
                        raise ValueError("post_depends condition is missing 'field_id'")
                    op_str = str(cond.get("operator", "eq")).lower()
                    try:
                        operator = ConditionOperator(op_str)
                    except ValueError:
                        operator = ConditionOperator.EQ
                    value = cond.get("value")
                    parsed_conds.append(
                        FieldCondition(
                            field_id=field_id,
                            operator=operator,
                            value=value,
                        )
                    )
            conditions = parsed_conds or None

        # Parse optional operation (for set/calc effects)
        operation: DependencyOperation | None = None
        raw_op = data.get("operation")
        if raw_op and isinstance(raw_op, dict):
            operation = self._parse_dependency_operation(raw_op)

        try:
            return PostDependency(
                target=target,
                effect=effect,
                conditions=conditions,
                logic=logic,
                operation=operation,
            )
        except Exception:  # noqa: BLE001
            return None

    def _parse_submit_action(self, data: dict[str, Any]) -> SubmitAction | None:
        """Parse a submit action block.

        Args:
            data: Submit action dict from YAML.

        Returns:
            SubmitAction instance or None.
        """
        if not isinstance(data, dict):
            return None
        action_type = data.get("action_type", "tool_call")
        action_ref = data.get("action_ref", "")
        method = data.get("method", "POST")
        confirm_message = self._parse_localized(data.get("confirm_message"))
        return SubmitAction(
            action_type=action_type,
            action_ref=action_ref,
            method=method,
            confirm_message=confirm_message,
        )

    def _parse_localized(self, value: Any) -> LocalizedString | None:
        """Parse a value as a LocalizedString (str or dict).

        Args:
            value: Raw value from YAML (str, dict, or None).

        Returns:
            LocalizedString or None.
        """
        if value is None:
            return None
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            return {str(k): str(v) for k, v in value.items()}
        return str(value)

    def _has_constraints(self, constraints: FieldConstraints) -> bool:
        """Check if a FieldConstraints has any non-None values.

        Args:
            constraints: FieldConstraints to check.

        Returns:
            True if any constraint is set.
        """
        return any(v is not None for v in constraints.model_dump().values())


# Alias for API consistency
YAMLExtractor = YamlExtractor
