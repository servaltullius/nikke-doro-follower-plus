"""Papyrus 스크립트 하나를 파이썬으로 옮겨 가상 시간으로 돌린다.

이 저장소의 스크립트가 쓰는 문법(if, while, return, 대입, 형변환, 함수 호출)만 다룬다.
모르는 문법은 조용히 넘기지 않고 SyntaxError로 끝난다. 엔진 함수는 호출하는 쪽이 대역을 넣는다.
"""

from __future__ import annotations

import re

from check_doro_tick_robustness import read_source, strip_comments

TYPE = r"(?:bool|int|float|string|[A-Z]\w*)"
VARIABLE = re.compile(rf"^{TYPE} (?:Property )?(\w+)(?: = (.+?))?(?: Auto)?$")
FUNCTION = re.compile(rf"^(?:(?:{TYPE} )?Function|Event) (\w+)\((.*)\)$")
CASTS = {"int": "int({})", "float": "float({})"}


def _expression(text: str) -> str:
    text = re.sub(r"([\w.]+(?:\([^()]*\))?) as (\w+)", lambda m: CASTS.get(m[2], "{}").format(m[1]), text)
    text = text.replace("&&", " and ").replace("||", " or ")
    text = re.sub(r"!(?!=)", " not ", text)
    # Papyrus는 문자열에 숫자를 바로 이어 붙인다
    return re.sub(r'("[^"]*") \+ ([^+]+?) \+ (")', r"\1 + str(\2) + \3", text).strip()


def load_script(name: str, engine: dict[str, object]) -> dict[str, object]:
    """스크립트의 변수와 함수를 담은 이름 공간을 돌려준다. 값을 읽고 바꿀 수 있다."""
    lines = [line.strip() for line in strip_comments(read_source(name)).splitlines()]
    lines = [line for line in lines if line and not line.startswith("Scriptname")]
    variables, functions, depth = [], [], None
    for line in lines:
        if depth is None:
            if match := FUNCTION.match(line):
                parameters = ", ".join(part.split()[1] for part in match[2].split(", ") if part)
                functions.append(f"def {match[1]}({parameters}):")
                depth, taken = 1, set(re.findall(r"\w+", parameters))
                functions.append(f"    @GLOBALS@{sorted(taken)}")
            elif match := VARIABLE.match(line):
                variables.append((match[1], match[2] or "None"))
            else:
                raise SyntaxError(f"{name}: {line}")
            continue
        word = line.split("(")[0].split()[0].lower()
        if word in ("endfunction", "endevent"):
            depth = None
            continue
        if word in ("endif", "endwhile"):
            depth -= 1
            continue
        if word in ("elseif", "else"):
            depth -= 1
        pad = "    " * depth
        if word in ("if", "elseif", "while"):
            functions.append(f"{pad}{word.replace('else', 'el')} {_expression(line[len(word):])}:")
            depth += 1
        elif word == "else":
            functions.append(f"{pad}else:")
            depth += 1
        elif match := VARIABLE.match(line):
            functions.append(f"{pad}{match[1]} = {_expression(match[2] or 'None')}")
        else:
            functions.append(f"{pad}{_expression(line)}")
    names = [variable for variable, _ in variables]
    code = "\n".join(functions)
    code = re.sub(
        r"@GLOBALS@(\[.*\])",
        lambda m: "global " + ", ".join(n for n in names if f"'{n}'" not in m[1]),
        code,
    )
    space = {"true": True, "false": False, **engine}
    exec("\n".join(f"{n} = {_expression(v)}" for n, v in variables), space)
    exec(compile(code, name, "exec"), space)
    return space
