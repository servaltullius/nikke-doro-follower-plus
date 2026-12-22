#!/usr/bin/env python3
"""Stage the Doro PSC sources as UTF-8 with BOM for PapyrusCompiler."""

import argparse
import os
from pathlib import Path
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = (
    ROOT
    / "[NoDelete] [001-020]Nikke Doro Follower Plus"
    / "scripts"
    / "Source"
)
BUILD_ROOT = ROOT / ".wine-papyrus" / "drive_c" / "PapyrusBuild"
STAGE_DIR = BUILD_ROOT / "src"

SOURCE_NAMES = (
    "DoroAutoTeleport.psc",
    "DoroCommandDismiss.psc",
    "DoroCommandFollow.psc",
    "DoroCommandToggleRest.psc",
    "DoroCommandWait.psc",
    "DoroCollision.psc",
    "DoroFollowerController.psc",
    "DoroHealer.psc",
    "DoroOpenActorInventory.psc",
    "DoroOpenInventory.psc",
    "DoroStorageKeeper.psc",
)

UTF8_BOM = b"\xef\xbb\xbf"


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Stage the Doro PSC sources for PapyrusCompiler."
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    parse_args(argv)

    if not BUILD_ROOT.is_dir() or not STAGE_DIR.is_dir():
        raise FileNotFoundError(
            f"Papyrus build tree is missing: {BUILD_ROOT}"
        )

    missing = [name for name in SOURCE_NAMES if not (SOURCE_DIR / name).is_file()]
    if missing:
        raise FileNotFoundError("missing Papyrus sources: " + ", ".join(missing))

    unexpected = sorted(
        path.name
        for path in STAGE_DIR.glob("*.psc")
        if path.name not in SOURCE_NAMES
    )
    if unexpected:
        raise RuntimeError(
            "unexpected Doro sources in compiler staging: " + ", ".join(unexpected)
        )

    staged_payloads = {}
    for name in SOURCE_NAMES:
        source_path = SOURCE_DIR / name
        source_text = source_path.read_text(encoding="utf-8-sig")
        staged_payloads[name] = UTF8_BOM + source_text.encode("utf-8")

    temp_paths = {}
    try:
        for name, payload in staged_payloads.items():
            fd, temp_name = tempfile.mkstemp(
                dir=STAGE_DIR,
                prefix=f".{name}.",
                suffix=".tmp",
            )
            temp_path = Path(temp_name)
            temp_paths[name] = temp_path
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())

        for name in SOURCE_NAMES:
            os.replace(temp_paths.pop(name), STAGE_DIR / name)
    finally:
        for temp_path in temp_paths.values():
            temp_path.unlink(missing_ok=True)

    for name, expected_bytes in staged_payloads.items():
        staged_bytes = (STAGE_DIR / name).read_bytes()
        if not staged_bytes.startswith(UTF8_BOM):
            raise RuntimeError(f"staged source has no UTF-8 BOM: {name}")
        if staged_bytes != expected_bytes:
            raise RuntimeError(f"staged source differs from repository source: {name}")

    print(f"staged={len(SOURCE_NAMES)}")
    print(f"destination={STAGE_DIR}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
