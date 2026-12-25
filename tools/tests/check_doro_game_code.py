#!/usr/bin/env python3
"""플러그인이 게임 코드를 읽는 부분을 컴파일해 시험한다.

플러그인은 게임에서 읽은 위치의 잠금을 기다린다. 위치가 틀리면 게임이 멈추므로, 의심스러운 입력에는
짐작한 위치가 아니라 빈 값을 내야 한다. 따라오는 방향을 고치는 훅은 기계어가 분석한 것과 같을 때만 건다.
"""

import shutil
import subprocess
import tempfile
from pathlib import Path


SOURCE = Path(__file__).resolve().parent / "native" / "game_code_test.cpp"


def main() -> None:
    compiler = shutil.which("clang++") or shutil.which("g++")
    if compiler is None:
        raise SystemExit("FAIL: 이 검사에는 clang++나 g++가 필요합니다")

    with tempfile.TemporaryDirectory() as folder:
        program = Path(folder) / "game_code_test"
        subprocess.run(
            [
                compiler, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror",
                "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                str(SOURCE), "-o", str(program),
            ],
            check=True,
        )
        subprocess.run([str(program)], check=True, stdout=subprocess.DEVNULL)

    print("PASS: 게임 코드에서 분명하게 읽히는 위치만 쓰고, 다른 코드는 알아봅니다")


if __name__ == "__main__":
    main()
