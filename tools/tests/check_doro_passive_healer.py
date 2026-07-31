from pathlib import Path
import struct
import sys


ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus" / "scripts" / "Source"
ESP_PATH = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus" / "AE_StellarBlade_Doro.esp"
DORO_NPC_FORMID = 0x01000800


def read_source(name: str) -> str:
    return (SOURCE_DIR / name).read_text(encoding="utf-8")


def expect_contains(name: str, source: str, needle: str) -> None:
    if needle not in source:
        raise AssertionError(f"{name} is missing: {needle}")


def expect_not_contains(name: str, source: str, needle: str) -> None:
    if needle in source:
        raise AssertionError(f"{name} still contains forbidden text: {needle}")


def read_doro_aidt() -> bytes:
    data = ESP_PATH.read_bytes()
    offset = 0

    while offset < len(data):
        signature = data[offset:offset + 4]
        if signature == b"GRUP":
            offset += 24
            continue

        if offset + 24 > len(data):
            break

        size = struct.unpack_from("<I", data, offset + 4)[0]
        form_id = struct.unpack_from("<I", data, offset + 12)[0]
        if signature == b"NPC_" and form_id == DORO_NPC_FORMID:
            record = data[offset + 24:offset + 24 + size]
            sub_offset = 0
            while sub_offset < len(record):
                sub_signature = record[sub_offset:sub_offset + 4]
                sub_size = struct.unpack_from("<H", record, sub_offset + 4)[0]
                payload = record[sub_offset + 6:sub_offset + 6 + sub_size]
                if sub_signature == b"AIDT":
                    return payload
                sub_offset += 6 + sub_size

        offset += 24 + size

    raise AssertionError("Doro NPC AIDT record was not found")


def main() -> int:
    controller = read_source("DoroFollowerController.psc")
    healer = read_source("DoroHealer.psc")

    expect_contains("DoroFollowerController.psc", controller, "Function ApplyPassiveMode()")
    expect_contains("DoroFollowerController.psc", controller, "Self.SetGhost(true)")
    expect_contains("DoroFollowerController.psc", controller, "Self.SetPlayerTeammate(false, false)")
    expect_contains("DoroFollowerController.psc", controller, 'Self.SetActorValue("Aggression", 0.0)')
    expect_contains("DoroFollowerController.psc", controller, 'Self.SetActorValue("Assistance", 0.0)')
    expect_contains("DoroFollowerController.psc", controller, 'Self.SetActorValue("Confidence", 0.0)')
    expect_contains("DoroFollowerController.psc", controller, "if Self.GetCombatState() != 0")
    expect_contains("DoroFollowerController.psc", controller, "Self.StopCombat()")
    expect_contains("DoroFollowerController.psc", controller, "Self.StopCombatAlarm()")
    expect_not_contains("DoroFollowerController.psc", controller, "Self.SetPlayerTeammate(true")

    expect_contains("DoroHealer.psc", healer, "float Property HealThreshold = 0.75 Auto")
    expect_contains("DoroHealer.psc", healer, "float Property HealCooldown = 3.0 Auto")
    expect_contains("DoroHealer.psc", healer, "float Function GetHealThreshold()")
    expect_contains("DoroHealer.psc", healer, "float Function GetHealCooldown()")
    expect_contains("DoroHealer.psc", healer, "float Function GetHealRange()")
    expect_contains("DoroHealer.psc", healer, "Function RepairSessionTimers(float now)")
    expect_contains("DoroHealer.psc", healer, "if LastHealTime > now")
    expect_contains("DoroHealer.psc", healer, "LastHealTime = now - GetHealCooldown()")
    expect_contains("DoroHealer.psc", healer, "if LastNotifyTime > now")
    expect_contains("DoroHealer.psc", healer, "if hpPercent > GetHealThreshold()")
    expect_contains("DoroHealer.psc", healer, "if (now - LastHealTime) < GetHealCooldown()")
    expect_contains("DoroHealer.psc", healer, "if Self.GetDistance(player) > GetHealRange()")
    expect_not_contains("DoroHealer.psc", healer, "Event OnPlayerLoadGame()")

    # passive 설정은 DoroFollowerController.ApplyPassiveMode()가 단독으로 담당한다.
    # 헬퍼가 같은 값을 중복 설정하면 유지보수 중 서로 어긋난다.
    for forbidden in (
        "Self.SetGhost(",
        "Self.SetPlayerTeammate(",
        "Self.SetActorValue(",
        "Self.StopCombat(",
        "Function KeepPassive()",
    ):
        expect_not_contains("DoroHealer.psc", healer, forbidden)

    # 힐 판정은 Controller의 틱에서 호출되는 RunHealCheck()에만 존재해야 한다.
    expect_contains("DoroHealer.psc", healer, "Function RunHealCheck()")
    heal_body = healer.split("Function RunHealCheck()", 1)[1]
    expect_not_contains("DoroHealer.RunHealCheck", heal_body, "RepositionNearPlayer(")
    expect_not_contains("DoroHealer.RunHealCheck", heal_body, "KeepOffsetFromActor(")

    aidt = read_doro_aidt()
    if len(aidt) <= 5 or aidt[0] != 0 or aidt[1] != 0 or aidt[5] != 0:
        raise AssertionError(
            "Doro ESP must use passive AIDT values "
            f"(Aggression/Confidence/Assistance), got {list(aidt[:6])}"
        )

    print("Doro passive healer checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
