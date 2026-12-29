#!/usr/bin/env python3
"""빌드한 PEX와 DLL에서 만든 사람의 PC 사용자 이름을 지운다.

PapyrusCompiler는 PEX 머리말에 사용자 이름과 컴퓨터 이름을 적고, 컴파일러는 DLL에 소스의 전체 경로를 남긴다.
게임은 이 글자를 쓰지 않는다. 길이가 같은 x로 바꾸므로 다른 바이트의 자리와 내용은 그대로다.
"""

import os
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]
MOD_ROOT = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus"
COMPILED_SCRIPT_DIR = ROOT / ".wine-papyrus" / "drive_c" / "PapyrusBuild" / "out"

PEX_MAGIC = b"\xfa\x57\xc0\xde"
PEX_HEADER_SIZE = 16
HOME_FOLDER = re.compile(rb"(?i)((?:[/\\]home|\b[a-z]:[/\\]users)[/\\])([^/\\\0]+)(?=[/\\])")


def scrub_script(data: bytes) -> bytes:
    if data[:4] != PEX_MAGIC:
        raise ValueError("PEX가 아닙니다")
    result = bytearray(data)
    offset = PEX_HEADER_SIZE
    for field in ("소스 파일", "사용자", "컴퓨터"):
        size = struct.unpack_from(">H", data, offset)[0]
        offset += 2
        if field != "소스 파일":
            result[offset:offset + size] = b"x" * size
        offset += size
    return bytes(result)


def scrub_library(data: bytes) -> bytes:
    return HOME_FOLDER.sub(lambda match: match[1] + b"x" * len(match[2]), data)


def scrub(name: str, data: bytes) -> bytes:
    """배포 파일 하나를 지운 내용으로 바꾼다. PEX와 DLL이 아니면 그대로 돌려준다."""
    suffix = Path(name).suffix.lower()
    if suffix == ".pex":
        return scrub_script(data)
    if suffix == ".dll":
        return scrub_library(data)
    return data


def build_outputs(mod_root: Path = MOD_ROOT) -> list[Path]:
    return sorted([*mod_root.rglob("*.pex"), *mod_root.rglob("*.dll")])


def main() -> int:
    changed = 0
    for path in [*sorted(COMPILED_SCRIPT_DIR.glob("Doro*.pex")), *build_outputs()]:
        data = path.read_bytes()
        cleaned = scrub(path.name, data)
        if cleaned == data:
            continue
        times = path.stat()
        path.write_bytes(cleaned)
        # 패키징은 컴파일 출력이 소스보다 새것인지 시각으로 본다.
        os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
        changed += 1
    print(f"사용자 이름을 지운 파일 {changed}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
