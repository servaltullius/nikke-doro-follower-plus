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


def main() -> int:
    controller = read_source("DoroFollowerController.psc")
    auto = read_source("DoroAutoTeleport.psc")
    healer = read_source("DoroHealer.psc")

    expect_contains("DoroFollowerController.psc", controller, "bool Function NeedsLoadRecovery()")
    expect_contains("DoroFollowerController.psc", controller, "float Property LoadRecoveryDistance")
    expect_contains("DoroFollowerController.psc", controller, "float Property LoadRecoveryVerticalDistance")
    expect_contains("DoroFollowerController.psc", controller, "if !Self.Is3DLoaded()")
    expect_contains("DoroFollowerController.psc", controller, "Self.GetDistance(player) > GetLoadRecoveryDistance()")
    expect_contains("DoroFollowerController.psc", controller, "if !NeedsLoadRecovery()")
    expect_contains("DoroFollowerController.psc", controller, "Function PlaceNearPlayer(Actor player)")

    expect_contains("DoroAutoTeleport.psc", auto, "float Property ApproachDistance = 120.0 Auto")
    expect_contains("DoroAutoTeleport.psc", auto, "float Property VerticalTeleportDistance")
    expect_contains("DoroAutoTeleport.psc", auto, "float Property StuckTeleportDistance")
    expect_contains("DoroAutoTeleport.psc", auto, "int Property StuckCheckLimit")
    expect_contains("DoroAutoTeleport.psc", auto, "float Function GetApproachDistance()")
    expect_contains("DoroAutoTeleport.psc", auto, "if ApproachDistance <= 0.0 || ApproachDistance > 180.0")
    expect_contains("DoroAutoTeleport.psc", auto, "return 120.0")
    expect_contains("DoroAutoTeleport.psc", auto, "float Function GetTeleportDistance()")
    expect_contains("DoroAutoTeleport.psc", auto, "float Function GetCombatTeleportDistance()")
    expect_contains("DoroAutoTeleport.psc", auto, "Function ApproachPlayer(Actor player)")
    expect_contains("DoroAutoTeleport.psc", auto, "bool Function IsApproachStuck(float dist)")
    expect_contains("DoroAutoTeleport.psc", auto, "Math.abs(Self.GetPositionZ() - player.GetPositionZ())")
    expect_contains("DoroAutoTeleport.psc", auto, "elseif dist > GetApproachDistance()")
    expect_not_contains("DoroAutoTeleport.psc", auto, "PathToReference(")

    expect_contains("DoroHealer.psc", healer, "Function RunHealCheck()")
    heal_body = healer.split("Function RunHealCheck()", 1)[1]
    expect_not_contains("DoroHealer.RunHealCheck", heal_body, "RepositionNearPlayer(")
    expect_not_contains("DoroHealer.RunHealCheck", heal_body, "Self.KeepOffsetFromActor(")

    # AutoTeleport는 스스로 다음 실행을 예약하지 않는다.
    expect_contains("DoroAutoTeleport.psc", auto, "Function RunTeleportCheck()")
    expect_not_contains("DoroAutoTeleport.psc", auto, "Event OnUpdate()")
    expect_not_contains("DoroHealer.psc", healer, "Event OnUpdate()")

    print("Doro follow stability checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
