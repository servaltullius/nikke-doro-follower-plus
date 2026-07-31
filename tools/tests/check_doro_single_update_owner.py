"""도로롱 액터의 update 타이머 소유자가 하나뿐인지 검증한다.

Papyrus의 update 등록은 스크립트 인스턴스가 아니라 Form 단위다.
Bethesda 번들 원본 Form.psc의 선언 주석:

    ; Register for a single OnUpdate event, in afInterval seconds.
    ;   All scripts attached to this form will get the update events
    Function RegisterForSingleUpdate(float afInterval) native

    ; Unregister for OnUpdate events, all attached scripts will stop getting update events
    Function UnregisterForUpdate() native

따라서 같은 액터에 붙은 여러 스크립트가 각자 등록하면 서로의 주기를 덮어쓰고,
어느 하나가 해제하면 전부 멈춘다. 도로롱 NPC(0x01000800)에는 네 개의 스크립트가
붙어 있으므로, 등록/해제 호출은 DoroFollowerController 한 곳에만 존재해야 한다.
"""

from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus" / "scripts" / "Source"

# 도로롱 NPC_ 레코드의 VMAD에 바인딩된 스크립트들 (rebuild_doro_esp.py 참조)
ACTOR_SCRIPTS = [
    "DoroFollowerController.psc",
    "DoroAutoTeleport.psc",
    "DoroHealer.psc",
    "DoroStorageKeeper.psc",
]

TIMER_OWNER = "DoroFollowerController.psc"

REGISTRATION_CALLS = (
    "RegisterForSingleUpdate(",
    "RegisterForUpdate(",
    "UnregisterForUpdate(",
    "RegisterForSingleUpdateGameTime(",
    "RegisterForUpdateGameTime(",
    "UnregisterForUpdateGameTime(",
)

SELF_TIMER_CALL = re.compile(
    r"(?:(?P<receiver>[A-Za-z_][A-Za-z0-9_]*)\.)?"
    r"(?P<call>" + "|".join(re.escape(call[:-1]) for call in REGISTRATION_CALLS) + r")\("
)

ALLOWED_OWNER_BLOCK = re.compile(
    r"(?ms)^\s*(?:[A-Za-z_][A-Za-z0-9_]*\s+)?Function\s+"
    r"(?:ScheduleTick|StopTicking)\b.*?^\s*EndFunction\s*$"
)


def strip_comments(source: str) -> str:
    """줄 주석(;)과 docstring({...})을 제거해 실제 코드만 남긴다."""
    out = []
    in_doc = False
    for line in source.splitlines():
        if in_doc:
            if "}" in line:
                line = line.split("}", 1)[1]
                in_doc = False
            else:
                continue
        if "{" in line:
            head, rest = line.split("{", 1)
            if "}" in rest:
                line = head + rest.split("}", 1)[1]
            else:
                line = head
                in_doc = True
        if ";" in line:
            line = line.split(";", 1)[0]
        out.append(line)
    return "\n".join(out)


def find_self_timer_calls(code: str) -> list[str]:
    """Self/unqualified timer calls only; calls on another Form are independent.

    `legacyAnimalAlias.UnregisterForUpdateGameTime()` clears the vanilla animal
    alias timer, not the Doro actor's shared update registration.
    """
    found = set()
    for match in SELF_TIMER_CALL.finditer(code):
        receiver = match.group("receiver")
        if receiver is None or receiver.lower() == "self":
            found.add(match.group("call") + "(")
    return sorted(found)


def main() -> int:
    failures = []

    for name in ACTOR_SCRIPTS:
        path = SOURCE_DIR / name
        if not path.exists():
            failures.append(f"{name}: 소스를 찾을 수 없습니다")
            continue

        code = strip_comments(path.read_text(encoding="utf-8"))
        found = find_self_timer_calls(code)

        if name == TIMER_OWNER:
            if not found:
                failures.append(
                    f"{name}: 타이머 소유자인데 update 등록 호출이 하나도 없습니다"
                )
        elif found:
            failures.append(
                f"{name}: update 등록 호출이 남아 있습니다 -> {', '.join(found)}. "
                f"등록은 Form 단위이므로 {TIMER_OWNER}의 타이머까지 덮어쓰거나 해제합니다."
            )

    # 소유자 안에서도 등록 호출은 ScheduleTick/StopTicking 두 함수에만 있어야 한다.
    # 허용 블록을 제거한 나머지 전체를 검사하므로 Function뿐 아니라 Event도 포함된다.
    owner_code = strip_comments((SOURCE_DIR / TIMER_OWNER).read_text(encoding="utf-8"))
    allowed_blocks = ALLOWED_OWNER_BLOCK.findall(owner_code)
    if len(allowed_blocks) != 2:
        failures.append(
            f"{TIMER_OWNER}: ScheduleTick/StopTicking 허용 블록을 정확히 2개 찾지 못했습니다"
        )
    remaining_owner = ALLOWED_OWNER_BLOCK.sub("", owner_code)
    stray_calls = find_self_timer_calls(remaining_owner)
    if stray_calls:
        failures.append(
            f"{TIMER_OWNER}: ScheduleTick/StopTicking 밖에 Self update 호출이 있습니다 -> "
            f"{', '.join(stray_calls)}"
        )

    if failures:
        raise AssertionError("\n".join(failures))

    print("Doro single update owner checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
