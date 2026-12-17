"""Discover official ECOS releases and unpack checksum-verified SDK archives."""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import re
import shutil
import socket
import stat
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from http.client import HTTPException, IncompleteRead
from pathlib import Path
from typing import Any, BinaryIO, Callable, Optional
from urllib.parse import quote, urlsplit

from . import __schema_version__, __version__
from .sdk_manifest import MANIFEST_RELATIVE_PATH, SDK_VERSION_PATTERN


_REPOSITORY = "openecos-projects/embedded-sdk"
_RELEASES = f"https://api.github.com/repos/{_REPOSITORY}/releases"
_DOWNLOADS = f"https://github.com/{_REPOSITORY}/releases/download"
_ASSET_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
_SDK_ID = "ecos-embedded-sdk"
_DOWNLOAD_ATTEMPTS = 3
DownloadProgress = Callable[[int, Optional[int]], None]
_ARCHIVE_LIMIT = 128 * 1024 * 1024
_EXTRACT_LIMIT = 512 * 1024 * 1024
_MEMBER_LIMIT = 50000
_DIGEST = re.compile(r"[0-9a-fA-F]{64}")
_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])", re.I)


class ReleaseSourceError(RuntimeError):
    """An SDK release or its integrity information is invalid or unavailable."""


class ReleaseNetworkError(ReleaseSourceError):
    """GitHub release metadata or assets could not be retrieved."""


def version_key(version: str) -> tuple:
    """Order SDK 3.x versions by numeric core and SemVer prerelease precedence."""
    if (
        not isinstance(version, str) or len(version) > 128
        or not version.startswith("3.") or not SDK_VERSION_PATTERN.fullmatch(version)
        or version.endswith(".") or ".." in version
    ):
        raise ReleaseSourceError(f"invalid SDK 3.x release version: {version!r}")
    core, _, suffix = version.partition("+")[0].partition("-")
    parts = tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in suffix.split(".") if part
    )
    return (*map(int, core.split(".")), not suffix, parts)


def _assets(version: str) -> tuple[str, str, str]:
    version_key(version)
    name = f"{_SDK_ID}-{version}.zip"
    base = f"{_DOWNLOADS}/v{quote(version)}"
    return name, f"{base}/{quote(name)}", f"{base}/SHA256SUMS"


def _archive_source(url: str) -> tuple[str, Optional[str]]:
    """Only the ZIP can come from a mirror. Discovery and digests stay official."""
    mirror = os.environ.get("ECOS_SDK_MIRROR")
    if not mirror:
        return url, None
    # Never echo an invalid URL, which could contain a token or credentials.
    invalid = "ECOS_SDK_MIRROR must be an HTTPS base URL without credentials, query or fragment"
    if not re.fullmatch(
        r"https://(?:[a-zA-Z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]{1,5})?"
        r"(?:/[a-zA-Z0-9._~-]+)*/?", mirror
    ):
        raise ReleaseSourceError(invalid)
    try:
        base = urlsplit(mirror)
        if (
            not base.hostname or not base.hostname.strip(".") or base.port == 0
            or ".." in base.hostname or any(p in (".", "..") for p in base.path.split("/"))
        ):
            raise ReleaseSourceError(invalid)
    except ValueError as exc:
        raise ReleaseSourceError(invalid) from exc
    return mirror.rstrip("/") + url.removeprefix(_DOWNLOADS), base.netloc


class _AssetRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 3

    def __init__(self, mirror: Optional[str] = None):
        super().__init__()
        self.mirror = mirror

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        permitted = (
            target.netloc.lower() == self.mirror.lower() if self.mirror else
            not req.full_url.startswith(_RELEASES) and target.netloc in _ASSET_HOSTS
        )
        if target.scheme != "https" or not permitted:
            raise ReleaseSourceError("refusing unexpected SDK release redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _copy(
    source: BinaryIO, output: BinaryIO, limit: int, *,
    length: Optional[int] = None, progress: Optional[DownloadProgress] = None,
    digest: Any = None, received: int = 0,
) -> str:
    if digest is None:
        digest = hashlib.sha256()
    if progress and not received:
        progress(0, length)
    while True:
        chunk = source.read(min(65536, limit - received + 1))
        if not chunk:
            break
        received += len(chunk)
        if received > limit:
            raise ReleaseSourceError("SDK release data exceeds size limit")
        if length is not None and received > length:
            raise ReleaseSourceError("SDK download exceeds the advertised length")
        digest.update(chunk)
        try:
            if output.write(chunk) != len(chunk):
                raise ReleaseSourceError("incomplete write while staging SDK release")
        except OSError as exc:
            raise _staging_error(exc) from exc
        if progress:
            progress(received, length)
    if length is not None and received != length:
        raise ConnectionError(f"truncated SDK download: received {received} of {length} bytes")
    return digest.hexdigest()


def _staging_error(exc: OSError) -> ReleaseSourceError:
    if exc.errno == errno.ENOSPC:
        return ReleaseSourceError("insufficient disk space to stage SDK release")
    return ReleaseSourceError(f"cannot stage SDK release: {exc}")


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        # Respect server-requested pauses instead of retrying too early.
        return (
            exc.code in (408, 500, 502, 503, 504)
            and not (exc.headers or {}).get("Retry-After")
        )
    if isinstance(exc, urllib.error.URLError):
        exc = exc.reason
    if isinstance(exc, socket.gaierror):
        return exc.errno == socket.EAI_AGAIN
    # Python 3.9 still has a separate socket.timeout type.
    return isinstance(exc, (TimeoutError, socket.timeout, ConnectionError, IncompleteRead))


def _content_length(response: Any, limit: int) -> Optional[int]:
    header = response.headers.get("Content-Length")
    if header is None:
        return None
    if not re.fullmatch(r"[0-9]{1,20}", header):
        raise ReleaseSourceError("invalid SDK download Content-Length")
    length = int(header)
    if length > limit:
        raise ReleaseSourceError("SDK release data exceeds size limit")
    return length


def _download(
    url: str, output: BinaryIO, limit: int, *,
    expected_size: Optional[int] = None, progress: Optional[DownloadProgress] = None,
    archive: bool = False,
) -> str:
    if expected_size is not None and expected_size > limit:
        raise ReleaseSourceError("SDK release data exceeds size limit")
    url, mirror = _archive_source(url) if archive else (url, None)
    opener = urllib.request.build_opener(_AssetRedirect(mirror))
    length = expected_size
    digest = hashlib.sha256()
    offset = 0
    for attempt in range(1, _DOWNLOAD_ATTEMPTS + 1):
        request = urllib.request.Request(url, headers={"User-Agent": "ecos-embedded-sdk"})
        if offset:
            request.add_header("Range", f"bytes={offset}-")
        try:
            with opener.open(request, timeout=30) as response:
                size = _content_length(response, limit)
                status = getattr(response, "status", 200)
                content_range = response.headers.get("Content-Range")
                if status == 206:
                    # Only append the exact suffix of this command's staged ZIP.
                    if (
                        not offset or length is None
                        or content_range != f"bytes {offset}-{length - 1}/{length}"
                        or (size is not None and size != length - offset)
                    ):
                        raise ReleaseSourceError("invalid SDK download Content-Range")
                elif status == 200 and content_range is None:
                    if expected_size is not None and size not in (None, expected_size):
                        raise ReleaseSourceError("SDK ZIP size differs from release metadata")
                    length = expected_size if size is None else size
                    if offset:
                        # The server ignored Range. Never join a full body to the prefix.
                        _rewind(output)
                        digest = hashlib.sha256()
                        offset = 0
                else:
                    raise ReleaseSourceError("unexpected SDK download response or Content-Range")
                return _copy(
                    response, output, limit, length=length, progress=progress,
                    digest=digest, received=offset,
                )
        except (OSError, HTTPException, ValueError) as exc:
            # Python 3.9 leaves HTTPError's file wrapper uninitialized for fp=None.
            if isinstance(exc, urllib.error.HTTPError) and exc.fp is not None:
                exc.close()
            if attempt == _DOWNLOAD_ATTEMPTS or not _retryable(exc):
                raise ReleaseNetworkError(
                    f"cannot download SDK release from {url} (attempt {attempt}): {exc}"
                ) from exc
        # Metadata and streams of unknown length always restart from scratch.
        try:
            offset = output.tell() if archive else 0
        except OSError as exc:
            raise _staging_error(exc) from exc
        if not offset or length is None or offset >= length:
            _rewind(output)
            digest = hashlib.sha256()
            offset = 0
        time.sleep(0.5 * 2 ** (attempt - 1))


def _rewind(output: BinaryIO) -> None:
    try:
        output.seek(0)
        output.truncate()
    except OSError as exc:
        raise _staging_error(exc) from exc


def _read(url: str, limit: int) -> bytes:
    output = io.BytesIO()
    _download(url, output, limit)
    return output.getvalue()


def _release(item: Any, include_prerelease: bool) -> Optional[dict[str, Any]]:
    if not isinstance(item, dict) or item.get("draft"):
        return None
    tag = item.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v3."):
        return None
    version = tag[1:]
    try:
        name, archive_url, checksums_url = _assets(version)
    except ReleaseSourceError:
        return None
    prerelease = bool(item.get("prerelease") or "-" in version.partition("+")[0])
    if prerelease and not include_prerelease:
        return None
    assets = item.get("assets")
    if not isinstance(assets, list):
        return None
    uploaded = [
        asset for asset in assets
        if isinstance(asset, dict) and asset.get("state", "uploaded") == "uploaded"
    ]
    archives = [asset for asset in uploaded if asset.get("name") == name]
    if len(archives) != 1 or sum(asset.get("name") == "SHA256SUMS" for asset in uploaded) != 1:
        return None
    size = archives[0].get("size")
    metadata_name = name.removesuffix(".zip") + ".cli.json"
    metadata_count = sum(asset.get("name") == metadata_name for asset in uploaded)
    if metadata_count > 1:
        raise ReleaseSourceError(f"duplicate CLI metadata for {version}")
    # Never follow arbitrary download URLs from the API response.
    return {
        "version": version, "tag": tag, "prerelease": prerelease,
        "archive_url": archive_url, "checksums_url": checksums_url,
        "archive_size": size if type(size) is int and size > 0 else None,
        "has_cli_metadata": metadata_count == 1,
    }


def available_releases(*, include_prerelease: bool = False) -> list[dict[str, Any]]:
    """List complete official SDK 3.x releases, newest version first."""
    releases = {}
    for page in range(1, 11):
        data = _read(f"{_RELEASES}?per_page=100&page={page}", 4 * 1024 * 1024)
        try:
            items = json.loads(data)
        except (ValueError, RecursionError) as exc:
            raise ReleaseSourceError("invalid GitHub release metadata") from exc
        if not isinstance(items, list):
            raise ReleaseSourceError("expected a GitHub release list")
        for item in items:
            release = _release(item, include_prerelease)
            if release:
                releases[release["version"]] = release
        if len(items) < 100:
            break
    else:
        raise ReleaseSourceError("GitHub release list exceeds page limit")
    return [releases[key] for key in sorted(releases, key=version_key, reverse=True)]


def _checksum_record(data: bytes, name: str) -> str:
    try:
        lines = data.decode("ascii").splitlines()
    except UnicodeDecodeError as exc:
        raise ReleaseSourceError("invalid SDK SHA256SUMS encoding") from exc
    records = (line.partition("  ") for line in lines)
    values = [checksum for checksum, _, filename in records if filename == name]
    if len(values) != 1 or not _DIGEST.fullmatch(values[0]):
        raise ReleaseSourceError(f"expected one SHA256SUMS entry for {name}")
    return values[0]


def _checksum(url: str, name: str) -> str:
    return _checksum_record(_read(url, 65536), name)


def cli_metadata(release: dict[str, Any]) -> Optional[tuple[str, str]]:
    """Check a small release asset. Older releases require inspecting the ZIP."""
    if not release.get("has_cli_metadata"):
        return None
    version = release["version"]
    archive, url, sums = _assets(version)
    name = archive.removesuffix(".zip") + ".cli.json"
    records = _read(sums, 65536)
    expected = _checksum_record(records, name)
    archive_sha = _checksum_record(records, archive)
    raw = _read(url.removesuffix(".zip") + ".cli.json", 16384)
    if hashlib.sha256(raw).hexdigest() != expected.lower():
        raise ReleaseSourceError("CLI metadata checksum mismatch")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ReleaseSourceError("invalid CLI release metadata") from exc
    if (not isinstance(data, dict) or type(data.get("format")) is not int
            or data["format"] != 1 or data.get("sdk_id") != _SDK_ID
            or data.get("sdk_version") != version or data.get("zip_sha256") != archive_sha.lower()
            or data.get("cli_schema") != __schema_version__
            or not isinstance(data.get("cli_version"), str)
            or not data["cli_version"].startswith(__version__.split(".")[0] + ".")):
        raise ReleaseSourceError("incompatible CLI metadata or mismatched release")
    return data["cli_version"], data["cli_schema"]


def _member_path(member: zipfile.ZipInfo, prefix: str) -> tuple[str, ...]:
    # orig_filename preserves NUL and backslashes that zipfile can normalize away.
    name = member.orig_filename
    parts = name.removesuffix("/").split("/")
    mode = stat.S_IFMT(member.external_attr >> 16)
    if (
        len(parts) > 100 or parts[0] != prefix or (len(parts) == 1 and not member.is_dir())
        or mode not in (0, stat.S_IFDIR if member.is_dir() else stat.S_IFREG)
        or member.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or member.flag_bits & 1
        or member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
        or re.search(r'[\x00-\x1f\\:<>|"?*]', name)
        or any(
            not part or part.endswith((".", " "))
            or _RESERVED.fullmatch(part.partition(".")[0].rstrip())
            for part in parts
        )
    ):
        raise ReleaseSourceError(f"unsafe SDK ZIP member: {name!r}")
    return tuple(parts)


def _extract(bundle: zipfile.ZipFile, directory: Path, version: Optional[str]) -> Path:
    members = bundle.infolist()
    if not members or len(members) > _MEMBER_LIMIT:
        raise ReleaseSourceError("invalid SDK ZIP member count")
    if sum(member.file_size for member in members) > _EXTRACT_LIMIT:
        raise ReleaseSourceError("SDK ZIP exceeds extraction size limit")
    if version is None:
        prefix = members[0].orig_filename.partition("/")[0]
        version = prefix.removeprefix(f"{_SDK_ID}-")
        version_key(version)
    prefix = f"{_SDK_ID}-{version}"
    seen = set()
    for member in members:
        parts = _member_path(member, prefix)
        key = tuple(part.casefold() for part in parts)
        if key in seen:
            raise ReleaseSourceError(f"duplicate SDK ZIP member: {member.filename!r}")
        seen.add(key)
        target = directory.joinpath(*parts)
        if member.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with bundle.open(member) as source, target.open("xb") as output:
            shutil.copyfileobj(source, output)
        if member.external_attr >> 16 & 0o111:
            target.chmod(0o755)

    root = directory / prefix
    path = root / MANIFEST_RELATIVE_PATH
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ReleaseSourceError("missing or oversized SDK release manifest")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(manifest, dict) or manifest.get("sdk_id") != _SDK_ID
        or manifest.get("sdk_version") != version or manifest.get("channel") != "release"
    ):
        raise ReleaseSourceError("SDK release manifest does not match its archive")
    return root


def _unpack(
    directory: Path, expected: str, *, archive: Optional[Path] = None,
    version: Optional[str] = None, expected_size: Optional[int] = None,
    progress: Optional[DownloadProgress] = None,
) -> Path:
    if not isinstance(expected, str) or not _DIGEST.fullmatch(expected):
        raise ReleaseSourceError("expected a 64-digit SHA-256 checksum")
    try:
        with tempfile.TemporaryFile(dir=directory, buffering=0) as staged:
            if archive is not None:
                if not archive.is_file():
                    raise ReleaseSourceError(f"SDK ZIP file does not exist: {archive}")
                with archive.open("rb") as source:
                    actual = _copy(source, staged, _ARCHIVE_LIMIT)
            else:
                assert version is not None
                actual = _download(
                    _assets(version)[1], staged, _ARCHIVE_LIMIT,
                    expected_size=expected_size, progress=progress, archive=True,
                )
            if actual != expected.lower():
                raise ReleaseSourceError("SDK ZIP SHA-256 checksum mismatch")
            with zipfile.ZipFile(staged) as bundle:
                destination = Path(tempfile.mkdtemp(prefix="ecos-release-", dir=directory))
                try:
                    return _extract(bundle, destination, version)
                except BaseException:
                    shutil.rmtree(destination, ignore_errors=True)
                    raise
    except OSError as exc:
        raise _staging_error(exc) from exc
    except (
        ValueError, EOFError, RecursionError, NotImplementedError,
        zipfile.BadZipFile, zlib.error,
    ) as exc:
        raise ReleaseSourceError(f"cannot unpack SDK release: {exc}") from exc


def unpack_release(
    release: dict[str, Any], directory: Path, *, progress: Optional[DownloadProgress] = None,
) -> Path:
    """Download and verify an official SDK ZIP within a caller-owned temporary directory."""
    version = release.get("version")
    name, url, sums = _assets(version)
    if (
        release.get("tag") != f"v{version}" or release.get("archive_url") != url
        or release.get("checksums_url") != sums
    ):
        raise ReleaseSourceError("invalid official SDK release URL or tag")
    return _unpack(
        directory, _checksum(sums, name), version=version,
        expected_size=release.get("archive_size"), progress=progress,
    )


def load_local_release(archive: Path, sha256: str, directory: Path) -> Path:
    """Import a local release using an independently supplied SHA-256 checksum."""
    return _unpack(directory, sha256, archive=archive)
