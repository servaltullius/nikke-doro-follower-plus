#!/usr/bin/env python3
"""Verify the Doro-only contracts of the native plugin: character collision and foot IK height."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MOD_ROOT = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus"
SOURCE_ROOT = MOD_ROOT / "scripts" / "Source"


def require(text: str, needle: str, label: str) -> None:
    if needle not in text:
        raise AssertionError(f"missing {label}: {needle}")


def main() -> None:
    native = (ROOT / "skse" / "DoroCollision" / "src" / "main.cpp").read_text(
        encoding="utf-8"
    )
    controller = (SOURCE_ROOT / "DoroFollowerController.psc").read_text(
        encoding="utf-8"
    )
    teleport = (SOURCE_ROOT / "DoroAutoTeleport.psc").read_text(encoding="utf-8")

    require(native, "Flags::kNoCharacterCollisions", "Doro controller flag")
    require(native, "Flags::kNotPushable", "Doro push prevention flag")
    require(native, 'kDoroPluginName = "AE_StellarBlade_Doro.esp"', "Doro plugin identity")
    require(native, "kDoroLocalFormID = 0x000800", "Doro base identity")
    require(native, "a_actor->IsPlayerRef()", "player-only movement guard")
    require(native, "FindCollidableRef", "collided reference lookup")
    require(native, "collidedActor->GetActorBase() == g_doroBase", "Doro-only guard")
    require(native, "auto collisionObject = controller->bumpedCharCollisionObject", "collision object lifetime guard")
    require(native, "filterInfo |= kNoCollisionFlag", "temporary collision suppression")
    require(native, "filterInfo &= ~kNoCollisionFlag", "collision filter restoration")
    require(native, "RELOCATION_ID(36359, 37350)", "movement hook relocation")
    require(native, "REL::VariantOffset{ 0xF0, 0xFB, 0x0 }", "SE/AE movement hook offsets")

    # The vtables guard the solver layout.
    require(native, "HasVTable(object, RE::VTABLE_hkbFootIkDriver[0])", "foot IK driver guard")
    require(
        native,
        "HasVTable(leg.solver, RE::VTABLE_hkaFootPlacementIkSolver[0])",
        "foot IK solver guard",
    )
    require(
        native,
        "leg.solver->maxAnkleHeight = std::numeric_limits<float>::max();",
        "foot IK height write",
    )
    # A wrong lock offset freezes the game as soon as Doro loads, and it moved between game
    # versions. It has to come from the game code, never from a version table or from
    # CommonLibSSE's accessor, and nothing may be locked while it is unknown.
    require(native, "g_updateLockOffset = ReadUpdateLockOffset();", "lock offset read at load")
    require(native, "if (!g_updateLockOffset || !a_actor", "unknown lock offset guard")
    require(
        native,
        "REL::RelocateMember<RE::BSSpinLock>(manager.get(), *g_updateLockOffset)",
        "graph update lock from the game code",
    )
    for forbidden in ("GetRuntimeData().updateLock", "RelocateMemberIfNewer"):
        if forbidden in native:
            raise AssertionError(f"graph update lock depends on a version table: {forbidden}")

    # CommonLibSSE reads the script VM from a fixed offset in SkyrimVM that moved in 1.7.104.
    # Its RegisterFunction and Actor unpacking must not come back.
    require(native, "a_vm.GetObjectHandlePolicy()", "actor unpacking with the VM of the call")
    for forbidden in ("RegisterFunction(", "VirtualMachine::GetSingleton", "SkyrimVM::GetSingleton", "Unpack<RE::Actor"):
        if forbidden in native:
            raise AssertionError(f"script VM taken from a fixed offset: {forbidden}")

    # The movement hook overwrites five bytes of game code at a fixed offset.
    guard = native.index("!= kCallRel32")
    if not guard < native.index("return false;", guard) < native.index("write_call<5>", guard):
        raise AssertionError("movement hook writes before checking for a call instruction")
    require(native, '"LiftFootIkHeightLimit"sv', "foot IK registration")
    require(controller, "DoroCollision.LiftFootIkHeightLimit(Self)", "Doro-only foot IK call")

    require(controller, "EnsureCharacterCollisionDisabled()", "controller helper")
    require(controller, "Event OnCellAttach()", "cell attach retry")
    require(controller, "Event OnUpdate()", "periodic retry")
    require(teleport, "DoroCollision.SetCharacterCollisionDisabled(Self, true)", "teleport retry")

    print("PASS: player/Doro collision and the foot IK height limit are changed for Doro only")


if __name__ == "__main__":
    main()
