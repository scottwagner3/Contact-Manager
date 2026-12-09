"""Build the reviewed Python binding against pinned SQLCipher and OpenSSL sources."""

import argparse
import hashlib
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SOURCES = {
    "binding": (
        "https://codeload.github.com/coleifer/sqlcipher3/tar.gz/refs/tags/0.6.5",
        "d942f76b2a60bc5a78659b57df862dbfc1d7b6ebf23a4ad0a61319dbeefd649b",
    ),
    "sqlcipher": (
        "https://codeload.github.com/sqlcipher/sqlcipher/tar.gz/refs/tags/v4.21.0",
        "d5dbdde14020dcfaf30467b76481d3ea69abfd587197ada3faa56da85749895e",
    ),
    "openssl": (
        "https://github.com/openssl/openssl/releases/download/openssl-3.5.10/openssl-3.5.10.tar.gz",
        "809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03",
    ),
}
WINDOWS = sys.platform == "win32"


def unpack(name: str, cache: Path, destination: Path) -> Path:
    url, expected = SOURCES[name]
    archive = cache / f"{name}.tar.gz"
    if not archive.exists():
        with urllib.request.urlopen(url, timeout=60) as response:
            payload = response.read()
        if hashlib.sha256(payload).hexdigest() != expected:
            raise ValueError(f"Upstream source digest mismatch for {name}")
        archive.write_bytes(payload)
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError(f"Cached source digest mismatch for {name}")
        source.seek(0)
        with tarfile.open(fileobj=source, mode="r:gz") as tar:
            tar.extractall(destination, filter="data")
    return next(destination.iterdir())


def run(directory: Path, *command: str) -> None:
    subprocess.run(command, cwd=directory, check=True)


def build_amalgamation(source: Path) -> None:
    if WINDOWS:
        run(source, "nmake", "/nologo", "/f", "Makefile.msc", "sqlite3.c")
    else:
        run(source, "sh", "configure", "--disable-shared", "--disable-readline")
        run(source, "make", "-s", "-j2", "sqlite3.c")


def build_crypto(source: Path) -> Path:
    targets = {
        ("Linux", "x86_64"): "linux-x86_64",
        ("Linux", "aarch64"): "linux-aarch64",
        ("Darwin", "x86_64"): "darwin64-x86_64-cc",
        ("Darwin", "arm64"): "darwin64-arm64-cc",
        ("Windows", "AMD64"): "VC-WIN64A",
        ("Windows", "ARM64"): "VC-WIN64-ARM",
    }
    target = targets.get((platform.system(), platform.machine()))
    if not target:
        raise RuntimeError("This platform has no configured native build target.")
    flags = [] if WINDOWS else ["-fPIC"]
    run(source, "perl", "Configure", target, "no-shared", "no-tests", "no-module", "no-asm", *flags)
    if WINDOWS:
        run(source, "nmake", "/nologo", "/s", "build_libs")
        return source / "libcrypto.lib"
    run(source, "make", "-s", "-j4", "build_libs")
    return source / "libcrypto.a"


def build_binding(binding: Path, sqlcipher: Path, openssl: Path, library: Path) -> None:
    # Use upstream binding sources with the new amalgamation. An explicit archive
    # path keeps the linker from selecting a different system crypto provider.
    for filename in ("sqlite3.c", "sqlite3.h"):
        shutil.copyfile(sqlcipher / filename, binding / "vendor" / filename)
    windows_libs = ["ws2_32", "gdi32", "advapi32", "crypt32", "user32", "bcrypt"]
    link_flags = ["-Wl,--exclude-libs,ALL"] if sys.platform == "linux" else []
    macros = [
        ("MODULE_NAME", '"sqlcipher3.dbapi2"'), ("SQLITE_HAS_CODEC", "1"),
        ("SQLITE_EXTRA_INIT", "sqlcipher_extra_init"),
        ("SQLITE_EXTRA_SHUTDOWN", "sqlcipher_extra_shutdown"),
        ("SQLITE_TEMP_STORE", "3"), ("SQLITE_THREADSAFE", "1"), ("SQLITE_USE_URI", "1"),
        ("SQLITE_OMIT_LOAD_EXTENSION", "1"), ("HAVE_STDINT_H", "1"),
    ]
    setup = f"""from glob import glob
from setuptools import Extension, setup

setup(
    name="sqlcipher3",
    version="0.6.5+contactmanager.1",
    packages=["sqlcipher3"],
    ext_modules=[Extension(
        "sqlcipher3._sqlite3",
        sources=sorted(glob("src/*.c")) + ["vendor/sqlite3.c"],
        define_macros={macros!r},
        include_dirs=["src", "vendor", {str(openssl / "include")!r}],
        extra_objects=[{str(library)!r}],
        libraries={windows_libs if WINDOWS else ["m"]!r},
        extra_link_args={link_flags!r},
    )],
)
"""
    (binding / "setup.py").write_text(setup, encoding="utf-8")
    (binding / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools==82.0.1"]\n'
        'build-backend = "setuptools.build_meta"\n', encoding="utf-8",
    )
    # Include notices alongside any locally built wheel.
    shutil.copyfile(sqlcipher / "LICENSE.md", binding / "LICENSE-SQLCipher")
    shutil.copyfile(openssl / "LICENSE.txt", binding / "LICENSE-OpenSSL")
    run(binding, sys.executable, "-m", "pip", "install", "--no-build-isolation", "--no-deps", ".")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-cache", type=Path, default=Path(".native-sources"))
    args = parser.parse_args()
    cache = args.source_cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    if WINDOWS and not shutil.which("cl"):
        raise SystemExit("Run from the matching Visual Studio Native Tools Command Prompt.")
    with tempfile.TemporaryDirectory(prefix="contact-sql-") as directory:
        root = Path(directory)
        with ThreadPoolExecutor(max_workers=3) as pool:
            downloads = {
                name: pool.submit(unpack, name, cache, root / name) for name in SOURCES
            }
            binding, sqlcipher, openssl = (downloads[name].result() for name in SOURCES)
            amalgamation = pool.submit(build_amalgamation, sqlcipher)
            library = build_crypto(openssl)
            amalgamation.result()
        build_binding(binding, sqlcipher, openssl, library)


if __name__ == "__main__":
    main()
