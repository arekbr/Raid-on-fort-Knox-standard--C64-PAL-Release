"""Check the game disk and pack the player download."""

import argparse
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from assets import ASSETS, ROOT, read_data

BUILD = ROOT / "build"
PROGRAM = BUILD / "raid-on-fort-knox-c64.prg"
DISK = PROGRAM.with_suffix(".d64")


def check_media(c1541):
    if read_data(PROGRAM) != ASSETS.read_bytes():
        raise ValueError("The PRG was built with different assets")
    if DISK.stat().st_size != 174848:
        raise ValueError("Expected a 35-track disk image")
    with tempfile.TemporaryDirectory() as work:
        copy = Path(work) / "game.prg"
        subprocess.run([c1541, str(DISK), "-read", "fort knox", str(copy)], check=True)
        if copy.read_bytes() != PROGRAM.read_bytes():
            raise ValueError("The program on disk differs from the PRG")


def package(destination):
    # A fixed timestamp keeps the player ZIP reproducible across builds.
    files = [PROGRAM, DISK, ROOT / "PLAY.txt", ROOT / "licenses" / "GPL-3.0.txt"]
    with ZipFile(destination, "w") as archive:
        for path in files:
            entry = ZipInfo(path.name, date_time=(2026, 12, 18, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, path.read_bytes(), compress_type=ZIP_DEFLATED)
    with ZipFile(destination) as archive:
        for path in files:
            if archive.read(path.name) != path.read_bytes():
                raise ValueError(f"Bad archive entry for {path.name}")
    checksums = []
    for path in (PROGRAM, DISK, destination):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        checksums.append(f"{digest}  {path.name}\n")
    (BUILD / "SHA256SUMS").write_bytes("".join(checksums).encode("ascii"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--c1541", default="c1541")
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    if args.archive.suffix != ".zip" or args.archive.resolve().parent != BUILD:
        parser.error("Choose a ZIP file in the build directory")
    try:
        check_media(args.c1541)
        package(args.archive)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Release failed. {error}")
