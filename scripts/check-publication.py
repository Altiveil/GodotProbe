"""Verify the Git index and, optionally, the locally built GitHub release assets."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import zipfile
import zlib


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "scripts/release-manifest.json"
README_SCREENSHOT = "docs/screenshots/godotprobe.png"
SOURCE_LIMIT = 2 * 1024 * 1024
LICENSE_NAME = r"(?:LICEN[CS]E|COPYING|NOTICE|PATENTS)[A-Za-z0-9._-]*"


def git(*args, input=None):
    return subprocess.run(["git", "-C", str(ROOT), *args], input=input,
                          stdout=subprocess.PIPE, check=True).stdout


def verify_readme_screenshot(content):
    signature = b"\x89PNG\r\n\x1a\n"
    if not content.startswith(signature):
        raise ValueError("README screenshot must be a PNG")
    position = len(signature)
    has_pixels = False
    while position + 12 <= len(content):
        length, kind = struct.unpack_from(">I4s", content, position)
        start = position + 8
        end = start + length
        if end + 4 > len(content):
            break
        expected_crc, = struct.unpack_from(">I", content, end)
        if zlib.crc32(content[position + 4:end]) != expected_crc:
            raise ValueError("Invalid PNG chunk checksum in README screenshot")
        if position == len(signature):
            if kind != b"IHDR" or length != 13:
                raise ValueError("Missing PNG image header in README screenshot")
            width, height = struct.unpack_from(">II", content, start)
            if not (1 <= width <= 4096 and 1 <= height <= 4096):
                raise ValueError("README screenshot exceeds the allowed PNG dimensions")
        elif kind == b"IDAT":
            has_pixels |= length > 0
        elif kind == b"IEND" and length == 0 and end + 4 == len(content) and has_pixels:
            return
        else:
            raise ValueError("Unexpected PNG chunk or metadata in README screenshot")
        position = end + 4
    raise ValueError("Truncated README screenshot")


def check_inventory(actual, manifest):
    """Require build inputs and audit optional documentation only when present."""
    required = {
        ".gitignore", "LICENSE", "explorer.py", MANIFEST,
        "scripts/build-release.ps1", "scripts/check-publication.py",
        *manifest["runtime_sources"],
        *(f"desktop/{name}" for name in manifest["go_sources"]),
        *(f"desktop/frontend/{name}" for name in manifest["frontend_sources"]),
    }
    optional = {"CHANGELOG.md", "README.md", "README.en.md", "shiyou.md", README_SCREENSHOT}
    allowed = (
        r"\.github/workflows/[A-Za-z0-9_-]+\.ya?ml",
        r"desktop/[a-z0-9_]+_test\.go",
        r"docs/[^/.][^/]*\.md",
        r"tests/(?:(?:test|verify)_[a-z0-9_]+\.py|frontend\.test\.cjs)",
    )
    for path in sorted(actual - required - optional):
        if not any(re.fullmatch(pattern, path) for pattern in allowed):
            raise ValueError(f"Publication path is outside the source allowlist: {path}")
    if absent := required - actual:
        raise ValueError(f"Required source files missing from Git: {', '.join(sorted(absent))}")


def read_index():
    blobs = {}
    for raw in git("ls-files", "--stage", "-z").split(b"\0"):
        if not raw:
            continue
        metadata, raw_path = raw.split(b"\t", 1)
        mode, oid, stage = metadata.split()
        path = raw_path.decode("utf-8")
        if mode not in (b"100644", b"100755") or stage != b"0" or path.casefold() in blobs:
            raise ValueError(f"Non-regular, conflicting or case-duplicate Git entry: {path}")
        blobs[path.casefold()] = (path, oid)
    if MANIFEST not in blobs:
        raise ValueError("Stage the release manifest and the source files before checking")

    manifest = json.loads(git("cat-file", "blob", blobs[MANIFEST][1].decode("ascii")))
    check_inventory({path for path, _ in blobs.values()}, manifest)

    requests = list(blobs.values())
    object_ids = b"\n".join(oid for _, oid in requests) + b"\n"
    headers = git("cat-file", "--batch-check", input=object_ids).splitlines()
    for (path, oid), header in zip(requests, headers, strict=True):
        identity, kind, raw_size = header.split()
        size = int(raw_size)
        if identity != oid or kind != b"blob" or size > SOURCE_LIMIT:
            raise ValueError(f"Unexpected Git blob identity, type or size: {path}")
    batch = io.BytesIO(git("cat-file", "--batch", input=object_ids))
    source = {}
    for (path, _), header in zip(requests, headers, strict=True):
        if batch.readline().rstrip(b"\n") != header:
            raise ValueError(f"Git changed while reading {path}")
        size = int(header.rsplit(b" ", 1)[1])
        content = batch.read(size)
        if batch.read(1) != b"\n":
            raise ValueError(f"Invalid Git blob delimiter: {path}")
        if path == README_SCREENSHOT:
            verify_readme_screenshot(content)
        else:
            if b"\0" in content:
                raise ValueError(f"Expected a text source file: {path}")
            content.decode("utf-8-sig")
        source[path] = content
    return manifest, source


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def bundle_zip(binary):
    if len(binary) < 64 or binary[:2] != b"MZ":
        raise ValueError("Release executable is not a Windows PE image")
    offset = struct.unpack_from("<I", binary, 60)[0]
    if binary[offset:offset + 6] != b"PE\0\0\x64\x86":
        raise ValueError("Release executable is not a Windows x64 PE image")
    header = b"PK\x05\x06"
    position = binary.rfind(header)
    while position >= 0:
        if position + 22 <= len(binary):
            comment = struct.unpack_from("<H", binary, position + 20)[0]
            try:
                archive = zipfile.ZipFile(io.BytesIO(binary[:position + 22 + comment]))
            except zipfile.BadZipFile:
                pass
            else:
                if "desktop_worker.py" in archive.namelist():
                    return archive
                archive.close()
        position = binary.rfind(header, 0, position)
    raise ValueError("Standalone runtime archive not found")


def verify_bundle(exe, python_archive, manifest, source):
    binary = exe.read_bytes()
    for name in manifest["frontend_sources"]:
        path = f"desktop/frontend/{name}"
        content = source[path]
        lf = content.replace(b"\r\n", b"\n")
        if all(candidate not in binary for candidate in (content, lf, lf.replace(b"\n", b"\r\n"))):
            raise ValueError(f"Compiled frontend is missing the staged asset: {path}")
    build = subprocess.check_output(["go", "version", "-m", str(exe)], text=True, encoding="utf-8")
    if "production,standalone" not in build or "GOOS=windows" not in build or "GOARCH=amd64" not in build:
        raise ValueError("Unexpected Go build settings for release")
    modules = [re.sub(r"[^A-Za-z0-9._@-]", "_", f"{name}@{version}") for name, version
               in re.findall(r"^\s+dep\s+(\S+)\s+(\S+)", build, re.M)]
    official = python_archive.read_bytes()
    if sha256(official) != manifest["python_sha256"]:
        raise ValueError("Official Python archive SHA-256 mismatch")

    fixed = {
        "LICENSE", "THIRD_PARTY_NOTICES.txt", "licenses/Go.txt",
        *manifest["runtime_sources"],
        *(f"python/{name}" for name in manifest["python_files"]),
        f'python/{manifest["python_path_file"]}',
    }
    with bundle_zip(binary) as archive, zipfile.ZipFile(io.BytesIO(official)) as upstream:
        entries = archive.infolist()
        names = {item.filename for item in entries}
        if len({name.casefold() for name in names}) != len(entries) or any(
            item.is_dir() or stat.S_ISLNK(item.external_attr >> 16) for item in entries
        ):
            raise ValueError("Runtime ZIP contains a directory, link or duplicate entry")
        if sum(item.file_size for item in entries) > 128 * 1024 * 1024:
            raise ValueError("Runtime ZIP exceeds the standalone extractor's size limit")
        if missing := fixed - names:
            raise ValueError(f"Runtime ZIP is missing {', '.join(sorted(missing))}")
        for name in names - fixed - {"licenses/Go-PATENTS.txt"}:
            if not any(re.fullmatch(f"licenses/{re.escape(module)}-{LICENSE_NAME}", name) for module in modules):
                raise ValueError(f"Unexpected archived file: {name}")
        for module in modules:
            if not any(re.fullmatch(f"licenses/{re.escape(module)}-(?:LICEN[CS]E|COPYING).*", name) for name in names):
                raise ValueError(f"Linked Go module lacks its license: {module}")
        for name in ("LICENSE", *manifest["runtime_sources"]):
            if archive.read(name).replace(b"\r\n", b"\n") != source[name].replace(b"\r\n", b"\n"):
                raise ValueError(f"Bundled file differs from Git: {name}")
        for name in manifest["python_files"]:
            if archive.read(f"python/{name}") != upstream.read(name):
                raise ValueError(f"Embedded Python member differs from the official archive: {name}")
        search_path = archive.read(f'python/{manifest["python_path_file"]}').decode("ascii")
        if search_path.splitlines() != [manifest["python_stdlib"], ".", ".."]:
            raise ValueError("Unexpected embedded Python import path")

        licenses = ["LICENSE", "THIRD_PARTY_NOTICES.txt", "python/LICENSE.txt"]
        licenses.extend(sorted((name for name in names if name.startswith("licenses/")), key=str.casefold))
        expected_notice = "".join(f"===== {name} =====\n{archive.read(name).decode('utf-8-sig').rstrip()}\n\n"
                                  for name in licenses)
        expected_notice = expected_notice.replace("\r\n", "\n")
        if exe.with_name("LICENSES.txt").read_text(encoding="utf-8-sig") != expected_notice:
            raise ValueError("Release license sidecar differs from the embedded notices")
    if exe.with_name("SHA256SUMS.txt").read_text(encoding="ascii").strip() != f"{sha256(binary)}  {exe.name}":
        raise ValueError("Release checksum sidecar differs from the executable")
    print(f"Release verified: {len(names)} runtime files, {len(modules)} Go modules, SHA-256 {sha256(binary)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--python-archive", type=Path)
    args = parser.parse_args()
    if bool(args.exe) != bool(args.python_archive):
        parser.error("--exe and --python-archive must be supplied together")
    try:
        manifest, source = read_index()
        print(f"Git index verified: {len(source)} files")
        if args.exe:
            verify_bundle(args.exe, args.python_archive, manifest, source)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Publication check failed: {error}\n")


if __name__ == "__main__":
    main()
