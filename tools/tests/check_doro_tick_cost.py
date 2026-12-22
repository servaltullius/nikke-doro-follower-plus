"""공용 틱이 매번 불필요한 네이티브 호출을 반복하지 않는지 검증한다.

틱은 동행 중 1~2초마다 돈다(힐 2초, 전투 중 1초). 1.1.4까지는 매 틱마다 passive 설정
6종(SetGhost, SetPlayerTeammate, AV 3개, 전투 확인)과 충돌 해제를 두 번씩 다시 걸었다.
언로드 중에는 5초마다 위치 이동에 더해 ApplyCurrentMode() 전체를 반복했다.
Papyrus 네이티브 호출은 대부분 메인 스레드를 기다리므로, 이 반복은 그대로 스크립트 부하가 된다.

지켜야 할 구조:
1. 언로드 분기는 위치만 옮긴다. 3D가 붙으면 OnLoad/OnCellAttach의 ApplyCurrentMode()가
   설정을 적용한다.
2. 로드 분기는 충돌 해제와 손발 높이 한계 해제만 매 틱 재적용한다. 캐릭터 컨트롤러와 발 맞춤이
   이벤트 없이 다시 만들어질 수 있다.
3. passive 설정은 PassiveRefreshDueTime 주기 또는 전투 상태일 때만 다시 건다. 그 due도
   RepairDueTimes()가 이전 세션 값을 보정해야 한다.
4. 충돌 해제가 빠지지 않도록 ApplyCurrentMode()는 ApplyPassiveMode() 전에 직접 적용하고,
   PlaceNearPlayer()는 로드 상태에서 MoveTo 직후에 적용한다.
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_doro_tick_robustness import (  # noqa: E402
    float_literal,
    function_body,
    if_body,
    if_else_branches,
    read_source,
    strip_comments,
)

ENSURE = "EnsureCharacterCollisionDisabled()"
ENSURE_LIMBS = "EnsureRaisedLimbs()"
PASSIVE_GUARD = "now >= PassiveRefreshDueTime || Self.IsInCombat()"


def main() -> int:
    code = strip_comments(read_source("DoroFollowerController.psc"))
    failures = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    try:
        on_update = function_body(code, "Event OnUpdate()")
        unloaded, loaded = if_else_branches(on_update, "!Self.Is3DLoaded()")
        for call in ("ApplyCurrentMode()", "ApplyPassiveMode()", ENSURE, ENSURE_LIMBS):
            check(
                call not in unloaded,
                f"OnUpdate 언로드 분기가 {call}를 매 틱 반복합니다 (OnLoad/OnCellAttach가 담당)",
            )
        check("PlaceNearPlayer(player)" in unloaded, "OnUpdate 언로드 분기가 위치 복귀를 하지 않습니다")
        check(ENSURE in loaded, "OnUpdate 로드 분기가 충돌 해제를 매 틱 재적용하지 않습니다")
        check(ENSURE_LIMBS in loaded, "OnUpdate 로드 분기가 손발 높이 한계 해제를 매 틱 재적용하지 않습니다")

        check(
            on_update.count("ApplyPassiveMode()") == 1,
            f"OnUpdate의 ApplyPassiveMode() 호출이 {on_update.count('ApplyPassiveMode()')}개입니다 (1개여야 함)",
        )
        refresh = if_body(loaded, PASSIVE_GUARD)
        check("ApplyPassiveMode()" in refresh, "ApplyPassiveMode()가 PassiveRefreshDueTime 가드 밖에 있습니다")
        check(
            "PassiveRefreshDueTime = now + GetPassiveRefreshInterval()" in refresh,
            "passive 재적용 후 PassiveRefreshDueTime을 전진시키지 않습니다 (매 틱 재적용으로 회귀)",
        )
    except AssertionError as exc:
        failures.append(f"OnUpdate 구조: {exc}")

    try:
        interval = float_literal(code, "GetPassiveRefreshInterval")
        check(5.0 <= interval <= 60.0, f"GetPassiveRefreshInterval()={interval}는 [5, 60] 범위여야 합니다")
    except AssertionError as exc:
        failures.append(str(exc))

    repair = function_body(code, "Function RepairDueTimes(float now)")
    check(
        "PassiveRefreshDueTime > now + GetPassiveRefreshInterval()" in repair,
        "RepairDueTimes가 PassiveRefreshDueTime의 이전 세션 값을 보정하지 않습니다",
    )

    passive = function_body(code, "Function ApplyPassiveMode()")
    check(ENSURE not in passive, "ApplyPassiveMode()가 충돌 해제를 중복 호출합니다 (호출자가 먼저 적용)")

    apply_mode = function_body(code, "Function ApplyCurrentMode()")
    ensure_pos = apply_mode.find(ENSURE)
    passive_pos = apply_mode.find("ApplyPassiveMode()")
    check(
        ensure_pos != -1 and passive_pos != -1 and ensure_pos < passive_pos,
        "ApplyCurrentMode()가 ApplyPassiveMode() 전에 충돌 해제를 적용하지 않습니다",
    )

    check(ENSURE_LIMBS in apply_mode, "ApplyCurrentMode()가 손발 높이 한계를 해제하지 않습니다")

    try:
        place = function_body(code, "Function PlaceNearPlayer(Actor player)")
        place_loaded, place_unloaded = if_else_branches(place, "Self.Is3DLoaded()")
        check(ENSURE in place_loaded, "PlaceNearPlayer()가 MoveTo 직후 충돌 해제를 적용하지 않습니다")
        check(
            ENSURE not in place_unloaded and place.count(ENSURE) == 1,
            "PlaceNearPlayer()가 언로드 상태(컨트롤러 없음)에서도 충돌 해제를 호출합니다",
        )
    except AssertionError as exc:
        failures.append(f"PlaceNearPlayer 구조: {exc}")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1

    print("OK: 언로드 틱은 위치만, 로드 틱은 충돌과 손발 높이 한계 해제만 매번, passive는 주기/전투 시에만 재적용")
    return 0


if __name__ == "__main__":
    sys.exit(main())
