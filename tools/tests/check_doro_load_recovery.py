from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus" / "scripts" / "Source"


def read_source(name: str) -> str:
    return (SOURCE_DIR / name).read_text(encoding="utf-8")


def expect_contains(name: str, source: str, needle: str) -> None:
    if needle not in source:
        raise AssertionError(f"{name} is missing: {needle}")


def expect_not_contains(name: str, source: str, needle: str) -> None:
    if needle in source:
        raise AssertionError(f"{name} still contains forbidden text: {needle}")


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


def function_body(code: str, header: str, terminator: str = "EndFunction") -> str:
    if header not in code:
        raise AssertionError(f"함수/이벤트를 찾을 수 없습니다: {header}")
    return code.split(header, 1)[1].split(terminator, 1)[0]


def if_body(code: str, condition: str) -> str:
    """Return one Papyrus if block body while respecting nested if/endif pairs."""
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
        elif depth == 0 and (
            stripped == "else" or stripped.startswith("elseif ")
        ):
            return "\n".join(body)
        elif stripped == "endif":
            if depth == 0:
                return "\n".join(body)
            depth -= 1
        body.append(line)
    raise AssertionError(f"if block was not closed: {condition}")


def main() -> int:
    controller = read_source("DoroFollowerController.psc")
    auto = read_source("DoroAutoTeleport.psc")
    healer = read_source("DoroHealer.psc")

    expect_contains("DoroFollowerController.psc", controller, "float Property LoadRecoveryDelay")
    expect_contains("DoroFollowerController.psc", controller, "float Property LoadRecoveryVerticalDistance")
    expect_contains(
        "DoroFollowerController.psc",
        controller,
        "float Property LoadRecoveryOffsetY = 120.0 Auto",
    )
    expect_contains("DoroFollowerController.psc", controller, "float Property LoadRecoveryOffsetZ")
    expect_contains("DoroFollowerController.psc", controller, "Function QueueLoadRecovery()")
    expect_contains("DoroFollowerController.psc", controller, "Function RecoverFollowPosition()")
    expect_contains("DoroFollowerController.psc", controller,
                    "LoadRecoveryDueTime = now + ClampFloat(LoadRecoveryDelay, 0.1, 10.0)")
    expect_contains("DoroFollowerController.psc", controller, "bool Function NeedsLoadRecovery()")
    controller_code = strip_comments(controller)
    load_offset = function_body(
        controller_code, "float Function GetLoadRecoveryOffsetY()"
    )
    expect_contains(
        "DoroFollowerController.GetLoadRecoveryOffsetY",
        load_offset,
        "if LoadRecoveryOffsetY < 96.0 || LoadRecoveryOffsetY > 160.0",
    )
    expect_contains(
        "DoroFollowerController.GetLoadRecoveryOffsetY",
        load_offset,
        "return 120.0",
    )
    needs_recovery = function_body(
        controller_code, "bool Function NeedsLoadRecovery()"
    )
    expect_not_contains(
        "DoroFollowerController.NeedsLoadRecovery",
        needs_recovery,
        "GetPositionZ()",
    )
    expect_not_contains(
        "DoroFollowerController.NeedsLoadRecovery",
        needs_recovery,
        "GetLoadRecoveryVerticalDistance()",
    )
    expect_contains("DoroFollowerController.psc", controller, "Self.MoveTo(player, 0.0, offsetY, offsetZ, false)")
    expect_contains("DoroFollowerController.psc", controller, "Self.MoveToIfUnloaded(player, 0.0, offsetY, offsetZ)")
    expect_contains("DoroFollowerController.psc", controller, "QueueLoadRecovery()")
    expect_contains("DoroFollowerController.psc", controller, "Event OnUpdate()")
    expect_not_contains("DoroFollowerController.psc", controller, "Self.SetPosition(")
    expect_not_contains("DoroFollowerController.psc", controller, "Event OnPlayerLoadGame()")

    # 언로드 상태 복귀는 Controller의 틱이 전담한다.
    # (예전에는 OnUnload에서 타이머를 꺼버려 이 경로에 도달할 수 없었다.)
    on_update = function_body(controller_code, "Event OnUpdate()", "EndEvent")
    unloaded_update = if_body(on_update, "!Self.Is3DLoaded()")
    expect_contains(
        "DoroFollowerController.OnUpdate unloaded branch",
        unloaded_update,
        "PlaceNearPlayer(player)",
    )
    place_near_player = function_body(
        controller_code, "Function PlaceNearPlayer(Actor player)"
    )
    expect_contains(
        "DoroFollowerController.PlaceNearPlayer",
        place_near_player,
        "Self.MoveToIfUnloaded(player, 0.0, offsetY, offsetZ)",
    )
    expect_contains("DoroFollowerController.psc", controller, "float Property UnloadedTickInterval")
    unload_body = function_body(controller_code, "Event OnUnload()", "EndEvent")
    expect_not_contains("DoroFollowerController.OnUnload", unload_body, "UnregisterForUpdate()")

    expect_contains(
        "DoroAutoTeleport.psc",
        auto,
        "float Property TeleportOffsetY = 120.0 Auto",
    )
    expect_contains("DoroAutoTeleport.psc", auto, "float Property TeleportOffsetZ")
    auto_code = strip_comments(auto)
    teleport_offset = function_body(
        auto_code, "float Function GetTeleportOffsetY()"
    )
    expect_contains(
        "DoroAutoTeleport.GetTeleportOffsetY",
        teleport_offset,
        "if TeleportOffsetY < 96.0 || TeleportOffsetY > 160.0",
    )
    expect_contains(
        "DoroAutoTeleport.GetTeleportOffsetY",
        teleport_offset,
        "return 120.0",
    )
    expect_contains("DoroAutoTeleport.psc", auto, "Self.MoveTo(player, 0.0, offsetY, offsetZ, false)")
    expect_contains("DoroAutoTeleport.psc", auto, "Self.MoveToIfUnloaded(player, 0.0, offsetY, offsetZ)")
    expect_not_contains("DoroAutoTeleport.psc", auto, "Self.SetPosition(")
    expect_not_contains("DoroAutoTeleport.psc", auto, "Event OnPlayerLoadGame()")

    expect_contains("DoroHealer.psc", healer, "Function RunHealCheck()")
    expect_not_contains("DoroHealer.psc", healer, "Self.SetPosition(")
    expect_not_contains("DoroHealer.psc", healer, "Event OnPlayerLoadGame()")
    # 회복 스크립트는 더 이상 위치를 옮기지 않는다.
    expect_not_contains("DoroHealer.psc", healer, "Self.MoveTo(")
    expect_not_contains("DoroHealer.psc", healer, "Self.MoveToIfUnloaded(")

    print("Doro load recovery checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
