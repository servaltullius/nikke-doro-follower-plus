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
    if header not in code:
        raise AssertionError(f"함수를 찾을 수 없습니다: {header}")
    return code.split(header, 1)[1].split("EndFunction", 1)[0]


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

    expect_contains("DoroFollowerController.psc", controller, "float Property FollowCatchUpRadius = 120.0 Auto")
    expect_contains("DoroFollowerController.psc", controller, "float Property FollowRadius = 48.0 Auto")
    expect_contains("DoroFollowerController.psc", controller, "float Function GetFollowCatchUpRadius()")
    expect_contains("DoroFollowerController.psc", controller, "float Function GetFollowRadius()")
    expect_contains("DoroFollowerController.psc", controller, "float Function GetLoadRecoveryVerticalDistance()")
    expect_contains("DoroFollowerController.psc", controller, "Self.KeepOffsetFromActor(player, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, GetFollowCatchUpRadius(), GetFollowRadius())")
    expect_contains("DoroFollowerController.psc", controller, "Self.MoveTo(player, 0.0, offsetY, offsetZ, false)")
    expect_not_contains("DoroFollowerController.psc", controller, "Self.SetPosition(")
    controller_code = strip_comments(controller)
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

    expect_contains("DoroAutoTeleport.psc", auto, "float Property FollowCatchUpRadius = 120.0 Auto")
    expect_contains("DoroAutoTeleport.psc", auto, "float Property FollowRadius = 48.0 Auto")
    expect_contains("DoroAutoTeleport.psc", auto, "float Property VerticalTeleportDistance = 160.0 Auto")
    expect_contains("DoroAutoTeleport.psc", auto, "Self.KeepOffsetFromActor(player, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, GetFollowCatchUpRadius(), GetFollowRadius())")
    expect_contains("DoroAutoTeleport.psc", auto, "Function PlaceAtPlayerLevel(Actor player)")
    expect_contains("DoroAutoTeleport.psc", auto, "Math.abs(Self.GetPositionZ() - player.GetPositionZ())")
    expect_contains("DoroAutoTeleport.psc", auto, "Self.MoveTo(player, 0.0, offsetY, offsetZ, false)")
    expect_not_contains("DoroAutoTeleport.psc", auto, "Self.SetPosition(")
    auto_code = strip_comments(auto)
    teleport_check = function_body(auto_code, "Function RunTeleportCheck()")
    expect_contains(
        "DoroAutoTeleport.RunTeleportCheck",
        teleport_check,
        "bool trackStuck = dist >= GetStuckTeleportDistance()",
    )
    expect_contains(
        "DoroAutoTeleport.RunTeleportCheck",
        teleport_check,
        "if verticalGap > GetVerticalTeleportDistance()",
    )
    vertical_candidate = if_body(
        teleport_check, "verticalGap > GetVerticalTeleportDistance()"
    )
    expect_contains(
        "DoroAutoTeleport.RunTeleportCheck vertical candidate",
        vertical_candidate,
        "trackStuck = true",
    )
    expect_not_contains(
        "DoroAutoTeleport.RunTeleportCheck vertical candidate",
        vertical_candidate,
        "TeleportNearPlayer(",
    )
    expect_contains(
        "DoroAutoTeleport.RunTeleportCheck",
        teleport_check,
        "if trackStuck && IsApproachStuck(dist)",
    )
    expect_not_contains(
        "DoroAutoTeleport.RunTeleportCheck",
        teleport_check,
        "needsTeleport = true",
    )

    approach_stuck = function_body(
        auto_code, "bool Function IsApproachStuck(float dist)"
    )
    expect_contains(
        "DoroAutoTeleport.IsApproachStuck",
        approach_stuck,
        "if LastApproachDistance <= 0.0",
    )
    expect_contains(
        "DoroAutoTeleport.IsApproachStuck",
        approach_stuck,
        "if dist <= (LastApproachDistance - GetApproachProgressDistance())",
    )
    if approach_stuck.count("LastApproachDistance = dist") != 2:
        raise AssertionError(
            "IsApproachStuck must update its baseline only on initialization and cumulative progress"
        )
    expect_not_contains(
        "DoroAutoTeleport.IsApproachStuck",
        approach_stuck,
        "dist < GetStuckTeleportDistance()",
    )

    # 추종 반경/재배치는 Controller와 AutoTeleport의 책임이다.
    # 회복 스크립트에 같은 설정이 남아 있으면 CK에서 조정해도 효과가 없는 dead property가 된다.
    expect_not_contains("DoroHealer.psc", healer, "FollowCatchUpRadius")
    expect_not_contains("DoroHealer.psc", healer, "FollowRadius")
    expect_not_contains("DoroHealer.psc", healer, "Function PlaceAtPlayerLevel(Actor player)")
    expect_not_contains("DoroHealer.psc", healer, "Self.SetPosition(")

    print("Doro vertical close follow checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
