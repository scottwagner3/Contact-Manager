"""Build and verify unsigned development installers for the supported native architectures."""

import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen
from xml.etree import ElementTree as ET

from contact_manager import __version__
from contact_manager.desktop import data_directory
from contact_manager.storage import Vault

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "desktop_packaging"
BUILD = ROOT / "build" / "desktop"
ARTIFACTS = BUILD / "artifacts"
NAME = "Contact Manager"
BUNDLE_ID = "org.contactmanager.desktop"
ARCH = platform.machine().lower()
TARGET = {("win32", "amd64"): "windows-x64", ("win32", "x86_64"): "windows-x64",
          ("darwin", "x86_64"): "macos-intel", ("darwin", "arm64"): "macos-arm64"}.get((sys.platform, ARCH))
PYTHON = "3.14.11"
INNO = "6.7.1"
INNO_SHA = "4d11e8050b6185e0d49bd9e8cc661a7a59f44959a621d31d11033124c4e8a7b0"
VERSION = re.fullmatch(r"(\d+\.\d+\.\d+)-dev\.(\d+)", __version__)
FILE_VERSION = ".".join(VERSION.groups())
BASE = f"ContactManager-{__version__}-{TARGET or 'linux-local'}"
WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
FROZEN = BUILD / "frozen" / (f"{NAME}.app" if MACOS else NAME)
INSTALLER = ARTIFACTS / (f"{BASE}-setup.exe" if WINDOWS else f"{BASE}.pkg")
_LICENSES = {
    "defusedxml": "PSF-2.0", "et-xmlfile": "MIT AND PSF-2.0", "jaraco-classes": "MIT", "jaraco-context": "MIT",
    "jaraco-functools": "MIT", "keyring": "MIT", "more-itertools": "MIT", "openpyxl": "MIT",
    "phonenumbers": "Apache-2.0", "python-dateutil": "BSD-3-Clause", "pytz": "MIT", "pywin32-ctypes": "BSD-3-Clause",
    "six": "MIT", "sqlcipher3": "Zlib", "tzdata": "Apache-2.0", "vobject": "Apache-2.0",
    "pyinstaller": "GPL-2.0-or-later WITH LicenseRef-PyInstaller-bootloader-exception",
    "pyinstaller-hooks-contrib": "Apache-2.0",
}


def run(*command, **options):
    return subprocess.run(command, cwd=ROOT, check=True, **options)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, contents):
    path.write_text(json.dumps(contents, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def runtime_packages():
    platform_packages = {"jaraco-classes", "jaraco-context", "jaraco-functools", "keyring", "more-itertools"}
    excluded = set() if WINDOWS or MACOS else platform_packages
    if not WINDOWS:
        excluded.add("pywin32-ctypes")
    return sorted(set(_LICENSES) - excluded)


def component(name, version, license_id, **attributes):
    # License names support both SPDX identifiers and compound expressions.
    return {"type": "library", "name": name, "version": version, "bom-ref": f"{name}@{version}",
            "licenses": [{"license": {"name": license_id}}], **attributes}


def prepare_notices():
    notices = BUILD / "Third-party notices"
    notices.mkdir(parents=True, exist_ok=True)
    for source in (SOURCES / "notices").glob("*.txt"):
        if source.stem != "InnoSetup" or WINDOWS:
            shutil.copy2(source, notices / source.name)
    for name in runtime_packages():
        dist = metadata.distribution(name)
        # PackagePath points into an installed wheel via locate_file().
        files = sorted(file for file in (dist.files or ()) if any(
            word in file.name.lower() for word in ("license", "licence", "copying", "notice", "authors"))
            and dist.locate_file(file).is_file() and file.suffix.lower() not in {".py", ".pyc"})
        if not files:
            raise RuntimeError(f"Missing installed distribution notices: {name}")
        for index, file in enumerate(files, 1):
            shutil.copyfile(dist.locate_file(file), notices / f"{name}-{index}-{file.name}")
    for name in ("react", "react-dom", "scheduler"):
        source = ROOT / "frontend" / "node_modules" / name
        shutil.copyfile(source / "LICENSE", notices / f"{name}-LICENSE.txt")
    # The patched binding carries the two native license texts alongside its binding notice.
    binding = metadata.distribution("sqlcipher3")
    for needed in ("LICENSE-SQLCipher", "LICENSE-OpenSSL"):
        if not any(file.name == needed for file in binding.files or ()):
            raise RuntimeError(f"Missing notice for verified native dependency: {needed}")
    return notices


def freeze():
    if TARGET and platform.python_version() != PYTHON:
        raise RuntimeError(f"Development artifacts must use CPython {PYTHON}.")
    if not TARGET and sys.platform != "linux":
        raise RuntimeError("There is no development package for this OS or CPU.")
    from contact_manager.storage import _engine

    _engine()
    notices = prepare_notices()
    args = ["--noconfirm", "--clean", "--onedir", "--name", NAME, "--paths", str(ROOT),
            "--distpath", str(FROZEN.parent), "--workpath", str(BUILD / "work"), "--specpath", str(BUILD),
            "--collect-submodules", "phonenumbers", "--hidden-import", "sqlcipher3.dbapi2",
            "--exclude-module", "pytest", "--exclude-module", "setuptools", "--exclude-module", "pip"]
    for source, dest in ((ROOT / "frontend/index.html", "frontend"),
                         (ROOT / "frontend/dist/main.js", "frontend/dist"),
                         (ROOT / "frontend/dist/main.css", "frontend/dist"),
                         (notices, "Third-party notices")):
        args += ["--add-data", f"{source}:{dest}"]
    if WINDOWS:
        numeric_version = tuple(map(int, FILE_VERSION.split(".")))
        version_file = BUILD / "windows-version.txt"
        version_file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numeric_version}, prodvers={numeric_version}, mask=0x3f,
                    flags=0x2, OS=0x40004, fileType=0x1, subtype=0, date=(0,0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('FileDescription', 'Contact Manager Development'),
    StringStruct('FileVersion', '{FILE_VERSION}'),
    StringStruct('ProductName', 'Contact Manager'),
    StringStruct('ProductVersion', '{__version__}'),
    StringStruct('OriginalFilename', 'Contact Manager.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
""", encoding="utf-8")
        crt = sorted(Path(sys.base_prefix).glob("vcruntime140*.dll"))
        if not any(path.name.lower() == "vcruntime140.dll" for path in crt):
            raise RuntimeError("The CPython installation is missing its redistributable VC runtime.")
        for runtime in crt:
            args += ["--add-binary", f"{runtime}:."]
        args += ["--windowed", "--icon", str(SOURCES / "contact-manager.ico"), "--version-file", str(version_file)]
    elif MACOS:
        args += ["--windowed", "--icon", str(SOURCES / "contact-manager.icns"),
                 "--osx-bundle-identifier", BUNDLE_ID, "--target-arch", ARCH]
    run(sys.executable, "-m", "PyInstaller", *args, str(ROOT / "contact_manager/desktop.py"))
    if MACOS:
        plist = FROZEN / "Contents" / "Info.plist"
        info = plistlib.loads(plist.read_bytes())
        info.update(CFBundleDisplayName=NAME, CFBundleShortVersionString=VERSION[1],
                    CFBundleVersion=VERSION[2], LSMinimumSystemVersion="15.0")
        plist.write_bytes(plistlib.dumps(info))
        run("codesign", "--force", "--deep", "--sign", "-", str(FROZEN))
        run("codesign", "--verify", "--deep", "--strict", str(FROZEN))


def inno_compiler():
    installed = Path(os.environ["ProgramFiles(x86)"]) / "Inno Setup 6" / "ISCC.exe"
    if installed.is_file():
        version = run("powershell.exe", "-NoProfile", "-Command",
                      f"(Get-Item -LiteralPath '{installed}').VersionInfo.ProductVersion",
                      capture_output=True, text=True).stdout.strip()
        if version in {INNO, f"{INNO}.0"}:
            return installed
    installer = BUILD / f"innosetup-{INNO}.exe"
    with urlopen(f"https://github.com/jrsoftware/issrc/releases/download/is-{INNO.replace('.', '_')}/{installer.name}",
                 timeout=60) as source, installer.open("wb") as output:
        shutil.copyfileobj(source, output)
    if sha(installer) != INNO_SHA:
        raise RuntimeError("The pinned Inno Setup download failed SHA-256 verification.")
    target = BUILD / "compiler"
    run(str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/DIR={target}")
    return target / "ISCC.exe"


def create_installer():
    if WINDOWS:
        run(str(inno_compiler()), f"/DAppVersion={__version__}", f"/DFileVersion={FILE_VERSION}",
            f"/DBundleDir={FROZEN}", f"/DArtifactDir={ARTIFACTS}", f"/DArtifactName={INSTALLER.stem}",
            str(SOURCES / "windows.iss"))
    else:
        with tempfile.TemporaryDirectory(prefix="mac-package-", dir=BUILD) as directory:
            staging = Path(directory)
            payload = staging / "payload"
            payload.mkdir()
            shutil.copytree(FROZEN, payload / FROZEN.name, symlinks=True)
            properties = staging / "components.plist"
            run("pkgbuild", "--analyze", "--root", str(payload), str(properties))
            entries = plistlib.loads(properties.read_bytes())
            for entry in entries:
                entry.update(BundleIsRelocatable=False, BundleIsVersionChecked=False, BundleOverwriteAction="upgrade")
            properties.write_bytes(plistlib.dumps(entries))
            intermediate = staging / "app.pkg"
            run("pkgbuild", "--root", str(payload), "--component-plist", str(properties),
                "--identifier", BUNDLE_ID, "--version", FILE_VERSION, "--install-location", "/Applications", str(intermediate))
            distribution = ET.Element("installer-gui-script", minSpecVersion="2")
            ET.SubElement(distribution, "title").text = f"{NAME} Development"
            ET.SubElement(distribution, "options", customize="never", hostArchitectures=ARCH)
            ET.SubElement(distribution, "domains", enable_anywhere="false", enable_currentUserHome="false",
                          enable_localSystem="true")
            ET.SubElement(ET.SubElement(distribution, "choices-outline"), "line", choice="main")
            choice = ET.SubElement(distribution, "choice", id="main", visible="false")
            ET.SubElement(choice, "pkg-ref", id=BUNDLE_ID)
            ET.SubElement(distribution, "pkg-ref", id=BUNDLE_ID, version=FILE_VERSION).text = intermediate.name
            xml = staging / "distribution.xml"
            ET.ElementTree(distribution).write(xml, encoding="utf-8", xml_declaration=True)
            run("productbuild", "--distribution", str(xml), "--package-path", str(staging), str(INSTALLER))


def fingerprint(directory):
    files = {}
    for path in sorted(directory.rglob("*")):
        name = path.relative_to(directory).as_posix()
        if path.is_symlink():
            target = os.readlink(path)
            if Path(target).is_absolute() or not path.resolve().is_relative_to(directory.resolve()):
                raise RuntimeError(f"The frozen bundle has an external symlink: {name}")
            files[name] = {"link": target}
        elif path.is_file():
            files[name] = {"sha256": sha(path)}
    return files


def provenance(report, installed):
    components = [component(name, metadata.version(name), _LICENSES[name]) for name in runtime_packages()]
    npm_lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    for name in ("react", "react-dom", "scheduler"):
        package = npm_lock["packages"][f"node_modules/{name}"]
        components.append(component(name, package["version"], "MIT", purl=f"pkg:npm/{name}@{package['version']}"))
    components += [
        component("CPython", report["python"], "PSF-2.0"),
        component("Tcl", report["tcl"], "TCL"),
        component("Tk", report["tk"], "TCL"),
        component("SQLCipher Community", report["sqlcipher"].split()[0], "BSD-3-Clause"),
        component("SQLCipher OpenSSL", report["nativeOpenSSL"].split()[1], "Apache-2.0"),
        component("CPython OpenSSL", report["pythonOpenSSL"].split()[1], "Apache-2.0"),
    ]
    if WINDOWS:
        from pefile import PE

        for path in installed.rglob("vcruntime*.dll"):
            with PE(str(path)) as info:
                version = info.VS_FIXEDFILEINFO[0]
                parts = (version.FileVersionMS >> 16, version.FileVersionMS & 0xffff,
                         version.FileVersionLS >> 16, version.FileVersionLS & 0xffff)
            components.append(component(path.name, ".".join(map(str, parts)), "LicenseRef-Microsoft-VC-Runtime",
                                        hashes=[{"alg": "SHA-256", "content": sha(path)}]))
        components.append(component("Inno Setup installer engine", INNO, "LicenseRef-Inno-Setup"))
    root = {"type": "application", "name": NAME, "version": __version__,
            "bom-ref": f"contact-manager@{__version__}:{TARGET}",
            "properties": [{"name": "contact-manager:target", "value": TARGET},
                           {"name": "contact-manager:channel", "value": "development"}]}
    write_json(ARTIFACTS / "sbom.cdx.json", {
        "bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
        "metadata": {"component": root}, "components": components,
        "dependencies": [{"ref": root["bom-ref"], "dependsOn": sorted(item["bom-ref"] for item in components)}],
    })


def install():
    if WINDOWS:
        run(str(INSTALLER), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-")
    else:
        run("sudo", "installer", "-allowUntrusted", "-pkg", str(INSTALLER), "-target", "/")


def uninstall(installed):
    if WINDOWS:
        uninstallers = sorted(installed.glob("unins*.exe"))
        if len(uninstallers) != 1:
            raise RuntimeError("The standalone installer did not register an uninstaller.")
        run(str(uninstallers[0]), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")
    else:
        run("sudo", "rm", "-r", "--", str(installed))
    for _ in range(40):
        if not installed.exists():
            return
        time.sleep(.25)
    raise RuntimeError("The application program directory remained after removal.")


def install_smoke():
    if not TARGET or os.environ.get("GITHUB_ACTIONS") != "true" or not os.environ.get("RUNNER_TEMP"):
        raise RuntimeError("Installer smoke tests require an isolated hosted GitHub runner.")
    installed = (Path(os.environ["LOCALAPPDATA"]) / "Programs" / NAME if WINDOWS else
                 Path("/Applications") / f"{NAME}.app")
    data = data_directory()
    if installed.exists() or data.exists():
        raise RuntimeError("Installer smoke tests require empty application and data paths.")
    data.mkdir(mode=0o700, parents=True)
    vault = Vault.initialize(data / "Vault", confirm_key=lambda _: None)
    fixture = (b"BEGIN:VCARD\r\nVERSION:3.0\r\nN:Testing;Synthetic;;;\r\n"
               b"FN:Synthetic Installer Backup\r\nEND:VCARD\r\n")
    vault.import_bytes("synthetic-installer.vcf", fixture)
    before = fingerprint(data)
    expected = fingerprint(FROZEN)
    report_path = ARTIFACTS / "install-smoke.json"
    try:
        install()
        if MACOS:
            run("codesign", "--verify", "--deep", "--strict", str(installed))
        elif not (Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
                  / f"{NAME}.lnk").is_file():
            raise RuntimeError("The per-user Start menu shortcut was not installed.")
        manifest = fingerprint(installed)
        if any(manifest.get(name) != entry for name, entry in expected.items()):
            raise RuntimeError("Installed program payload differs from the verified bundle.")
        exe = installed / (f"{NAME}.exe" if WINDOWS else f"Contents/MacOS/{NAME}")
        env = os.environ.copy()
        for name in ("PYTHONPATH", "PYTHONHOME"):
            env.pop(name, None)
        with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as folder:
            result = subprocess.run([str(exe), "--development-smoke", str(report_path)], cwd=folder, env=env, timeout=120)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if result.returncode or not report["frozen"] or report["architecture"].lower() != ARCH:
            raise RuntimeError(f"Installed smoke failed: {report}")
        install()
        reinstalled = fingerprint(installed)
        if any(reinstalled.get(name) != entry for name, entry in expected.items()):
            raise RuntimeError("Reinstall did not preserve the frozen program payload.")
        provenance(report, installed)
    finally:
        if installed.exists():
            uninstall(installed)
        if fingerprint(data) != before:
            raise RuntimeError("Installation, reinstall or removal changed the encrypted user data.")
        shutil.rmtree(data)
    report.update(installation="passed", reinstall="passed", programRemoval="passed", retainedEncryptedVault=True)
    write_json(report_path, report)
    write_json(ARTIFACTS / "bundle-files.json", expected)
    write_json(ARTIFACTS / "build-info.json", {
        "version": __version__, "target": TARGET, "signing": "unsigned installer, ad-hoc app" if MACOS else "unsigned",
        "commit": run("git", "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip(),
        "python": platform.python_version(), "node": run("node", "--version", capture_output=True, text=True).stdout.strip(),
        "pyinstaller": metadata.version("pyinstaller"), "runnerImage": os.environ.get("ImageVersion", "unreported"),
        "installerCompiler": f"Inno Setup {INNO}" if WINDOWS else "macOS pkgbuild and productbuild",
    })
    with (ARTIFACTS / "SHA256SUMS").open("w", encoding="ascii", newline="\n") as output:
        for path in sorted(ARTIFACTS.rglob("*")):
            if path.is_file() and path.name != "SHA256SUMS":
                output.write(f"{sha(path)}  {path.relative_to(ARTIFACTS).as_posix()}\n")
    print(f"Installer SHA-256: {sha(INSTALLER)}  {INSTALLER.name}")
    print(f"Installed smoke: {json.dumps(report, sort_keys=True)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "install-smoke"))
    args = parser.parse_args()
    if args.command == "build":
        BUILD.mkdir(parents=True, exist_ok=True)
        freeze()
        if TARGET:
            ARTIFACTS.mkdir(exist_ok=True)
            create_installer()
            shutil.copytree(BUILD / "Third-party notices", ARTIFACTS / "Third-party notices", dirs_exist_ok=True)
    else:
        install_smoke()


if __name__ == "__main__":
    main()
