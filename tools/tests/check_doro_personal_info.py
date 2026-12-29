#!/usr/bin/env python3
"""배포 파일에 만든 사람의 PC 사용자 이름이 남지 않는지 본다."""

from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import scrub_doro_build as scrubber


def sample_script(user: bytes) -> bytes:
    fields = (b"Doro.psc", user, b"DESKTOP")
    return scrubber.PEX_MAGIC + bytes(12) + b"".join(struct.pack(">H", len(f)) + f for f in fields) + b"body"


def main() -> int:
    failures = []
    cases = (
        ("Doro.pex", sample_script(b"someone"), b"someone"),
        ("Doro.pex", sample_script(b"user"), b"DESKTOP"),
        ("Doro.dll", b"\0/home/someone/skse/Relocation.h\0", b"someone"),
        ("Doro.dll", b"\0C:\\Users\\someone\\skse\\main.cpp\0", b"someone"),
    )
    for name, data, secret in cases:
        cleaned = scrubber.scrub(name, data)
        if secret in cleaned or len(cleaned) != len(data):
            failures.append(f"정리 도구가 {secret!r}를 지우지 못하거나 길이를 바꿉니다: {name}")

    outputs = scrubber.build_outputs()
    if not outputs:
        failures.append("검사할 PEX와 DLL이 없습니다")
    for path in outputs:
        if scrubber.scrub(path.name, path.read_bytes()) != path.read_bytes():
            failures.append(f"사용자 이름이 남았습니다. tools/scrub_doro_build.py를 실행하세요: {path.name}")

    if failures:
        print("FAIL:")
        print("\n".join(failures))
        return 1
    print(f"PASS: 배포 파일 {len(outputs)}개에 PC 사용자 이름이 없습니다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
