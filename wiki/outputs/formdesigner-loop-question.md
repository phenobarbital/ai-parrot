---
title: Loop Question
summary: Repeat a group of questions inside a form, driven by a button or by a number.
---

# Loop Question

## Purpose

A Loop asks the same group of questions several times in one submission. For example, "How many sales did you make?"
(3), then "Which item was sold?" and "Total sale value?" once for each sale. A condition cannot do this: it shows,
hides or requires a question that exists once and has one answer.

A Loop is not a new field type. It is an `ARRAY` field whose `item_template` is a `GROUP`, with a `repeat` block.

## Public API

- [`RepeatConfig`](ref:parrot_formdesigner.core.repeat) — how the group repeats
- [`RepeatNotSupportedError`](ref:parrot_formdesigner.core.repeat) — a channel that cannot fill a Loop
- [`EntryValidator`](ref:parrot_formdesigner.services.entry_validation) — validates the entries of an `ARRAY`

## Configuration & Parameters

| Key | Where | Meaning |
|---|---|---|
| `repeat.mode` | field | `button` (default): entries are added by hand. `number`: as many as an integer question says |
| `repeat.count_field_id` | field | The driving question. Required in `number` mode, refused in `button` mode |
| `repeat.count_field_uid` | field | The same question by its stable identity; set by `resolve_rule_references` and used first |
| `repeat.entry_label` | field | Name of one entry, e.g. "Sale". Falls back to the template's label |
| `constraints.max_items` | field | Maximum number of entries; 100 when not set, or `min_items` if that is higher |

`repeat` is accepted only on an `ARRAY` of `GROUP` with at least one child, without `relation`, and with no `ARRAY`
anywhere inside the template (there is no Loop inside a Loop).

Renaming the driving question or cloning the form keeps the Loop working, once the references are resolved.

The JSON Schema of a Loop carries `x-repeat` with these keys, and `maxItems` with the limit the server applies. There,
`count_field_id` is always the current name of the driving question. `JsonSchemaExtractor` does not read `x-repeat` back.

**For client authors.** Send the questions of a nested `GROUP` as keys of the entry itself, even though the JSON Schema
shows them under that `GROUP`. The root of a form works the same way.

## Usage Examples

A Loop driven by a number. Quote a label that holds `?` inside a `{...}` mapping.

```yaml
form_id: sales
title: Sales
sections:
  - section_id: main
    fields:
      - field_id: sales_count
        field_type: integer
        label: How many sales did you make?
      - field_id: sales
        field_type: array
        label: Sales
        repeat: {mode: number, count_field_id: sales_count, entry_label: Sale}
        constraints: {max_items: 20}
        item_template:
          field_id: sale
          field_type: group
          label: Sale
          children:
            - {field_id: item, field_type: text, label: "Which item was sold?", required: true}
            - {field_id: value, field_type: number, label: "Total sale value?", required: true}
```

A valid answer. The questions of an entry are the keys of that entry, including those of a nested `GROUP`:

```json
{"sales_count": 2, "sales": [{"item": "Printer", "value": 249}, {"item": "Ink", "value": 18}]}
```

This answer, where the second sale has no item:

```json
{"sales_count": 2, "sales": [{"item": "Printer", "value": 249}, {"value": 18}]}
```

is rejected with `422`:

```json
{"is_valid": false, "errors": {"sales[1].item": ["Sale 2: Which item was sold? is required"]}}
```

### Error keys

| Key | About |
|---|---|
| `sales` | The whole Loop: not a list, too many entries, or a count that does not match |
| `sales[1]` | An entry that is not an object |
| `sales[1].item` | One question of one entry |
| `names[0]` | A row of an `ARRAY` whose template is a single question |

Keys count from 0. Messages count from 1 and start with the entry name.

## Gotchas

**Count.** In `number` mode the number of entries must equal the driving answer, and no answer counts as 0.
`required` on the Loop is not enforced, because the number decides. The count is not checked when the driving
question or the Loop is hidden, nor when the driving answer is not a number (that question reports its own error).
A driving answer below 0 is an error of that question.
The count reads the driving answer as it is stored, so a JSON `2.7` on the integer question counts as 2.
In `button` mode a required Loop needs at least one entry.

**Values.** A Loop only accepts a list. The server never reorders, adds or drops entries. Stored answers are
converted to their type, and an empty answer is omitted. An object or a list sent to a text question is kept as sent. Keys that the template does not declare are kept, and the
unknown-fields policy does not see them. Entries are checked only after the `ARRAY` passes its own checks, so
`max_items` bounds the work.

**Limit.** Without `max_items`, a Loop accepts 100 entries (or `min_items`, if that is higher). So does a plain `ARRAY` whose rows hold a remote-response
question, because each row makes one outbound call. Any other `ARRAY` has no default limit.

**Partial save.** Saving a draft does not check the entries, nor their number: a half-filled entry is normal there. The
final submit checks everything.

**Conditions.** A condition inside an entry reads the answers of that entry, then the rest of the form. It never
reads another entry. A question hidden in an entry is not required there; if it arrives with a value, the value is
still validated. An effect on a question outside the entry (`post_depends` with `show`, `hide`, `require` or
`cascade_clear`) is accepted and does nothing.

**Refused by `check_schema`:**

- a driving question that is unknown, inside a repeated entry, not an integer, or declared after the Loop;
- a rule in an entry that points to a later question, to another Loop, or forms a cycle;
- `operations`, or `post_depends` with `set`, `calc` or `reload_options`, inside an entry;
- a Loop inside the template of a plain `ARRAY`;
- a rule on the template `GROUP` itself: put it on the Loop or on each question.

A flat condition outside a Loop cannot point into it. A grouped one is not checked: it never reads an
entry, and only matches if the client sends a root key with that name. Do not use it.

**Plain `ARRAY` fields.** Their rows are validated too: a blank required row or a wrong type is rejected. A single
value is still wrapped in a list. The rules inside their templates are not checked by `check_schema`. Relational
`ARRAY` fields (`relation.mode="embed"`) are neither checked nor changed.

**Channels.** HTML5, A2UI, PDF, Adaptive Card, Teams, Telegram and audio cannot fill a Loop. They refuse the form
with `RepeatNotSupportedError`; the HTTP routes answer `400`, and the Teams bot shows the reason. JSON Schema and XForms are not affected.

**Versions.** An older `parrot-formdesigner` rejects a form that carries `repeat`, so upgrade every server that
reads the forms before authoring a Loop.

## Related

- [Conditional Sections](formdesigner-conditional-sections.md) — the rules used inside an entry
- [Validation Audit Trail](formdesigner-validation-audit-trail.md) — the `field.entries` check
