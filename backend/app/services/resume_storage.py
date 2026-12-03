import asyncio
import hashlib
import os
import re
import secrets
import zipfile
from pathlib import Path
from typing import Protocol

from fastapi import UploadFile

from app.core.config import settings


class ResumeStorageError(Exception):
    pass


class InvalidResumeFile(ResumeStorageError):
    pass


class ResumeTooLarge(ResumeStorageError):
    pass


class ResumeStorage(Protocol):
    async def store_upload(self, upload: UploadFile, file_format: str) -> tuple[str, int, str]: ...
    async def read(self, storage_key: str) -> bytes: ...
    async def delete(self, storage_key: str) -> None: ...


class LocalPrivateStorage:
    """Private local implementation; object keys are generated internally and never paths."""

    _KEY_PATTERN = re.compile(r"^[a-f0-9]{64}\.(?:pdf|docx)$")
    _CHUNK_SIZE = 64 * 1024

    def __init__(self, root: Path | None = None):
        self.root = (root or settings.RESUME_STORAGE_DIR).expanduser().resolve()

    async def _ensure_root(self) -> None:
        try:
            await asyncio.to_thread(self.root.mkdir, parents=True, exist_ok=True, mode=0o700)
            await asyncio.to_thread(os.chmod, self.root, 0o700)
        except OSError as exc:
            raise ResumeStorageError("Private resume storage is unavailable") from exc

    def _path_for_key(self, storage_key: str) -> Path:
        if not self._KEY_PATTERN.fullmatch(storage_key):
            raise ValueError("Invalid internal storage key")
        path = self.root / storage_key
        if path.parent.resolve() != self.root:
            raise ValueError("Invalid internal storage key")
        return path

    async def store_upload(self, upload: UploadFile, file_format: str) -> tuple[str, int, str]:
        if file_format not in {"pdf", "docx"}:
            raise InvalidResumeFile("Only PDF and DOCX resumes are supported")
        await self._ensure_root()
        storage_key = f"{secrets.token_hex(32)}.{file_format}"
        temporary_path = self.root / f".{secrets.token_hex(32)}.part"
        final_path = self._path_for_key(storage_key)
        handle = None
        size = 0
        digest = hashlib.sha256()
        try:
            first_chunk = await upload.read(self._CHUNK_SIZE)
            if not first_chunk:
                raise InvalidResumeFile("The uploaded file is empty")
            expected_signature = b"%PDF-" if file_format == "pdf" else b"PK\x03\x04"
            if not first_chunk.startswith(expected_signature):
                raise InvalidResumeFile("File contents do not match the selected file format")

            handle = await asyncio.to_thread(temporary_path.open, "xb")
            chunk = first_chunk
            while chunk:
                size += len(chunk)
                if size > settings.RESUME_MAX_UPLOAD_SIZE_BYTES:
                    raise ResumeTooLarge("Resume exceeds the configured upload size limit")
                digest.update(chunk)
                await asyncio.to_thread(handle.write, chunk)
                chunk = await upload.read(self._CHUNK_SIZE)
            await asyncio.to_thread(handle.flush)
            await asyncio.to_thread(os.fsync, handle.fileno())
            await asyncio.to_thread(handle.close)
            handle = None
            await asyncio.to_thread(os.chmod, temporary_path, 0o600)

            if file_format == "docx":
                await asyncio.to_thread(self._validate_docx_package, temporary_path)
            await asyncio.to_thread(os.replace, temporary_path, final_path)
            return storage_key, size, digest.hexdigest()
        except Exception as exc:
            if handle is not None:
                await asyncio.to_thread(handle.close)
            await asyncio.to_thread(temporary_path.unlink, missing_ok=True)
            if isinstance(exc, OSError):
                raise ResumeStorageError("Private resume storage is unavailable") from exc
            raise

    @staticmethod
    def _validate_docx_package(path: Path) -> None:
        try:
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                if len(entries) > 5000:
                    raise InvalidResumeFile("DOCX archive contains too many entries")
                if sum(entry.file_size for entry in entries) > settings.RESUME_MAX_UNCOMPRESSED_SIZE_BYTES:
                    raise InvalidResumeFile("DOCX document expands beyond the configured safety limit")
                names = set(archive.namelist())
                if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                    raise InvalidResumeFile("The uploaded DOCX file is not a valid Word document")
        except zipfile.BadZipFile as exc:
            raise InvalidResumeFile("The uploaded DOCX file is corrupt") from exc

    async def read(self, storage_key: str) -> bytes:
        path = self._path_for_key(storage_key)
        try:
            return await asyncio.to_thread(path.read_bytes)
        except FileNotFoundError as exc:
            raise FileNotFoundError("Stored resume is unavailable") from exc
        except OSError as exc:
            raise ResumeStorageError("Private resume storage is unavailable") from exc

    async def delete(self, storage_key: str) -> None:
        path = self._path_for_key(storage_key)
        try:
            await asyncio.to_thread(path.unlink, missing_ok=True)
        except OSError as exc:
            raise ResumeStorageError("Private resume storage is unavailable") from exc


resume_storage: ResumeStorage = LocalPrivateStorage()
