#!/usr/bin/env python3
"""Verify the Doro-only contracts of the native plugin: collision, foot IK height and following."""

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
    require(native, "g_doroBase && a_actor->GetActorBase() == g_doroBase", "Doro identity")
    require(native, "return IsDoro(static_cast<RE::Actor*>(collidedRef));", "Doro-only collision guard")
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

    # KeepOffsetFromActor never turns the follower, and drops a request that arrives while an
    # animation moves the actor. The planner then goes on with the request before, so checking
    # it for an empty one is not enough. Both are corrected for Doro alone: Doro turns only
    # while walking, and the planner gets each request once.
    require(
        native,
        "const bool isDoro = IsDoro(skyrim_cast<RE::Actor*>(a_planner->Owner()));",
        "Doro-only follow guard",
    )
    require(native, "if (isDoro && a_plan->speed > 0.0f) {", "turning only while walking")
    require(native, "a_plan->facing.z = a_plan->direction.z;", "turning to the walking direction")
    keep = native[native.index("static void KeepOffset(") : native.index("static void Plan(")]
    remember = keep.index("_undelivered = FollowRequest{ a_target, a_offset, a_angle, a_catchUpRadius, a_followRadius };")
    if not keep.index("if (IsDoro(a_actor)) {") < remember < keep.index("_originalKeepOffset(a_actor, a_target, a_offset, a_angle, a_catchUpRadius, a_followRadius);"):
        raise AssertionError("the follow request is not kept for Doro alone before the game may drop it")
    plan = native[native.index("static void Plan(") : native.index("static void ForgetRequest()")]
    hand_over = (
        "\t\t\tif (isDoro) {\n"
        "\t\t\t\tconst std::scoped_lock lock(_undeliveredLock);\n"
        "\t\t\t\tif (_undelivered) {\n"
        "\t\t\t\t\ta_planner->request = *_undelivered;\n"
        "\t\t\t\t\t_undelivered.reset();\n"
    )
    if not plan.index(hand_over) < plan.index("_originalPlan(a_planner, a_step, a_plan);"):
        raise AssertionError("a dropped follow request is not handed over once before the plan is made")
    require(
        native,
        "if (a_message->type == Message::kPreLoadGame || a_message->type == Message::kNewGame) {\n\t\t\tKeepOffsetHook::ForgetRequest();",
        "forgetting the request of the previous game",
    )

    # Both hooks go in only when the vtable entry to replace is the function that was checked
    # and the game code is the code that the layout was read from.
    guard = native.index(
        "if (planEntry != plan.address() || !GameCode::ContainsAll(planCode, kPlanCode) ||\n"
        "\t\t\t\t!std::ranges::equal(callCode, kPassArguments)) {"
    )
    if not (
        guard
        < native.index("return false;", guard)
        < native.index("write_call<5>(call, KeepOffset)", guard)
        < native.index("write_vfunc(kPlanIndex, Plan)", guard)
    ):
        raise AssertionError("follow hooks write before checking the game code")
    require(native, '"LiftFootIkHeightLimit"sv', "foot IK registration")
    require(controller, "DoroCollision.LiftFootIkHeightLimit(Self)", "Doro-only foot IK call")

    require(controller, "EnsureCharacterCollisionDisabled()", "controller helper")
    require(controller, "Event OnCellAttach()", "cell attach retry")
    require(controller, "Event OnUpdate()", "periodic retry")
    require(teleport, "DoroCollision.SetCharacterCollisionDisabled(Self, true)", "teleport retry")

    print("PASS: player/Doro collision, the foot IK height limit and following are changed for Doro only")


if __name__ == "__main__":
    main()
