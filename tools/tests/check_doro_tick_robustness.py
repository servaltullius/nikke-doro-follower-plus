"""공용 틱이 폭주하거나 동면하지 않는지 검증한다.

DoroFollowerController는 이 모드의 유일한 update 타이머 소유자다.
ScheduleTick()이 delay를 [0.1, 60.0]으로 클램프하므로, due time 관리가 어긋나면
두 가지 병리가 생긴다.

1. due time이 영영 전진하지 않으면  -> delay가 항상 음수 -> 0.1초로 클램프
   -> 초당 10회 틱이 영구화된다. (헬퍼 스크립트 캐스팅이 None을 반환하는 경우)
2. due time이 이전 세션의 값으로 남으면 -> Utility.GetCurrentRealTime()이 게임 재시작마다
   0부터 다시 흐르므로 '미래'로 보이고, 그 차이만큼 폴링이 통째로 멈춘다.
   RepairDueTimes()의 문턱이 느슨하면 최대 문턱값만큼 동면한다.
"""

from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus" / "scripts" / "Source"


def read_source(name: str) -> str:
    return (SOURCE_DIR / name).read_text(encoding="utf-8")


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


def function_body(code: str, header: str) -> str:
    """`Function foo(...)` 또는 `Event foo()` 한 개의 본문을 잘라낸다."""
    if header not in code:
        raise AssertionError(f"함수/이벤트를 찾을 수 없습니다: {header}")
    tail = code.split(header, 1)[1]
    end = min(
        (i for i in (tail.find("\nEndFunction"), tail.find("\nEndEvent")) if i != -1),
        default=-1,
    )
    if end == -1:
        raise AssertionError(f"{header} 의 끝을 찾을 수 없습니다")
    return tail[:end]


def if_else_branches(code: str, condition: str) -> tuple[str, str]:
    """같은 깊이의 if/else 두 분기를 반환한다."""
    lines = code.splitlines()
    starts = [
        i for i, line in enumerate(lines) if line.strip() == f"if {condition}"
    ]
    if len(starts) != 1:
        raise AssertionError(
            f"if block count is {len(starts)}, expected exactly 1: {condition}"
        )

    depth = 0
    current = []
    if_lines = current
    else_lines = None
    for line in lines[starts[0] + 1 :]:
        stripped = line.strip().lower()
        if stripped.startswith("if "):
            depth += 1
        elif stripped == "endif":
            if depth == 0:
                if else_lines is None:
                    raise AssertionError(f"if block has no same-depth else: {condition}")
                return "\n".join(if_lines), "\n".join(else_lines)
            depth -= 1
        elif stripped == "else" and depth == 0:
            else_lines = []
            current = else_lines
            continue
        current.append(line)

    raise AssertionError(f"if block was not closed: {condition}")


def if_body(code: str, condition: str) -> str:
    """중첩 if를 보존한 채 한 if 블록 전체를 반환한다."""
    lines = code.splitlines()
    starts = [
        i for i, line in enumerate(lines) if line.strip() == f"if {condition}"
    ]
    if len(starts) != 1:
        raise AssertionError(
            f"if block count is {len(starts)}, expected exactly 1: {condition}"
        )

    depth = 0
    body = []
    for line in lines[starts[0] + 1 :]:
        stripped = line.strip().lower()
        if stripped.startswith("if "):
            depth += 1
        elif stripped == "endif":
            if depth == 0:
                return "\n".join(body)
            depth -= 1
        body.append(line)

    raise AssertionError(f"if block was not closed: {condition}")


def float_literal(code: str, func_name: str) -> float:
    """`float Function name()` 이 반환하는 상수 리터럴을 읽는다."""
    body = function_body(code, f"float Function {func_name}()")
    m = re.search(r"return\s+([0-9]+\.[0-9]+)", body)
    if not m:
        raise AssertionError(f"{func_name}() 가 상수 float를 반환하지 않습니다")
    return float(m.group(1))


def clamp_upper(code: str, func_name: str) -> float:
    """`ClampFloat(x, low, high)` 의 high 값을 읽는다."""
    body = function_body(code, f"float Function {func_name}()")
    uppers = re.findall(r"ClampFloat\([^,]+,\s*[0-9.]+\s*,\s*([0-9]+\.[0-9]+)\s*\)", body)
    if not uppers:
        raise AssertionError(f"{func_name}() 안에서 ClampFloat 상한을 찾을 수 없습니다")
    return max(float(u) for u in uppers)


def main() -> int:
    failures = []

    controller = strip_comments(read_source("DoroFollowerController.psc"))
    auto = strip_comments(read_source("DoroAutoTeleport.psc"))
    healer = strip_comments(read_source("DoroHealer.psc"))

    # ------------------------------------------------------------------
    # A. RepairDueTimes 의 문턱이 실제 due 지평과 일치하는가
    # ------------------------------------------------------------------
    repair = function_body(controller, "Function RepairDueTimes(float now)")

    if "600.0" in repair:
        failures.append(
            "RepairDueTimes: 문턱 600.0이 남아 있습니다. 재시작 후 최대 600초 동안 "
            "텔레포트/힐/로드복구가 전부 멈춥니다."
        )

    for field in ("TeleportDueTime", "HealDueTime", "LoadRecoveryDueTime", "PassiveRefreshDueTime"):
        if field not in repair:
            failures.append(f"RepairDueTimes: {field} 를 복구하지 않습니다")

    try:
        check_horizon = float_literal(controller, "GetMaxCheckHorizon")
        load_horizon = float_literal(controller, "GetMaxLoadRecoveryHorizon")
    except AssertionError as exc:
        failures.append(str(exc))
        check_horizon = load_horizon = None

    if check_horizon is not None:
        # 문턱은 헬퍼의 GetCheckInterval() 상한과 같아야 한다.
        # 더 크면 그만큼 동면하고, 더 작으면 정상 due를 잘못 되돌린다.
        for name, code in (("DoroAutoTeleport", auto), ("DoroHealer", healer)):
            try:
                upper = clamp_upper(code, "GetCheckInterval")
            except AssertionError as exc:
                failures.append(f"{name}: {exc}")
                continue
            if upper != check_horizon:
                failures.append(
                    f"GetMaxCheckHorizon()={check_horizon} 이 "
                    f"{name}.GetCheckInterval() 의 상한 {upper} 과 다릅니다"
                )

        queue = function_body(controller, "Function QueueLoadRecovery()")
        repair_pos = queue.find("RepairDueTimes(now)")
        schedule_pos = queue.find("ScheduleNextTick(now)")
        if repair_pos == -1 or schedule_pos == -1 or repair_pos > schedule_pos:
            failures.append(
                "QueueLoadRecovery: 이전 세션 due time을 다음 틱 예약 전에 보정하지 않습니다"
            )
        m = re.search(r"ClampFloat\(LoadRecoveryDelay,\s*[0-9.]+\s*,\s*([0-9]+\.[0-9]+)\s*\)", queue)
        if not m:
            failures.append("QueueLoadRecovery: LoadRecoveryDelay 클램프를 찾을 수 없습니다")
        elif float(m.group(1)) != load_horizon:
            failures.append(
                f"GetMaxLoadRecoveryHorizon()={load_horizon} 이 "
                f"LoadRecoveryDelay 클램프 상한 {m.group(1)} 과 다릅니다"
            )

    # ------------------------------------------------------------------
    # B. 헬퍼를 얻지 못해도 due time 이 전진하는가
    # ------------------------------------------------------------------
    on_update = function_body(controller, "Event OnUpdate()")

    if "float Function GetFallbackInterval()" not in controller:
        failures.append("GetFallbackInterval() 이 없습니다 - 모듈 부재 시 폴백 간격이 필요합니다")

    for due, module_type, module_var, module_getter in (
        (
            "TeleportDueTime",
            "DoroAutoTeleport",
            "teleportModule",
            "GetTeleportModule()",
        ),
        (
            "HealDueTime",
            "DoroHealer",
            "healerModule",
            "GetHealerModule()",
        ),
    ):
        try:
            due_block = if_body(on_update, f"now >= {due}")
            declaration = f"{module_type} {module_var} = {module_getter}"
            if due_block.count(declaration) != 1:
                raise AssertionError(
                    f"OnUpdate: {due} 분기의 모듈 선언이 정확히 하나가 아닙니다"
                )

            available, missing = if_else_branches(
                due_block, f"{module_var} != None"
            )
            normal = f"{due} = now + {module_var}.GetCheckInterval()"
            fallback = f"{due} = now + GetFallbackInterval()"
            if available.count(normal) != 1:
                raise AssertionError(
                    f"OnUpdate: {module_var} 사용 가능 분기가 {due} 를 정상 간격으로 갱신하지 않습니다"
                )
            if fallback in available:
                raise AssertionError(
                    f"OnUpdate: {due} fallback이 모듈 사용 가능 분기에 있습니다"
                )
            if missing.count(fallback) != 1 or on_update.count(fallback) != 1:
                raise AssertionError(
                    f"OnUpdate: {module_var} 부재 분기에서 {due} fallback이 정확히 한 번 실행되지 않습니다"
                )
        except AssertionError as exc:
            failures.append(str(exc))

    # ------------------------------------------------------------------
    # 한 틱에 재배치가 두 번 일어나지 않는가
    # MoveToIfUnloaded 는 3D 를 동기적으로 붙이지 않으므로, 로드 복구가 옮긴 직후에도
    # !Is3DLoaded() 가 여전히 참이다. 가드가 없으면 PlaceNearPlayer 와 ApplyCurrentMode 가
    # 같은 OnUpdate 안에서 두 번 실행된다.
    # ------------------------------------------------------------------
    if "bool Function RecoverFollowPosition()" not in controller:
        failures.append(
            "RecoverFollowPosition() 이 bool 을 반환하지 않습니다. "
            "재배치 여부를 호출자가 알 수 없어 같은 틱에 중복 실행됩니다."
        )
    if "placedThisTick = RecoverFollowPosition()" not in on_update:
        failures.append("OnUpdate 가 RecoverFollowPosition() 의 반환값을 받지 않습니다")
    if "if !placedThisTick" not in on_update:
        failures.append(
            "OnUpdate 의 언로드 분기가 placedThisTick 으로 가드되지 않습니다. "
            "로드 복구가 발동한 틱에서 MoveToIfUnloaded 가 두 번 호출됩니다."
        )

    if check_horizon is not None:
        try:
            fallback = float_literal(controller, "GetFallbackInterval")
            if not 0.1 < fallback <= check_horizon:
                failures.append(
                    f"GetFallbackInterval()={fallback} 은 "
                    f"(0.1, {check_horizon}] 범위여야 합니다"
                )
        except AssertionError as exc:
            failures.append(str(exc))

    if failures:
        raise AssertionError("\n".join(failures))

    print("Doro tick robustness checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
