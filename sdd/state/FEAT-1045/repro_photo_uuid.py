import asyncio
import uuid

import jsonschema
import parrot_formdesigner
from pydantic import ValidationError

from parrot_formdesigner.core.file_envelope import FileEnvelope
from parrot_formdesigner.core.schema import FormField, FormSchema, FormSection
from parrot_formdesigner.core.types import FieldType
from parrot_formdesigner.renderers.jsonschema import FILE_ENVELOPE_SCHEMA
from parrot_formdesigner.services.validators import FormValidator

print("installed from", parrot_formdesigner.__file__)
u = str(uuid.uuid4())
base = dict(filename="a.jpg", content_type="image/jpeg", size=10, blob_ref="s3://b/k", checksum="sha256:ab")
env = dict(base, photo_uuid=u)

try:
    FileEnvelope(**env)
    print("R1 model accepts photo_uuid")
except ValidationError as e:
    print("R1 model rejects:", e.errors()[0]["type"], e.errors()[0]["loc"])

try:
    jsonschema.validate(env, FILE_ENVELOPE_SCHEMA)
    print("R2 schema accepts")
except jsonschema.ValidationError as e:
    print("R2 schema rejects:", e.message)

form = FormSchema(
    form_id="f",
    title="t",
    sections=[
        FormSection(
            section_id="s",
            title="s",
            fields=[
                FormField(field_id="img", field_type=FieldType.IMAGE, label="img"),
                FormField(field_id="dz", field_type=FieldType.IMAGE_DROPZONE, label="dz"),
                FormField(field_id="mu", field_type=FieldType.MULTI_UPLOAD, label="mu"),
                FormField(field_id="fi", field_type=FieldType.FILE, label="fi"),
            ],
        )
    ],
)
data = {"img": env, "dz": [env, dict(env, photo_uuid="not-a-uuid")], "mu": [env], "fi": env}
r = asyncio.run(FormValidator().validate(form, data))
print("R3 valid:", r.is_valid, "errors:", r.errors)
sd = r.sanitized_data
print(
    "R3 round-trip:",
    {k: (sd[k].get("photo_uuid") if isinstance(sd[k], dict) else [i.get("photo_uuid") for i in sd[k]]) for k in data},
)
legacy = {"name": "a.jpg", "type": "image/jpeg", "size": 1, "dataUrl": "data:x", "photo_uuid": u}
r2 = asyncio.run(
    FormValidator().validate(
        form, {"dz": legacy, "mu": [{"answer": "x", "blob_ref": "r", "display": "d", "photo_uuid": u}]}
    )
)
print("R4 legacy:", r2.is_valid, r2.sanitized_data)
