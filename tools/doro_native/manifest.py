"""본편에 넣은 몸 메시와 동작 파일의 해시 목록.

빌드가 검증을 마친 뒤 쓰고, 패키징과 회귀 검사가 대조한다. 손상되거나 서로 뒤바뀐 파일을 여기서 막는다.
"""

from __future__ import annotations

from collections.abc import Iterable
import hashlib
from pathlib import Path

MANIFEST = Path(__file__).with_name("outputs.sha256")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_manifest(mod_root: Path, names: Iterable[str]) -> None:
    lines = [f"{_digest(mod_root / name)}  {name}\n" for name in sorted(names)]
    MANIFEST.write_text("".join(lines), encoding="utf-8", newline="\n")


def find_mismatches(mod_root: Path, names: Iterable[str]) -> list[str]:
    """names가 모두 있고 빌드가 만든 내용 그대로인지 본다. 문제를 설명하는 문장 목록을 돌려준다."""
    recorded = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        recorded[name] = digest
    names = set(names)
    problems = [f"해시 목록과 배포 목록이 다릅니다: {name}" for name in sorted(names ^ set(recorded))]
    for name in sorted(names & set(recorded)):
        path = mod_root / name
        if not path.is_file():
            problems.append(f"파일이 없습니다: {name}")
        elif _digest(path) != recorded[name]:
            problems.append(f"빌드 결과와 내용이 다릅니다: {name}")
    return problems
