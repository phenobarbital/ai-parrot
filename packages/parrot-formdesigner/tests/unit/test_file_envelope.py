"""Unit tests for FileEnvelope, UPLOAD_FIELD_TYPES, is_single_cardinality."""

import json

import pytest
from pydantic import ValidationError

from parrot_formdesigner.core.file_envelope import (
    FileEnvelope,
    UPLOAD_FIELD_TYPES,
    is_single_cardinality,
)
from parrot_formdesigner.core.types import FieldType


class TestFileEnvelope:
    def test_required_fields(self):
        env = FileEnvelope(filename="report.pdf", content_type="application/pdf", size=1024)
        assert env.filename == "report.pdf"
        assert env.content_type == "application/pdf"
        assert env.size == 1024

    def test_optional_fields_default_none(self):
        env = FileEnvelope(filename="x.txt", content_type="text/plain", size=0)
        assert env.blob_ref is None
        assert env.data_url is None
        assert env.thumbnail_url is None
        assert env.checksum is None

    def test_extra_forbid(self):
        with pytest.raises(ValidationError):
            FileEnvelope(filename="x", content_type="text/plain", size=0, unknown="bad")

    def test_size_ge_zero(self):
        with pytest.raises(ValidationError):
            FileEnvelope(filename="x", content_type="text/plain", size=-1)

    def test_full_envelope(self):
        env = FileEnvelope(
            filename="photo.jpg",
            content_type="image/jpeg",
            size=45000,
            blob_ref="s3://bucket/key",
            data_url="data:image/jpeg;base64,/9j/...",
            thumbnail_url="/thumb/abc",
            checksum="sha256:abc123",
        )
        assert env.blob_ref == "s3://bucket/key"

    VALID_UUID = "9ced0b6f-9ff1-4ac8-849f-f392597dc84e"

    def test_photo_uuid_accepted(self):
        env = FileEnvelope(filename="a.jpg", content_type="image/jpeg", size=1, photo_uuid=self.VALID_UUID)
        dumped = env.model_dump()
        assert dumped["photo_uuid"] == self.VALID_UUID
        assert json.loads(json.dumps(dumped))["photo_uuid"] == self.VALID_UUID

    def test_photo_uuid_uppercase_kept_as_sent(self):
        upper = self.VALID_UUID.upper()
        env = FileEnvelope(filename="a.jpg", content_type="image/jpeg", size=1, photo_uuid=upper)
        assert env.model_dump()["photo_uuid"] == upper
        assert env.model_dump(mode="json")["photo_uuid"] == upper

    def test_photo_uuid_defaults_none(self):
        env = FileEnvelope(filename="a.jpg", content_type="image/jpeg", size=1)
        assert env.photo_uuid is None

    @pytest.mark.parametrize(
        "bad",
        ["not-a-uuid", "{9ced0b6f-9ff1-4ac8-849f-f392597dc84e}", "9ced0b6f9ff14ac8849ff392597dc84e"],
    )
    def test_photo_uuid_malformed_rejected(self, bad):
        with pytest.raises(ValidationError):
            FileEnvelope(filename="a.jpg", content_type="image/jpeg", size=1, photo_uuid=bad)


class TestUploadFieldTypes:
    def test_contains_exactly_four(self):
        assert UPLOAD_FIELD_TYPES == frozenset(
            {
                FieldType.FILE,
                FieldType.IMAGE,
                FieldType.IMAGE_DROPZONE,
                FieldType.MULTI_UPLOAD,
            }
        )

    def test_is_frozenset(self):
        assert isinstance(UPLOAD_FIELD_TYPES, frozenset)


class TestIsSingleCardinality:
    @pytest.mark.parametrize("ft", [FieldType.FILE, FieldType.IMAGE])
    def test_single(self, ft):
        assert is_single_cardinality(ft) is True

    @pytest.mark.parametrize("ft", [FieldType.IMAGE_DROPZONE, FieldType.MULTI_UPLOAD])
    def test_multi(self, ft):
        assert is_single_cardinality(ft) is False
