"""Upload policy shared by HTTP handlers accepting untrusted filenames."""

from typing import Any

from aiohttp import web


class SafeUploadMixin:
    """Keep client filenames as metadata, never as temporary storage paths."""

    async def handle_upload(
        self,
        request: web.Request | None = None,
        form_key: str | None = None,
        ext: str = ".csv",
        preserve_filenames: bool = True,
    ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
        """Parse uploads using independently allocated temporary files.

        Args:
            request: Request to parse; defaults to the handler's request.
            form_key: Optional file field filter.
            ext: Default suffix for a filename without an extension.
            preserve_filenames: Compatibility argument. Storage paths are always
                randomized; the original filename remains in ``file_name``.

        Returns:
            Uploaded file metadata grouped by field, and textual form fields.
        """
        return await super().handle_upload(
            request=request,
            form_key=form_key,
            ext=ext,
            preserve_filenames=False,
        )
