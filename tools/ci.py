"""Serial, offline checks. No publishing, installation into the project or hosted jobs."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from . import package


ROOT = package.ROOT


def checked(*command):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PIP_NO_INDEX"] = "1"
    subprocess.run(command, cwd=ROOT, env=env, check=True)


def fixture_hashes():
    return {
        p.relative_to(ROOT): sha256(p.read_bytes()).hexdigest()
        for name in ("examples", "expected")
        for p in (ROOT / name).rglob("*")
        if p.is_file()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--python",
        type=Path,
        action="append",
        help="repeat with local Python executables",
    )
    parser.add_argument(
        "--dist", type=Path, help="build and test artifacts in a new directory"
    )
    parser.add_argument(
        "--installed-corpus",
        action="store_true",
        help="also run the 100 cases and 80 replays through the first installed CLI",
    )
    args = parser.parse_args()
    if args.installed_corpus and not args.dist:
        parser.error("--installed-corpus needs --dist")
    if args.dist and args.dist.exists():
        parser.error("--dist requires a fresh destination")
    hashes = fixture_hashes()
    package.check(len(hashes) == 24, "expected original 12 cases and 12 answers")
    interpreters = [p.absolute() for p in (args.python or [Path(sys.executable)])]
    for python in interpreters:
        checked(python, "-B", "--version")
        checked(python, "-B", "verify.py")
        checked(python, "-B", "verify.py", "--run", python, "app.py")
        checked(python, "-B", "-m", "unittest", "discover", "-s", "tests", "-v")
    if args.dist:
        with TemporaryDirectory(prefix="replay checks ") as temp:
            root = Path(temp)
            destination = root / "packages"
            wheel = package.build(destination, root)
            (archive,) = destination.glob("*.tar.gz")
            package.install_archive(archive, root / "from archive", interpreters)
            print("Source installation verified", flush=True)
            for i, python in enumerate(interpreters):
                installed = package.smoke(wheel, python, root / f"isolated {i}")
                print(f"Wheel installation {i + 1} verified", flush=True)
                if i == 0 and args.installed_corpus:
                    checked(
                        python, "-B", "-m", "validation.run", "--installed", installed
                    )
            package.check(fixture_hashes() == hashes, "fixture files changed")
            args.dist.mkdir(parents=True, exist_ok=False)
            for path in destination.iterdir():
                out = args.dist / path.name
                with out.open("xb") as stream:
                    stream.write(path.read_bytes())
                package.check(
                    out.read_bytes() == path.read_bytes(), "artifact copy mismatch"
                )
            print("Verified artifacts saved", flush=True)
    package.check(fixture_hashes() == hashes, "fixture files changed")
    print("All selected checks passed, 24 fixture files unchanged")


if __name__ == "__main__":
    main()
