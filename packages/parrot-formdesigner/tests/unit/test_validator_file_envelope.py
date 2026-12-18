"""Unit tests for the validator's dual-read FileEnvelope coercer (FEAT-460)."""

import pytest

from parrot_formdesigner.core.schema import FormField
from parrot_formdesigner.core.types import FieldType
from parrot_formdesigner.services.validators import FormValidator


@pytest.fixture
def validator() -> FormValidator:
    return FormValidator()


def _field(field_type: FieldType) -> FormField:
    return FormField(field_id="upload", field_type=field_type, label={"en": "Upload"})


class TestCoerceFileLegacy:
    @pytest.mark.asyncio
    async def test_string_value_accepted(self, validator: FormValidator):
        """Legacy string value for FILE passes through unchanged."""
        errors = await validator.validate_field(_field(FieldType.FILE), "https://example.com/a.pdf")
        assert errors == []

    @pytest.mark.asyncio
    async def test_envelope_dict_accepted(self, validator: FormValidator):
        """FileEnvelope dict for FILE is validated and accepted."""
        envelope = {
            "filename": "report.pdf",
            "content_type": "application/pdf",
            "size": 1024,
            "blob_ref": "temp://x",
            "data_url": None,
            "thumbnail_url": None,
            "checksum": None,
        }
        errors = await validator.validate_field(_field(FieldType.FILE), envelope)
        assert errors == []


class TestCoerceImageLegacy:
    @pytest.mark.asyncio
    async def test_string_value_accepted(self, validator: FormValidator):
        """Legacy string value for IMAGE passes through unchanged."""
        errors = await validator.validate_field(_field(FieldType.IMAGE), "data:image/png;base64,AA==")
        assert errors == []

    @pytest.mark.asyncio
    async def test_envelope_dict_accepted(self, validator: FormValidator):
        """FileEnvelope dict for IMAGE is validated and accepted."""
        envelope = {
            "filename": "photo.jpg",
            "content_type": "image/jpeg",
            "size": 45000,
            "blob_ref": "temp://y",
            "data_url": None,
            "thumbnail_url": None,
            "checksum": None,
        }
        errors = await validator.validate_field(_field(FieldType.IMAGE), envelope)
        assert errors == []


class TestCoerceDropzoneLegacy:
    @pytest.mark.asyncio
    async def test_legacy_shape_mapped(self, validator: FormValidator):
        """Legacy {name,type,size,dataUrl} mapped to FileEnvelope fields."""
        legacy = {"name": "photo.jpg", "type": "image/jpeg", "size": 45000, "dataUrl": "data:image/jpeg;base64,AA=="}
        result = await validator.validate(_one_field_form(FieldType.IMAGE_DROPZONE), {"upload": legacy})
        assert result.is_valid, result.errors
        sanitized = result.sanitized_data["upload"]
        assert sanitized["filename"] == "photo.jpg"
        assert sanitized["content_type"] == "image/jpeg"
        assert sanitized["size"] == 45000
        assert sanitized["data_url"] == "data:image/jpeg;base64,AA=="
        assert sanitized["blob_ref"] is None

    @pytest.mark.asyncio
    async def test_envelope_dict_accepted(self, validator: FormValidator):
        """FileEnvelope dict for IMAGE_DROPZONE accepted directly."""
        envelope = {
            "filename": "photo.jpg",
            "content_type": "image/jpeg",
            "size": 45000,
            "blob_ref": "temp://z",
            "data_url": None,
            "thumbnail_url": None,
            "checksum": None,
        }
        errors = await validator.validate_field(_field(FieldType.IMAGE_DROPZONE), envelope)
        assert errors == []

    @pytest.mark.asyncio
    async def test_incomplete_legacy_still_errors(self, validator: FormValidator):
        """Incomplete legacy dropzone dict still reports missing keys (no regression)."""
        errors = await validator.validate_field(_field(FieldType.IMAGE_DROPZONE), {"name": "x"})
        assert errors


class TestCoerceMultiUploadLegacy:
    @pytest.mark.asyncio
    async def test_legacy_list_mapped(self, validator: FormValidator):
        """Legacy [{answer,blob_ref,display}] mapped to FileEnvelopes."""
        legacy = [{"answer": "result", "blob_ref": "s3://bucket/key", "display": "photo.jpg"}]
        result = await validator.validate(_one_field_form(FieldType.MULTI_UPLOAD), {"upload": legacy})
        assert result.is_valid, result.errors
        sanitized = result.sanitized_data["upload"][0]
        assert sanitized["filename"] == "photo.jpg"
        assert sanitized["blob_ref"] == "s3://bucket/key"
        assert sanitized["content_type"] == "application/octet-stream"
        assert sanitized["size"] == 0

    @pytest.mark.asyncio
    async def test_envelope_list_accepted(self, validator: FormValidator):
        """List of FileEnvelope dicts accepted directly."""
        envelope = [
            {
                "filename": "a.jpg",
                "content_type": "image/jpeg",
                "size": 100,
                "blob_ref": "temp://a",
                "data_url": None,
                "thumbnail_url": None,
                "checksum": None,
            }
        ]
        errors = await validator.validate_field(_field(FieldType.MULTI_UPLOAD), envelope)
        assert errors == []

    @pytest.mark.asyncio
    async def test_incomplete_legacy_still_errors(self, validator: FormValidator):
        """Incomplete legacy multi-upload item still reports missing keys (no regression)."""
        errors = await validator.validate_field(_field(FieldType.MULTI_UPLOAD), [{"answer": "a1"}])
        assert errors


class TestValidateEnvelope:
    @pytest.mark.asyncio
    async def test_missing_filename_error(self, validator: FormValidator):
        """FileEnvelope dict without 'filename' → validation error."""
        envelope = {"content_type": "application/pdf", "size": 1024}
        errors = await validator.validate_field(_field(FieldType.FILE), envelope)
        assert errors

    @pytest.mark.asyncio
    async def test_missing_content_type_error(self, validator: FormValidator):
        """FileEnvelope dict without 'content_type' → validation error."""
        envelope = {"filename": "a.pdf", "size": 1024}
        errors = await validator.validate_field(_field(FieldType.IMAGE), envelope)
        assert errors

    @pytest.mark.asyncio
    async def test_missing_size_error(self, validator: FormValidator):
        """FileEnvelope dict without 'size' → validation error."""
        envelope = {"filename": "a.pdf", "content_type": "application/pdf"}
        errors = await validator.validate_field(_field(FieldType.FILE), envelope)
        assert errors


def _one_field_form(field_type: FieldType):
    from parrot_formdesigner.core.schema import FormSchema, FormSection

    return FormSchema(
        form_id="t",
        title={"en": "T"},
        sections=[FormSection(section_id="s", fields=[_field(field_type)])],
    )


VALID_UUID = "9ced0b6f-9ff1-4ac8-849f-f392597dc84e"
_ENV = {"filename": "a.jpg", "content_type": "image/jpeg", "size": 1, "blob_ref": "s3://b/k"}


class TestPhotoUuid:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("pu", [VALID_UUID, VALID_UUID.upper(), None])
    async def test_photo_uuid_round_trip_all_upload_types(self, validator: FormValidator, pu):
        env = {**_ENV, "photo_uuid": pu}
        cases = [
            (FieldType.FILE, env),
            (FieldType.IMAGE, env),
            (FieldType.IMAGE_DROPZONE, env),
            (FieldType.IMAGE_DROPZONE, [env]),
            (FieldType.MULTI_UPLOAD, [env]),
        ]
        for ft, value in cases:
            result = await validator.validate(_one_field_form(ft), {"upload": value})
            assert result.is_valid, (ft, result.errors)
            assert result.sanitized_data["upload"] == value

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bad", ["not-a-uuid", 123, {}, "{" + VALID_UUID + "}", VALID_UUID + "\n"])
    async def test_photo_uuid_malformed_rejected_submit(self, validator: FormValidator, bad):
        env = {**_ENV, "photo_uuid": bad}
        for ft in (FieldType.FILE, FieldType.IMAGE, FieldType.IMAGE_DROPZONE):
            result = await validator.validate(_one_field_form(ft), {"upload": env})
            assert not result.is_valid
            assert any("photo_uuid must be a UUID" in e for e in result.errors["upload"])
        for ft in (FieldType.IMAGE_DROPZONE, FieldType.MULTI_UPLOAD):
            result = await validator.validate(_one_field_form(ft), {"upload": [_ENV, env]})
            assert not result.is_valid
            assert any("item 1 photo_uuid must be a UUID" in e for e in result.errors["upload"])

    @pytest.mark.asyncio
    async def test_photo_uuid_absent_unchanged(self, validator: FormValidator):
        result = await validator.validate(_one_field_form(FieldType.FILE), {"upload": dict(_ENV)})
        assert result.is_valid
        assert "photo_uuid" not in result.sanitized_data["upload"]

    def test_legacy_mappers_carry_photo_uuid(self):
        from parrot_formdesigner.services.validators import (
            _map_legacy_dropzone,
            _map_legacy_multi_upload_item,
        )

        drop = {"name": "a.png", "type": "image/png", "size": 1, "dataUrl": "data:x"}
        multi = {"answer": "data:y", "blob_ref": "s3://b/k", "display": "a"}
        assert _map_legacy_dropzone({**drop, "photo_uuid": VALID_UUID})["photo_uuid"] == VALID_UUID
        assert _map_legacy_multi_upload_item({**multi, "photo_uuid": VALID_UUID})["photo_uuid"] == VALID_UUID
        assert "photo_uuid" not in _map_legacy_dropzone(drop)
        assert "photo_uuid" not in _map_legacy_multi_upload_item(multi)

    @pytest.mark.asyncio
    async def test_legacy_shape_malformed_photo_uuid_rejected(self, validator: FormValidator):
        drop = {"name": "a.png", "type": "image/png", "size": 1, "dataUrl": "data:x", "photo_uuid": "not-a-uuid"}
        result = await validator.validate(_one_field_form(FieldType.IMAGE_DROPZONE), {"upload": drop})
        assert not result.is_valid
        assert any("photo_uuid must be a UUID" in e for e in result.errors["upload"])

        multi = [{"answer": "data:y", "blob_ref": "s3://b/k", "display": "a", "photo_uuid": "not-a-uuid"}]
        result = await validator.validate(_one_field_form(FieldType.MULTI_UPLOAD), {"upload": multi})
        assert not result.is_valid
        assert any("item 0 photo_uuid must be a UUID" in e for e in result.errors["upload"])
