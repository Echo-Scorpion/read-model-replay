"""Build offline from an explicit source tree, then install away from the checkout."""

import argparse
from email.parser import BytesParser
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
LICENSE_FILES = ("LICENSE", "NOTICE")
# Fixed timestamps prevent disclosing checkout times or changing hashes on each build.
EPOCH = 946684800  # 2000-01-01 00:00 UTC
SOURCES = (
    "pyproject.toml",
    "MANIFEST.in",
    "build-requirements.txt",
    *LICENSE_FILES,
    "CONTRIBUTING.md",
    "SECURITY.md",
    "README.md",
    "SPEC.md",
    "app.py",
    "verify.py",
    "read_model_replay/*.py",
    "docs/guide.md",
    "docs/package.md",
    "docs/verification.md",
    "examples/*/input.json",
    "expected/*.json",
    "tests/__init__.py",
    "tests/test_*.py",
    "tools/__init__.py",
    "tools/ci.py",
    "tools/measure.py",
    "tools/package.py",
    "validation/__init__.py",
    "validation/heldout.py",
    "validation/run.py",
)


def check(condition, explanation):
    if not condition:
        raise RuntimeError(explanation)


def run(args, cwd, *, report=False, build_env=False):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.update(
        PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONDONTWRITEBYTECODE="1"
    )
    if build_env:
        env["SOURCE_DATE_EPOCH"] = str(EPOCH)
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=600)
    if result.returncode:
        raise RuntimeError(
            (result.stdout + result.stderr).decode("utf-8", "replace")[-3000:]
        )
    if report:
        return json.loads(result.stdout)


def check_metadata(raw: bytes):
    meta = BytesParser().parsebytes(raw)
    check(meta["Name"] == PROJECT["name"], "package name mismatch")
    check(meta["Version"] == PROJECT["version"], "package version mismatch")
    check(meta["License-Expression"] == "Apache-2.0", "unexpected SPDX expression")
    check(
        sorted(meta.get_all("License-File", [])) == sorted(LICENSE_FILES),
        "missing or unexpected license files",
    )
    check(not meta.get_all("Requires-Dist"), "unexpected runtime dependency")


def canonical_sdist(archive, destination):
    """Keep file contents, but omit build-machine names, IDs and timestamps."""
    with (
        tarfile.open(archive) as source,
        destination.open("xb") as stream,
        gzip.GzipFile(
            filename="", fileobj=stream, mode="wb", mtime=EPOCH
        ) as compressed,
        tarfile.open(fileobj=compressed, mode="w") as out,
    ):
        for item in sorted(source, key=lambda member: member.name):
            check(item.isdir() or item.isfile(), f"unexpected member {item.name}")
            clean = tarfile.TarInfo(item.name)
            clean.type = tarfile.DIRTYPE if item.isdir() else tarfile.REGTYPE
            clean.mode = 0o755 if item.isdir() else 0o644
            clean.mtime = EPOCH
            if item.isdir():
                out.addfile(clean)
            else:
                clean.size = item.size
                with source.extractfile(item) as data:
                    out.addfile(clean, data)


def build(destination: Path, scratch: Path) -> Path:
    # Never run setup hooks from arbitrary folders or include private local tool settings.
    source = scratch / "source"
    allowed = set()
    for pattern in SOURCES:
        paths = sorted(ROOT.glob(pattern))
        check(paths, f"missing source {pattern}")
        for path in paths:
            relative = path.relative_to(ROOT)
            check(
                path.is_file()
                and not path.is_symlink()
                and path.resolve().is_relative_to(ROOT),
                f"unsafe source path {relative}",
            )
            target = source / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            allowed.add(relative.as_posix())
    staging = scratch / "distributions"
    staging.mkdir()

    def backend(hook, cwd):
        run(
            [
                sys.executable,
                "-B",
                "-c",
                f"from setuptools.build_meta import {hook}; {hook}({str(staging)!r})",
            ],
            cwd,
            build_env=True,
        )

    backend("build_sdist", source)
    (raw_archive,) = staging.glob("*.tar.gz")
    sdist = scratch / raw_archive.name
    canonical_sdist(raw_archive, sdist)
    unpacked = scratch / "from sdist"
    with tarfile.open(sdist) as tar:
        included = set()
        for member in tar:
            path = PurePosixPath(member.name)
            relative = "/".join(path.parts[1:])
            check(path.parts[0] == sdist.name.removesuffix(".tar.gz"), "archive root")
            if member.isdir():
                continue
            check(member.isfile(), f"unexpected archive object {path}")
            check(relative not in included, f"duplicate file {relative}")
            check(
                relative in allowed
                or relative in {"PKG-INFO", "setup.cfg"}
                or relative.startswith("read_model_replay.egg-info/"),
                f"unexpected distribution member {relative}",
            )
            included.add(relative)
        check(
            not (allowed - included),
            f"missing source members {sorted(allowed - included)}",
        )
        tar.extractall(unpacked, filter="data")
    (project,) = unpacked.iterdir()
    check_metadata((project / "PKG-INFO").read_bytes())
    for name in allowed:
        check(
            (project / name).read_bytes() == (ROOT / name).read_bytes(),
            f"source mismatch in archive at {name}",
        )
    backend("build_wheel", project)
    (wheel,) = staging.glob("*.whl")
    with zipfile.ZipFile(wheel) as z:
        runtime = {p for p in allowed if p.startswith("read_model_replay/")}
        info = f"read_model_replay-{PROJECT['version']}.dist-info"
        metadata = {
            f"{info}/{name}"
            for name in (
                "METADATA",
                "WHEEL",
                "RECORD",
                "entry_points.txt",
                "top_level.txt",
            )
        } | {f"{info}/licenses/{name}" for name in LICENSE_FILES}
        wanted = runtime | metadata
        check(len(z.namelist()) == len(set(z.namelist())), "duplicate wheel members")
        check(
            set(z.namelist()) == wanted,
            f"wheel files differ: {set(z.namelist()) ^ wanted}",
        )
        check_metadata(z.read(f"{info}/METADATA"))
        for name in LICENSE_FILES:
            check(
                z.read(f"{info}/licenses/{name}") == (ROOT / name).read_bytes(),
                f"different license file {name}",
            )
        for name in runtime:
            check(
                z.read(name) == (ROOT / name).read_bytes(),
                f"different source in wheel at {name}",
            )
    destination.mkdir(parents=True, exist_ok=False)
    manifest = []
    for path in (sdist, wheel):
        out = destination / path.name
        with out.open("xb") as output:
            output.write(path.read_bytes())
        manifest.append(f"{sha256(out.read_bytes()).hexdigest()}  {out.name}\n")
    (destination / "SHA256SUMS").write_text(
        "".join(manifest), encoding="ascii", newline="\n"
    )
    return destination / wheel.name


def install(wheel: Path, python: Path, root: Path) -> Path:
    env = root / "environment"
    run([python, "-I", "-B", "-m", "venv", "--without-pip", env], root)
    target = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "--python",
            target,
            "install",
            "--no-index",
            "--no-cache-dir",
            "--no-deps",
            wheel,
        ],
        root,
    )
    return target


def smoke(wheel: Path, python: Path, root: Path):
    root.mkdir()
    vpy = install(wheel, python, root)

    def cli(name, *args):
        return run(
            [vpy, "-I", "-B", "-m", "read_model_replay" + name, *args],
            root,
            report=True,
        )

    def entry(name, *args):
        executable = "read-model-" + name + (".exe" if os.name == "nt" else "")
        return run([vpy.with_name(executable), *args], root, report=True)

    run(
        [
            vpy,
            "-I",
            "-B",
            "-c",
            "import sys, pathlib, read_model_replay as r; "
            "assert pathlib.Path(r.__file__).is_relative_to(sys.prefix)",
        ],
        root,
    )
    bad = entry("demo", "broken", "--scenario", "restart")
    check(
        not bad["benchmark_allowed"] and bad["first_observed"]["id"] == "restart",
        "demo",
    )
    check(cli(".demo", "broken", "--replay") == bad, "action replay")
    check(entry("audit", "broken") == cli(".audit", "broken") == bad, "evidence audit")
    clean = cli(".demo", "fixed", "--scenario", "clean")
    check(clean["benchmark_allowed"], "clean demo")
    proof = entry("review", "broken", "fixed", "--export", "new prefix", "--receipt")
    check(
        cli(".review", "broken", "fixed", "--verify-receipt", "new prefix") == proof,
        "verify review receipt",
    )
    check(proof["finding"] == proof["rerun"] == cli("", "new prefix"), "prefix parity")
    check(proof["correction"]["benchmark_allowed"], "correction")
    check(
        entry("benchmark", "fixed", "--samples", "2")["benchmark_allowed"],
        "timed verification",
    )
    check(entry("replay", "new prefix") == proof["finding"], "console entry")
    for fixture in sorted((ROOT / "examples").iterdir()):
        if not fixture.is_dir():
            continue
        expected = json.loads(
            (ROOT / "expected" / (fixture.name + ".json")).read_bytes()
        )
        actual = cli("", fixture)
        check(
            json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True),
            fixture.name,
        )
    return vpy


def install_archive(sdist: Path, root: Path, interpreters: list[Path]):
    """Build from the archive with the local backend, installing into an empty target."""
    root.mkdir()
    target = root / "installed source"
    run(
        [
            sys.executable,
            "-B",
            "-m",
            "pip",
            "--disable-pip-version-check",
            "install",
            "--no-index",
            "--no-cache-dir",
            "--no-build-isolation",
            "--no-deps",
            "--no-compile",
            "--target",
            target,
            sdist,
        ],
        root,
    )
    script = (
        "import sys,pathlib; sys.path.insert(0,sys.argv.pop(1)); "
        "import read_model_replay as r; "
        "assert pathlib.Path(r.__file__).is_relative_to(sys.path[0]); "
        "from read_model_replay.cli import main; sys.exit(main())"
    )
    for python in interpreters:
        for name in ("01-crossed-boundary", "07-restart-drops-update"):
            actual = run(
                [
                    python,
                    "-I",
                    "-B",
                    "-S",
                    "-c",
                    script,
                    target,
                    ROOT / "examples" / name,
                ],
                root,
                report=True,
            )
            expected = json.loads((ROOT / "expected" / (name + ".json")).read_bytes())
            check(actual == expected, "archive install " + name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new output directory")
    parser.add_argument(
        "--python", type=Path, action="append", help="clean-install test interpreter"
    )
    parser.add_argument("--build-only", action="store_true")
    args = parser.parse_args(argv)
    with TemporaryDirectory(prefix="replay build ") as temp:
        root = Path(temp)
        wheel = build(args.destination.resolve(), root)
        print(
            "Built source archive, wheel from that archive and SHA256SUMS", flush=True
        )
        if not args.build_only:
            interpreters = args.python or [Path(sys.executable)]
            (archive,) = wheel.parent.glob("*.tar.gz")
            install_archive(archive, root / "archive smoke", interpreters)
            print("Independent source installation passed", flush=True)
            for index, interpreter in enumerate(interpreters):
                smoke(wheel, interpreter.resolve(), root / f"check {index}")
                print(
                    f"Clean installation {index + 1} passed all 12 answers and demo workflow",
                    flush=True,
                )


if __name__ == "__main__":
    main()
