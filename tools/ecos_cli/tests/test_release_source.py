import errno
import hashlib
import io
import json
import socket
import stat
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecos_cli import release_source as source  # noqa: E402


PREFIX = "ecos-embedded-sdk-3.2.1"
BASE = "https://github.com/openecos-projects/embedded-sdk/releases/download/v3.2.1"


def release(version="3.2.1", **kwargs):
    return {
        "tag_name": "v" + version,
        "prerelease": False,
        "draft": False,
        "assets": [
            {"name": f"ecos-embedded-sdk-{version}.zip"},
            {"name": "SHA256SUMS"},
        ],
        **kwargs,
    }


def bundle(*extra, **identity):
    manifest = {
        "sdk_id": "ecos-embedded-sdk", "sdk_version": "3.2.1",
        "channel": "release", **identity,
    }
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(PREFIX + "/", b"")
        archive.writestr(PREFIX + "/tools/sdk-manifest.json", json.dumps(manifest))
        for item in extra:
            archive.writestr(item, b"fixture")
    return stream.getvalue()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def response(data):
    body = io.BytesIO(data)
    body.headers = {"Content-Length": str(len(data))}
    return body


class ReleaseSourceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.archive = self.directory / "offline.zip"
        patch = mock.patch.object(urllib.request, "build_opener")
        self.opener = patch.start().return_value
        self.addCleanup(patch.stop)
        self.open = self.opener.open
        sleep = mock.patch.object(source.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def test_official_releases_filter_and_sort_across_pages(self):
        items = [
            release("3.2.1"), release("3.10.1"), release("3.10.1-rc.2"),
            release("3.10.1-rc.10", prerelease=True), release("3.11.1", prerelease=True),
            release("3.8.0", draft=True), release("4.0.0"), release("3.02.1"),
            release("3.7.1", assets=[{"name": "ecos-embedded-sdk-3.7.1.zip"}]),
            release("3.7.2", assets=[{"name": "SHA256SUMS"}]),
            release("3.7.3", assets=[]),
        ]
        first = json.dumps(items + [release("2.0.0")] * (100 - len(items))).encode()
        second = json.dumps([release("3.9.0"), release("3.2.1")]).encode()
        self.open.side_effect = [response(page) for page in (first, second, first, second)]
        self.assertEqual(
            [item["version"] for item in source.available_releases()],
            ["3.10.1", "3.9.0", "3.2.1"],
        )
        self.assertEqual(
            [item["version"] for item in source.available_releases(include_prerelease=True)],
            ["3.11.1", "3.10.1", "3.10.1-rc.10", "3.10.1-rc.2", "3.9.0", "3.2.1"],
        )
        self.assertEqual(
            self.open.call_args.args[0].full_url,
            "https://api.github.com/repos/openecos-projects/embedded-sdk/releases?per_page=100&page=2",
        )
        self.assertEqual(source.version_key("3.2.1+build"), source.version_key("3.2.1"))

    def test_metadata_is_bound_to_zip_and_selected_release(self):
        index = release()
        name = f"{PREFIX}.cli.json"
        index["assets"].append({"name": name, "browser_download_url": "https://invalid/"})
        record = source._release(index, False)
        data = {
            "format": 1, "sdk_id": "ecos-embedded-sdk", "sdk_version": "3.2.1",
            "cli_version": "3.1.3", "cli_schema": "1.0", "zip_sha256": "a" * 64,
        }

        def serve(payload, corrupt=False):
            body = json.dumps(payload).encode()
            sums = f"{'a' * 64}  {PREFIX}.zip\n{digest(body)}  {name}\n".encode()
            self.open.side_effect = [response(sums), response(body + b" " if corrupt else body)]

        self.assertIsNone(source.cli_metadata(source._release(release(), False)))
        self.open.assert_not_called()
        serve(data)
        self.assertEqual(source.cli_metadata(record), ("3.1.3", "1.0"))
        self.assertEqual(self.open.call_args.args[0].full_url, f"{BASE}/{name}")
        for key, value in (("zip_sha256", "0" * 64), ("sdk_version", "3.2.2"),
                           ("cli_schema", "1.1"), ("cli_version", "4.0.1"), ("format", True)):
            serve({**data, key: value})
            with self.subTest(key=key), self.assertRaises(source.ReleaseSourceError):
                source.cli_metadata(record)
        serve(data, corrupt=True)
        with self.assertRaisesRegex(source.ReleaseSourceError, "checksum"):
            source.cli_metadata(record)

    def test_official_download_uses_fixed_urls_and_verifies_hash(self):
        data = bundle(PREFIX + "/examples/hello/main.c")
        sums = f"{'0' * 64}  {PREFIX}.tar.gz\n{digest(data)}  {PREFIX}.zip\n".encode()
        self.open.side_effect = [
            response(json.dumps([release()]).encode()), response(sums), response(data),
        ]
        item = source.available_releases()[0]
        self.assertEqual(item["archive_url"], f"{BASE}/{PREFIX}.zip")
        self.assertEqual(item["checksums_url"], f"{BASE}/SHA256SUMS")
        with self.assertRaises(source.ReleaseSourceError):
            source.unpack_release({**item, "archive_url": "https://other.invalid"}, self.directory)
        self.assertEqual(self.open.call_count, 1)
        root = source.unpack_release(item, self.directory)
        self.assertEqual(root.name, PREFIX)
        self.assertEqual((root / "examples/hello/main.c").read_bytes(), b"fixture")
        self.assertEqual([c.args[0].full_url for c in self.open.call_args_list[1:]], [
            item["checksums_url"], item["archive_url"],
        ])
        for call in self.open.call_args_list:
            self.assertGreater(call.kwargs["timeout"], 0)

    def test_archive_size_and_progress_restart_from_zero_after_truncation(self):
        data = bundle()
        metadata = release()
        metadata["assets"][0]["size"] = len(data)
        for invalid in (True, 0, -1, "10", None):
            invalid_metadata = release()
            invalid_metadata["assets"][0]["size"] = invalid
            self.assertIsNone(source._release(invalid_metadata, False)["archive_size"])

        partial = response(data[:15])
        partial.headers = {}  # The release catalog still supplies the expected size.
        self.open.side_effect = [
            response(json.dumps([metadata]).encode()),
            response(f"{digest(data)}  {PREFIX}.zip\n".encode()), partial, response(data),
        ]
        item = source.available_releases()[0]
        self.assertEqual(item["archive_size"], len(data))
        progress = mock.Mock()
        root = source.unpack_release(item, self.directory, progress=progress)
        self.assertTrue((root / "tools/sdk-manifest.json").is_file())
        self.assertEqual(progress.call_args_list, [
            mock.call(received, len(data)) for received in (0, 15, 0, len(data))
        ])
        self.assertTrue(partial.closed)
        self.assertEqual(self.open.call_count, 4)
        self.sleep.assert_called_once_with(0.5)

    def test_retryable_network_errors_discard_stale_bytes_and_back_off(self):
        truncated = response(b"partial data")
        truncated.headers["Content-Length"] = "100"
        self.open.side_effect = [
            truncated, urllib.error.URLError(socket.timeout("timeout")), response(b"ok"),
        ]
        self.assertEqual(source._read(BASE, 100), b"ok")
        self.assertEqual(self.open.call_count, 3)
        self.assertEqual(self.sleep.call_args_list, [mock.call(0.5), mock.call(1.0)])

    def test_truncated_zip_exhausts_retries_and_leaves_no_staging_files(self):
        partials = [response(b"partial") for _ in range(3)]
        for stream in partials:
            stream.headers["Content-Length"] = "40"
        self.open.side_effect = [
            response(f"{'0'*64}  {PREFIX}.zip\n".encode()), *partials,
        ]
        with self.assertRaisesRegex(source.ReleaseNetworkError, "received 7 of 40"):
            source.unpack_release(source._release(release(), False), self.directory)
        self.assertEqual(self.open.call_count, 4)
        self.assertTrue(all(stream.closed for stream in partials))
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_connection_reset_mid_stream_starts_new_transfer_without_known_size(self):
        partial = response(b"")
        partial.read = mock.Mock(side_effect=[b"old data", ConnectionResetError()])
        complete = response(b"new")
        partial.headers = complete.headers = {}
        self.open.side_effect = [partial, complete]
        output = io.BytesIO()
        progress = mock.Mock()
        result = source._download(BASE, output, 100, progress=progress)
        self.assertEqual(result, digest(b"new"))
        self.assertEqual(output.getvalue(), b"new")
        self.assertEqual(progress.call_args_list, [
            mock.call(received, None) for received in (0, 8, 0, 3)
        ])
        self.sleep.assert_called_once_with(0.5)

    def test_http_retries_only_transient_errors_without_server_wait(self):
        self.open.side_effect = [
            urllib.error.HTTPError(BASE, 503, "unavailable", {}, None), response(b"ok"),
        ]
        self.assertEqual(source._read(BASE, 100), b"ok")
        self.sleep.assert_called_once_with(0.5)
        for status, headers in ((404, {}), (403, {}), (503, {"Retry-After": "180"})):
            with self.subTest(status=status):
                self.open.reset_mock()
                self.open.side_effect = urllib.error.HTTPError(BASE, status, "error", headers, None)
                with self.assertRaises(source.ReleaseNetworkError):
                    source._read(BASE, 100)
                self.assertEqual(self.open.call_count, 1)

    def test_http_error_closes_only_an_attached_stream(self):
        missing = urllib.error.HTTPError(BASE, 503, "no response body", {}, None)
        # Newer interpreters replace None with an empty BytesIO, unlike Python 3.9.
        missing.fp = None
        missing.close = mock.Mock(side_effect=AssertionError("no response stream"))
        stream = io.BytesIO(b"unavailable")
        actual = urllib.error.HTTPError(BASE, 503, "unavailable", {}, stream)
        self.open.side_effect = [missing, actual, response(b"ok")]
        self.assertEqual(source._read(BASE, 100), b"ok")
        self.assertTrue(stream.closed)
        missing.close.assert_not_called()

    def test_integrity_and_content_length_errors_do_not_retry(self):
        for header in ("-1", "invalid", "1", "3"):
            self.open.reset_mock()
            stream = response(b"xyz")
            stream.headers["Content-Length"] = header
            self.open.side_effect = [response(f"{'0'*64}  {PREFIX}.zip\n".encode()), stream]
            item = source._release(release(), False)
            with self.subTest(header=header), self.assertRaises(source.ReleaseSourceError) as error:
                source.unpack_release(item, self.directory)
            self.assertNotIsInstance(error.exception, source.ReleaseNetworkError)
            self.assertEqual(self.open.call_count, 2)
            self.assertEqual(list(self.directory.iterdir()), [])
        self.sleep.assert_not_called()

    def test_disk_full_does_not_retry_or_retain_staging_files(self):
        data = bundle()
        item = source._release(release(), False)
        for failure in ("stage", "extract"):
            with self.subTest(failure=failure):
                self.open.reset_mock()
                self.open.side_effect = [
                    response(f"{digest(data)}  {PREFIX}.zip\n".encode()), response(data),
                ]
                no_space = OSError(errno.ENOSPC, "disk full")
                if failure == "stage":
                    staged = io.BytesIO()
                    staged.write = mock.Mock(side_effect=no_space)
                    fail = mock.patch.object(source.tempfile, "TemporaryFile", return_value=staged)
                else:
                    fail = mock.patch.object(source.shutil, "copyfileobj", side_effect=no_space)
                with fail, self.assertRaisesRegex(source.ReleaseSourceError, "disk space") as error:
                    source.unpack_release(item, self.directory)
                self.assertNotIsInstance(error.exception, source.ReleaseNetworkError)
                self.assertEqual(self.open.call_count, 2)
                self.assertEqual(list(self.directory.iterdir()), [])
        self.sleep.assert_not_called()

    def test_missing_duplicate_or_invalid_checksum_is_rejected_before_zip(self):
        self.open.return_value = response(json.dumps([release()]).encode())
        item = source.available_releases()[0]
        line = f"{'0' * 64}  {PREFIX}.zip\n"
        for text in ("", line * 2, line.replace("zip", "tar.gz"), line[2:]):
            with self.subTest(text=text):
                self.open.return_value = response(text.encode())
                with self.assertRaisesRegex(source.ReleaseSourceError, "SHA256SUMS"):
                    source.unpack_release(item, self.directory)
        self.assertEqual(self.open.call_count, 5)

    def test_redirect_policy_network_errors_and_size_limits(self):
        redirect = source._AssetRedirect()
        request = urllib.request.Request(BASE + "/SHA256SUMS")
        allowed = "https://release-assets.githubusercontent.com/github-production-release-asset/a"
        self.assertEqual(
            redirect.redirect_request(request, None, 302, "", {}, allowed).full_url, allowed
        )
        for url in (
            "http://release-assets.githubusercontent.com/x", "file:///tmp/archive",
            "https://release-assets.githubusercontent.com.example.org/x",
            "https://user@objects.githubusercontent.com/x",
        ):
            with self.subTest(url=url), self.assertRaises(source.ReleaseSourceError):
                redirect.redirect_request(request, None, 302, "", {}, url)
        self.open.side_effect = TimeoutError()
        with self.assertRaises(source.ReleaseNetworkError):
            source.available_releases()
        self.open.side_effect = None
        self.open.return_value = response(b"not JSON")
        with self.assertRaises(source.ReleaseSourceError):
            source.available_releases()
        for headers in ({}, {"Content-Length": "5"}):
            self.open.return_value = response(b"12345")
            self.open.return_value.headers = headers
            with self.assertRaisesRegex(source.ReleaseSourceError, "size limit"):
                source._read(request.full_url, 4)

    def test_offline_checks_digest_then_zip_and_manifest_without_network(self):
        data = bundle()
        self.archive.write_bytes(data)
        root = source.load_local_release(self.archive, digest(data).upper(), self.directory)
        self.assertTrue((root / "tools/sdk-manifest.json").is_file())
        for expected in ("missing", "0" * 64):
            with self.assertRaisesRegex(source.ReleaseSourceError, "SHA-256"):
                source.load_local_release(self.archive, expected, self.directory)
        unsupported = zipfile.ZipInfo(PREFIX + "/unsupported")
        unsupported.extract_version = 99
        for invalid in (
            b"invalid", bundle(unsupported), bundle(sdk_version="3.2.2"), bundle(channel="development"),
            bundle(sdk_id="other"),
        ):
            self.archive.write_bytes(invalid)
            with self.assertRaises(source.ReleaseSourceError):
                source.load_local_release(self.archive, digest(invalid), self.directory)
        self.open.assert_not_called()

    def test_rejects_unsafe_zip_members_and_removes_partial_output(self):
        link = zipfile.ZipInfo(PREFIX + "/link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for member in (
            link, "/absolute", "D:/drive", "other/file", PREFIX + "/../../escape",
            PREFIX + r"/..\bad", PREFIX + "/file:stream", PREFIX + "/CON.txt",
            PREFIX + "/.. /escape", PREFIX + "/tools/SDK-MANIFEST.JSON",
        ):
            with self.subTest(member=member):
                data = bundle(member)
                self.archive.write_bytes(data)
                with self.assertRaises(source.ReleaseSourceError):
                    source.load_local_release(self.archive, digest(data), self.directory)
                self.assertEqual(list(self.directory.iterdir()), [self.archive])

    def test_archive_and_expansion_limits(self):
        data = bundle()
        self.archive.write_bytes(data)
        for setting in ("_ARCHIVE_LIMIT", "_MEMBER_LIMIT", "_EXTRACT_LIMIT"):
            with self.subTest(limit=setting), mock.patch.object(source, setting, 1):
                with self.assertRaises(source.ReleaseSourceError):
                    source.load_local_release(self.archive, digest(data), self.directory)
                self.assertEqual(list(self.directory.iterdir()), [self.archive])


if __name__ == "__main__":
    unittest.main()
