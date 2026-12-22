"""구 1.1 동물 팔로워 상태가 새 도로롱 상태로 완전하게 이전되는지 검증한다."""

from pathlib import Path
import re
import struct
import sys
import zlib


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (
    ROOT
    / "[NoDelete] [001-020]Nikke Doro Follower Plus"
    / "scripts"
    / "Source"
    / "DoroFollowerController.psc"
)
PLUGIN = (
    ROOT
    / "[NoDelete] [001-020]Nikke Doro Follower Plus"
    / "AE_StellarBlade_Doro.esp"
)
DORO_NPC_FORMID = 0x01000800
COMPRESSED = 0x00040000

sys.path.insert(0, str(ROOT))
import rebuild_doro_esp as rebuild  # noqa: E402


EXPECTED_VMAD = {
    "DoroFollowerController": {
        "DoroActiveFaction": 0x01000D8E,
        "DoroWaitFaction": 0x01000D8F,
        "CurrentFollowerFaction": 0x0005C84E,
        "DialogueFollower": 0x000750BA,
    },
    "DoroAutoTeleport": {
        "DoroActiveFaction": 0x01000D8E,
        "DoroWaitFaction": 0x01000D8F,
    },
    "DoroHealer": {
        "DoroActiveFaction": 0x01000D8E,
        "DoroWaitFaction": 0x01000D8F,
        "DoroCheerFaction": 0x01000D9F,
        "DoroTiredFaction": 0x01000DA0,
        "DoroTirelessFaction": 0x01000DA1,
        "DrinkSound": 0x000B6435,
    },
    "DoroStorageKeeper": {
        "StorageContainerBase": 0x01000D87,
    },
}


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


def event_body(code: str, header: str) -> str:
    if header not in code:
        raise AssertionError(f"이벤트를 찾을 수 없습니다: {header}")
    return code.split(header, 1)[1].split("EndEvent", 1)[0]


def if_body(code: str, condition: str, occurrence: int = 0) -> str:
    """Return one Papyrus if block body while respecting nested if/endif pairs."""
    lines = code.splitlines()
    starts = [
        i for i, line in enumerate(lines) if line.strip() == f"if {condition}"
    ]
    if occurrence >= len(starts):
        raise AssertionError(
            f"if block occurrence {occurrence} was not found: {condition}"
        )
    start = starts[occurrence]

    depth = 0
    body = []
    for line in lines[start + 1 :]:
        stripped = line.strip().lower()
        if stripped.startswith("if "):
            depth += 1
        elif stripped == "endif":
            if depth == 0:
                return "\n".join(body)
            depth -= 1
        body.append(line)
    raise AssertionError(f"if block was not closed: {condition}")


def find_doro_vmad() -> bytes:
    data = PLUGIN.read_bytes()
    tes4_size = struct.unpack_from("<I", data, 4)[0]

    def walk(start: int, end: int):
        offset = start
        while offset + 24 <= end:
            signature = data[offset : offset + 4]
            size = struct.unpack_from("<I", data, offset + 4)[0]
            if signature == b"GRUP":
                found = walk(offset + 24, offset + size)
                if found is not None:
                    return found
                offset += size
                continue

            total = 24 + size
            if offset + total > end:
                raise AssertionError(f"ESP record extends past parent @ {offset}")
            formid = struct.unpack_from("<I", data, offset + 12)[0]
            if signature == b"NPC_" and formid == DORO_NPC_FORMID:
                flags = struct.unpack_from("<I", data, offset + 8)[0]
                payload = data[offset + 24 : offset + total]
                if flags & COMPRESSED:
                    expected_size = struct.unpack_from("<I", payload, 0)[0]
                    payload = zlib.decompress(payload[4:])
                    if len(payload) != expected_size:
                        raise AssertionError("Doro NPC decompressed size mismatch")

                sub_offset = 0
                vmads = []
                while sub_offset + 6 <= len(payload):
                    sub_signature = payload[sub_offset : sub_offset + 4]
                    sub_size = struct.unpack_from("<H", payload, sub_offset + 4)[0]
                    sub_data = payload[
                        sub_offset + 6 : sub_offset + 6 + sub_size
                    ]
                    if sub_signature == b"VMAD":
                        vmads.append(sub_data)
                    sub_offset += 6 + sub_size
                if len(vmads) != 1:
                    raise AssertionError(
                        f"Doro NPC VMAD count is {len(vmads)}, expected exactly 1"
                    )
                return vmads[0]

            offset += total
        return None

    vmad = walk(24 + tes4_size, len(data))
    if vmad is None:
        raise AssertionError("Doro NPC record was not found")
    return vmad


def validate_vmad(label: str, vmad: bytes) -> None:
    version, object_format, scripts = rebuild.parse_object_vmad(vmad)
    if (version, object_format) != (5, 2):
        raise AssertionError(
            f"{label}: VMAD header {(version, object_format)} != (5, 2)"
        )
    if set(scripts) != set(EXPECTED_VMAD):
        raise AssertionError(
            f"{label}: scripts {sorted(scripts)} != {sorted(EXPECTED_VMAD)}"
        )

    for script_name, expected_properties in EXPECTED_VMAD.items():
        script = scripts[script_name]
        if script["status"] != 0:
            raise AssertionError(f"{label}: {script_name} status is not 0")
        properties = script["properties"]
        if set(properties) != set(expected_properties):
            raise AssertionError(
                f"{label}: {script_name} properties {sorted(properties)} "
                f"!= {sorted(expected_properties)}"
            )
        for property_name, formid in expected_properties.items():
            expected = {
                "type": 1,
                "status": 1,
                "unused": 0,
                "alias": -1,
                "formid": formid,
            }
            actual = properties[property_name]
            if actual != expected:
                raise AssertionError(
                    f"{label}: {script_name}.{property_name}={actual}, "
                    f"expected={expected}"
                )


def main() -> int:
    code = strip_comments(SOURCE.read_text(encoding="utf-8"))

    if "DialogueFollowerScript Property DialogueFollower Auto" not in code:
        raise AssertionError("DialogueFollower property is missing")

    getter = function_body(
        code, "DialogueFollowerScript Function GetDialogueFollowerQuest()"
    )
    if 'Game.GetFormFromFile(0x000750BA, "Skyrim.esm")' not in getter:
        raise AssertionError("DialogueFollower fallback lookup is missing")

    migrate = function_body(code, "bool Function MigrateLegacyFollower()")
    first_mutation = min(
        migrate.index(needle)
        for needle in (
            "Self.AddToFaction(",
            "legacyAnimalAlias.Clear()",
            "playerAnimalCount.SetValue(",
            'Self.SetActorValue("WaitingForPlayer"',
            "RemoveLegacyFollowerFaction()",
        )
    )
    for guard in (
        "CurrentFollowerFaction == None",
        "DoroActiveFaction == None",
        "DoroWaitFaction == None",
        "followerQuest == None",
        "managedFollowerAlias == None",
        "legacyAnimalAlias == None",
        "playerAnimalCount == None",
    ):
        if guard not in migrate or migrate.index(guard) > first_mutation:
            raise AssertionError(f"migration precondition is late or missing: {guard}")

    required = (
        "ReferenceAlias managedFollowerAlias = followerQuest.pFollowerAlias",
        "if managedFollowerAlias.GetReference() == Self",
        "bool hasLegacyFaction = Self.IsInFaction(CurrentFollowerFaction)",
        "bool legacyAliasIsDoro = legacyAnimalAlias.GetReference() == Self",
        "if !hasLegacyFaction && !legacyAliasIsDoro",
        'bool wasWaiting = Self.GetActorValue("WaitingForPlayer") > 0.0',
        "if wasWaiting && !Self.IsInFaction(DoroWaitFaction)",
        "legacyAnimalAlias.UnregisterForUpdateGameTime()",
        "legacyAnimalAlias.Clear()",
        "playerAnimalCount.SetValue(0.0)",
        'Self.SetActorValue("WaitingForPlayer", 0.0)',
        "Self.SetPlayerTeammate(false, false)",
        "RemoveLegacyFollowerFaction()",
        "return true",
    )
    for needle in required:
        if needle not in migrate:
            raise AssertionError(f"migration behavior is missing: {needle}")

    ordered = (
        'bool wasWaiting = Self.GetActorValue("WaitingForPlayer") > 0.0',
        "Self.AddToFaction(DoroActiveFaction)",
        "Self.AddToFaction(DoroWaitFaction)",
        "legacyAnimalAlias.UnregisterForUpdateGameTime()",
        "legacyAnimalAlias.Clear()",
        "playerAnimalCount.SetValue(0.0)",
        'Self.SetActorValue("WaitingForPlayer", 0.0)',
        "RemoveLegacyFollowerFaction()",
    )
    positions = [migrate.index(needle) for needle in ordered]
    if positions != sorted(positions):
        raise AssertionError("legacy migration operations are in an unsafe order")
    if "DismissAnimal(" in migrate:
        raise AssertionError("migration must not show the vanilla dismissal message")

    protected_follower = if_body(
        migrate, "managedFollowerAlias.GetReference() == Self"
    )
    if "return false" not in protected_follower:
        raise AssertionError("managed human follower alias does not block migration")
    ownership_guard = migrate.index(
        "if managedFollowerAlias.GetReference() == Self"
    )
    if ownership_guard > first_mutation:
        raise AssertionError(
            "managed human follower ownership is checked after migration mutation"
        )

    alias_block = if_body(migrate, "legacyAliasIsDoro")
    alias_operations = (
        "legacyAnimalAlias.UnregisterForUpdateGameTime()",
        "legacyAnimalAlias.Clear()",
        "playerAnimalCount.SetValue(0.0)",
    )
    alias_positions = []
    for needle in alias_operations:
        if migrate.count(needle) != 1 or needle not in alias_block:
            raise AssertionError(f"alias cleanup escaped its ownership guard: {needle}")
        alias_positions.append(alias_block.index(needle))
    if alias_positions != sorted(alias_positions):
        raise AssertionError("alias cleanup order is unsafe inside its ownership guard")

    wait_condition = "wasWaiting && !Self.IsInFaction(DoroWaitFaction)"
    wait_block = if_body(migrate, wait_condition, 0)
    wait_add = "Self.AddToFaction(DoroWaitFaction)"
    if migrate.count(wait_add) != 1 or wait_add not in wait_block:
        raise AssertionError("legacy wait state is not gated by wasWaiting")

    wait_failure = if_body(migrate, wait_condition, 1)
    if "RollbackLegacyMigration(addedActiveFaction, addedWaitFaction)" not in wait_failure:
        raise AssertionError("failed wait migration does not roll back newly added factions")

    clear_failure = if_body(
        migrate, "legacyAnimalAlias.GetReference() == Self"
    )
    for needle in (
        "legacyAnimalAlias.RegisterForUpdateGameTime(72.0)",
        "RollbackLegacyMigration(addedActiveFaction, addedWaitFaction)",
        "return false",
    ):
        if needle not in clear_failure:
            raise AssertionError(f"alias clear failure is not recoverable: {needle}")

    rollback = function_body(
        code,
        "Function RollbackLegacyMigration(bool addedActiveFaction, bool addedWaitFaction)",
    )
    for condition, removal in (
        (
            "addedWaitFaction && DoroWaitFaction != None && Self.IsInFaction(DoroWaitFaction)",
            "Self.RemoveFromFaction(DoroWaitFaction)",
        ),
        (
            "addedActiveFaction && DoroActiveFaction != None && Self.IsInFaction(DoroActiveFaction)",
            "Self.RemoveFromFaction(DoroActiveFaction)",
        ),
    ):
        if removal not in if_body(rollback, condition):
            raise AssertionError(f"rollback does not protect pre-existing state: {condition}")

    protected_state = function_body(
        code, "bool Function HasManagedHumanFollowerState()"
    )
    for needle in (
        "followerQuest.pFollowerAlias == None",
        "followerQuest.pFollowerAlias.GetReference() == Self",
    ):
        if needle not in protected_state:
            raise AssertionError(f"managed human follower detection is missing: {needle}")

    for forbidden in (
        "pFollowerAlias.Clear()",
        "pPlayerFollowerCount.SetValue(",
        "followerQuest.DismissFollower(",
    ):
        if forbidden in code:
            raise AssertionError(
                f"controller must not mutate an externally owned follower slot: {forbidden}"
            )

    managed_alias_vars = re.findall(
        r"ReferenceAlias\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
        r"followerQuest\.pFollowerAlias",
        code,
    )
    managed_alias_targets = [
        "followerQuest.pFollowerAlias",
        *managed_alias_vars,
    ]
    for alias_target in managed_alias_targets:
        alias_calls = re.findall(
            rf"\b{re.escape(alias_target)}\.([A-Za-z_][A-Za-z0-9_]*)\s*\(",
            code,
        )
        for call in alias_calls:
            if call != "GetReference":
                raise AssertionError(
                    "controller may only read an externally owned follower alias: "
                    f"{alias_target}.{call}("
                )

    follower_count_vars = re.findall(
        r"GlobalVariable\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
        r"followerQuest\.pPlayerFollowerCount",
        code,
    )
    follower_count_targets = [
        "followerQuest.pPlayerFollowerCount",
        *follower_count_vars,
    ]
    for count_target in follower_count_targets:
        count_calls = re.findall(
            rf"\b{re.escape(count_target)}\.([A-Za-z_][A-Za-z0-9_]*)\s*\(",
            code,
        )
        for call in count_calls:
            if call not in ("GetValue", "GetValueInt"):
                raise AssertionError(
                    "controller may only read an externally owned follower count: "
                    f"{count_target}.{call}("
                )
        if re.search(
            rf"\b{re.escape(count_target)}\.Value\s*(?:[+\-*/])?=", code
        ):
            raise AssertionError(
                "controller must not assign an externally owned follower count: "
                f"{count_target}.Value"
            )

    resolve = function_body(
        code, "bool Function ResolveLegacyState(bool showFailureNotification)"
    )
    for needle in (
        "HasManagedHumanFollowerState()",
        "HasLegacyFollowerState()",
        "MigrateLegacyFollower()",
        'Debug.Notification("도로롱이 다른 팔로워 시스템에서 관리되고 있습니다.")',
        'Debug.Notification("도로롱의 이전 추종 상태를 안전하게 이전하지 못했습니다.")',
    ):
        if needle not in resolve:
            raise AssertionError(f"legacy resolution behavior is missing: {needle}")
    if resolve.index("HasManagedHumanFollowerState()") > resolve.index(
        "HasLegacyFollowerState()"
    ):
        raise AssertionError("managed human follower ownership is checked too late")

    apply_mode = function_body(code, "Function ApplyCurrentMode()")
    if "RemoveLegacyFollowerFaction()" in apply_mode:
        raise AssertionError("inactive ApplyCurrentMode still deletes legacy state")
    failed_apply = if_body(apply_mode, "!ResolveLegacyState(false)")
    for needle in ("StopTicking()", "return"):
        if needle not in failed_apply:
            raise AssertionError(
                f"ApplyCurrentMode migration fail-safe is missing: {needle}"
            )

    schedule_tick = function_body(code, "Function ScheduleTick(float delay)")
    failed_schedule = if_body(schedule_tick, "!ResolveLegacyState(false)")
    if "StopTicking()" not in failed_schedule or "return" not in failed_schedule:
        raise AssertionError("ScheduleTick can register after unresolved follower state")
    if schedule_tick.index("ResolveLegacyState(false)") > schedule_tick.index(
        "RegisterForSingleUpdate("
    ):
        raise AssertionError("ScheduleTick checks follower ownership after registration")

    queue = function_body(code, "Function QueueLoadRecovery()")
    failed_queue = if_body(queue, "!ResolveLegacyState(false)")
    if "StopTicking()" not in failed_queue or "return" not in failed_queue:
        raise AssertionError("QueueLoadRecovery bypasses failed legacy resolution")

    on_update = event_body(code, "Event OnUpdate()")
    failed_update = if_body(on_update, "!ResolveLegacyState(false)")
    if "StopTicking()" not in failed_update or "return" not in failed_update:
        raise AssertionError("OnUpdate mutates state after failed legacy resolution")
    first_runtime_mutation = min(
        on_update.index(needle)
        for needle in (
            "RecoverFollowPosition()",
            "ApplyPassiveMode()",
            "RunTeleportCheck()",
            "RunHealCheck()",
        )
    )
    if on_update.index("ResolveLegacyState(false)") > first_runtime_mutation:
        raise AssertionError("OnUpdate ownership guard runs after custom behavior")

    combat_event = event_body(
        code, "Event OnCombatStateChanged(Actor akTarget, int aeCombatState)"
    )
    failed_combat = if_body(combat_event, "!ResolveLegacyState(false)")
    if "StopTicking()" not in failed_combat or "return" not in failed_combat:
        raise AssertionError("OnCombatStateChanged bypasses failed legacy resolution")
    if combat_event.index("ResolveLegacyState(false)") > combat_event.index(
        "ApplyPassiveMode()"
    ):
        raise AssertionError("combat event mutates actor before ownership guard")

    for command in ("StartFollowing", "WaitHere", "DismissFollower"):
        body = function_body(code, f"Function {command}()")
        prepare = body.find("PrepareLegacyStateForCommand()")
        mutations = [
            pos
            for pos in (
                body.find("Self.AddToFaction("),
                body.find("Self.RemoveFromFaction("),
            )
            if pos != -1
        ]
        if prepare == -1 or (mutations and prepare > min(mutations)):
            raise AssertionError(f"{command} changes state before legacy preparation")
        prepare_block = if_body(body, "!PrepareLegacyStateForCommand()")
        if "return" not in prepare_block:
            raise AssertionError(f"{command} ignores failed legacy preparation")
        if "RemoveLegacyFollowerFaction()" in body:
            raise AssertionError(f"{command} directly deletes legacy state")

    prepare = function_body(code, "bool Function PrepareLegacyStateForCommand()")
    if "return ResolveLegacyState(true)" not in prepare:
        raise AssertionError("commands do not use the shared ownership/migration guard")

    validate_vmad("builder", rebuild.build_vmad_npc())
    validate_vmad("installed ESP", find_doro_vmad())

    print("Doro legacy migration checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, ValueError, struct.error) as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
