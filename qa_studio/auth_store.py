from __future__ import annotations

import json
import os
import sys
import tempfile
import uuid
import ctypes
from ctypes import wintypes
from pathlib import Path
from typing import Protocol


MAGIC = b"QA-AUTH-STATE-v1\x00"


class AuthStateError(RuntimeError):
    pass


class StateProtector(Protocol):
    def protect(self, value: bytes) -> bytes: ...

    def unprotect(self, value: bytes) -> bytes: ...


class DPAPIProtector:
    class _DataBlob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    def _api(self):
        if sys.platform != "win32":
            raise AuthStateError("Encrypted authentication state is supported only on Windows in this release.")
        try:
            crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        except (AttributeError, OSError) as exc:
            raise AuthStateError("Windows DPAPI support is unavailable; authentication state was not saved.") from exc
        blob_pointer = ctypes.POINTER(self._DataBlob)
        crypt32.CryptProtectData.argtypes = [
            blob_pointer,
            wintypes.LPCWSTR,
            blob_pointer,
            wintypes.LPVOID,
            wintypes.LPVOID,
            wintypes.DWORD,
            blob_pointer,
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        crypt32.CryptUnprotectData.argtypes = [
            blob_pointer,
            ctypes.POINTER(wintypes.LPWSTR),
            blob_pointer,
            wintypes.LPVOID,
            wintypes.LPVOID,
            wintypes.DWORD,
            blob_pointer,
        ]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
        kernel32.LocalFree.restype = wintypes.HLOCAL
        return crypt32, kernel32

    @classmethod
    def _blob(cls, value: bytes):
        buffer = ctypes.create_string_buffer(value)
        blob = cls._DataBlob(
            len(value),
            ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
        )
        return blob, buffer

    def protect(self, value: bytes) -> bytes:
        crypt32, kernel32 = self._api()
        source, source_buffer = self._blob(value)
        destination = self._DataBlob()
        try:
            success = crypt32.CryptProtectData(
                ctypes.byref(source),
                "Autonomous QA Studio auth state",
                None,
                None,
                None,
                0,
                ctypes.byref(destination),
            )
            if not success:
                raise ctypes.WinError(ctypes.get_last_error())
            return ctypes.string_at(destination.pbData, destination.cbData)
        except Exception as exc:
            raise AuthStateError("Windows DPAPI could not encrypt authentication state.") from exc
        finally:
            if destination.pbData:
                kernel32.LocalFree(destination.pbData)
            del source_buffer

    def unprotect(self, value: bytes) -> bytes:
        crypt32, kernel32 = self._api()
        source, source_buffer = self._blob(value)
        destination = self._DataBlob()
        description = wintypes.LPWSTR()
        try:
            success = crypt32.CryptUnprotectData(
                ctypes.byref(source),
                ctypes.byref(description),
                None,
                None,
                None,
                0,
                ctypes.byref(destination),
            )
            if not success:
                raise ctypes.WinError(ctypes.get_last_error())
            return ctypes.string_at(destination.pbData, destination.cbData)
        except Exception as exc:
            raise AuthStateError("Windows DPAPI could not decrypt authentication state.") from exc
        finally:
            if description:
                kernel32.LocalFree(description)
            if destination.pbData:
                kernel32.LocalFree(destination.pbData)
            del source_buffer


class AuthStateStore:
    def __init__(self, root: Path, protector: StateProtector | None = None):
        self.root = root.resolve()
        self.protector = protector or DPAPIProtector()

    @staticmethod
    def _identifier(value: str) -> str:
        try:
            return str(uuid.UUID(value))
        except (ValueError, TypeError, AttributeError) as exc:
            raise AuthStateError("Application and authentication profile IDs must be UUIDs.") from exc

    def _path(self, application_id: str, profile_id: str) -> Path:
        app_id = self._identifier(application_id)
        auth_profile_id = self._identifier(profile_id)
        return self.root / app_id / f"{auth_profile_id}.json.dpapi"

    def exists(self, application_id: str, profile_id: str) -> bool:
        return self._path(application_id, profile_id).is_file()

    def write(self, application_id: str, profile_id: str, state: dict) -> Path:
        path = self._path(application_id, profile_id)
        try:
            payload = json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            encrypted = self.protector.protect(payload)
        except AuthStateError:
            raise
        except (TypeError, ValueError) as exc:
            raise AuthStateError("Authentication state is not valid JSON data.") from exc
        if not encrypted:
            raise AuthStateError("Authentication state encryption returned no data.")
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_path = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(MAGIC)
                file.write(encrypted)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp_path, path)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
        return path

    def read(self, application_id: str, profile_id: str) -> dict:
        path = self._path(application_id, profile_id)
        try:
            encrypted_file = path.read_bytes()
        except OSError as exc:
            raise AuthStateError("Encrypted authentication state is unavailable.") from exc
        if not encrypted_file.startswith(MAGIC):
            raise AuthStateError("Authentication state is not in the supported encrypted format.")
        try:
            payload = self.protector.unprotect(encrypted_file[len(MAGIC) :])
            state = json.loads(payload.decode("utf-8"))
        except AuthStateError:
            raise
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
            raise AuthStateError("Encrypted authentication state is invalid or could not be decrypted.") from exc
        if not isinstance(state, dict):
            raise AuthStateError("Encrypted authentication state must contain a JSON object.")
        return state

    def delete(self, application_id: str, profile_id: str) -> None:
        path = self._path(application_id, profile_id)
        try:
            path.unlink(missing_ok=True)
            if path.parent.exists() and not any(path.parent.iterdir()):
                path.parent.rmdir()
        except OSError as exc:
            raise AuthStateError("Authentication state could not be removed.") from exc
