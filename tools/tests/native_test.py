"""플러그인의 헤더를 CommonLibSSE 없이 컴파일해 돌린다. native 폴더의 시험이 쓴다."""

import shutil
import subprocess
import tempfile
from pathlib import Path


def run(name: str) -> None:
    compiler = shutil.which("clang++") or shutil.which("g++")
    if compiler is None:
        raise SystemExit("FAIL: 이 검사에는 clang++나 g++가 필요합니다")

    source = Path(__file__).resolve().parent / "native" / f"{name}.cpp"
    with tempfile.TemporaryDirectory() as folder:
        program = Path(folder) / name
        subprocess.run(
            [
                compiler, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror",
                "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                str(source), "-o", str(program),
            ],
            check=True,
        )
        subprocess.run([str(program)], check=True, stdout=subprocess.DEVNULL)
