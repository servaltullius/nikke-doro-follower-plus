"""지역 변수와 매개변수 이름이 속성 이름과 겹치지 않는지 확인한다.

Papyrus 컴파일러는 이름이 겹치면 오류 없이 변수 대신 속성을 읽는 코드를 만든다. Actor를 잇는 스크립트에서
매개변수 x를 쓰면 받은 값이 아니라 자기 자신의 X 좌표가 읽힌다. 대소문자는 가리지 않는다.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_doro_tick_robustness import SOURCE_DIR, read_source, strip_comments  # noqa: E402

# 물려받는 속성. Form과 TopicInfo에는 없다
REFERENCE = {"x", "y", "z", *(f"motion_{name}" for name in (
    "dynamic", "sphereintertia", "boxintertia", "keyframed", "fixed", "thinboxintertia", "character"))}
ACTOR = REFERENCE | {f"critstage_{name}" for name in (
    "none", "goostart", "gooend", "disintegratestart", "disintegrateend")}
INHERITED = {"actor": ACTOR, "objectreference": REFERENCE, "topicinfo": set(), "hidden": set()}

HEADER = re.compile(r"^\s*(?:\w+(?:\[\])?\s+)?(?:Function|Event)\s+\w+\s*\((.*?)\)", re.I)
END = re.compile(r"^\s*End(?:Function|Event)\b", re.I)
PROPERTY = re.compile(r"^\s*\w+(?:\[\])?\s+Property\s+(\w+)", re.I)
DECLARATION = re.compile(r"^\s*(\w+)(?:\[\])?\s+(\w+)\s*(?:=(?!=).*)?$")


def shadowed_names(source: str) -> list[str]:
    lines = strip_comments(source).splitlines()
    parent = re.search(r"^\s*Scriptname\s+\w+\s+(?:extends\s+)?(\w+)", source, re.I | re.M)[1].lower()
    properties = INHERITED[parent] | {match[1].lower() for line in lines if (match := PROPERTY.match(line))}
    found, function = [], None
    for line in lines:
        if match := HEADER.match(line):
            function = match[0].strip()
            names = [part.split("=")[0].split()[-1] for part in match[1].split(",") if part.strip()]
        elif END.match(line):
            function, names = None, []
        elif function and (match := DECLARATION.match(line)) and match[1].lower() != "return":
            names = [match[2]]
        else:
            names = []
        found += [f"{function}: {name}" for name in names if name.lower() in properties]
    return found


def main() -> int:
    sample = """Scriptname Sample extends Actor
float Property Range Auto
float Function Gap(float X, int range = 3)
    float gapY = 1.0
    int z
    return z
EndFunction"""
    if [found.split(": ")[1] for found in shadowed_names(sample)] != ["X", "range", "z"]:
        print("검사 자신이 겹친 이름을 찾지 못합니다", shadowed_names(sample), file=sys.stderr)
        return 1

    scripts = sorted(path.name for path in SOURCE_DIR.glob("Doro*.psc"))
    failures = [f"{name} {found}" for name in scripts for found in shadowed_names(read_source(name))]
    if failures or not scripts:
        print("속성에 가려지는 이름:", *failures, sep="\n  ", file=sys.stderr)
        return 1
    print(f"OK: 스크립트 {len(scripts)}개에 속성에 가려지는 이름이 없음")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
