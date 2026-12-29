#!/usr/bin/env python3
"""Verify the Doro-only contracts of the native plugin: collision, foot IK height and following."""

from pathlib import Path
import re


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
    library = (SOURCE_ROOT / "DoroCollision.psc").read_text(encoding="utf-8")

    require(native, "Flags::kNoCharacterCollisions", "Doro controller flag")
    require(native, "Flags::kNotPushable", "Doro push prevention flag")
    require(native, 'kDoroPluginName = "AE_StellarBlade_Doro.esp"', "Doro plugin identity")
    require(native, "kDoroLocalFormID = 0x000800", "Doro base identity")
    require(native, "a_actor->IsPlayerRef()", "player-only movement guard")
    require(native, "FindCollidableRef", "collided reference lookup")
    require(native, "g_doroBase && a_actor->GetActorBase() == g_doroBase", "Doro identity")

    # The player goes through Doro on every move, not only after a bump: the game forgets the
    # bump after each move that is not blocked. Her body is kept alive and collides again
    # after the move, unless something else had turned its collision off.
    passage = native[native.index("struct PlayerMovementHook") : native.index("// What a movement planner asks")]
    if not (
        passage.index("RememberDoro(FindActor(bumped.get()));")
        < passage.index("const auto body = FindDoroNear(a_actor);\n\t\t\tif (!body) {")
        < passage.index("const bool wasAlreadyDisabled = (filterInfo & kNoCollisionFlag) != 0;")
        < passage.index("filterInfo |= kNoCollisionFlag;\n\n\t\t\tOriginal(a_actor, a_delta);")
        < passage.index("if (!wasAlreadyDisabled) {\n\t\t\t\tfilterInfo &= ~kNoCollisionFlag;")
    ):
        raise AssertionError("the player does not go through Doro on every move")
    require(passage, "if (!IsDoro(doro.get()) ||", "Doro-only collision guard")
    require(passage, "static RE::hkRefPtr<RE::hkpRigidBody> FindDoroNear(", "collision object lifetime guard")
    require(native, "RememberDoro(a_actor);\n\t\t} else {", "Doro known from the script call")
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

    # The movement hook overwrites a call in the game's code, and calls an unnamed entry of
    # the table of either controller. All three have to be the functions that were read.
    movement = native[native.index("struct PlayerMovementHook") :]
    guard = movement.index(
        "if (!move || !IsReplaceable(*move, RELOCATION_ID(36365, 37356)) ||\n"
        "\t\t\t\t!IsReplaceable(proxy, kGetRigidBodyIndex, RELOCATION_ID(77251, 79137)) ||\n"
        "\t\t\t\t!IsReplaceable(rigidBody, kGetRigidBodyIndex, RELOCATION_ID(77309, 79189))) {"
    )
    if not guard < movement.index("return false;", guard) < movement.index("write_call<5>(call, Thunk)", guard):
        raise AssertionError("the movement hook writes before checking the game code")

    # KeepOffsetFromActor never turns the follower, and drops a request that arrives while an
    # animation moves the actor. The planner then goes on with the request before, so checking
    # it for an empty one is not enough. Both are corrected for Doro alone: Doro turns only
    # while walking, and the planner gets each request once.
    require(
        native,
        "auto* actor = skyrim_cast<RE::Actor*>(a_planner->Owner());\n\t\t\tconst bool isDoro = IsDoro(actor);",
        "Doro-only follow guard",
    )
    require(
        native,
        "const bool walks = target && a_plan->speed > 0.0f;",
        "walking only with a target and a speed",
    )
    require(native, "if (walks) {\n\t\t\t\t\ta_plan->facing.z = a_plan->direction.z;", "turning only while walking")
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

    # Doro runs faster only while it follows someone far away. The scale is applied to the
    # copy of the speeds that the game hands out, never to the actor: a changed SpeedMult
    # would get into the save. The scale runs out on its own, because nothing tells the
    # plugin that Doro waits or was dismissed.
    speeds = native[native.index("struct CatchUpHook") : native.index("struct MoveStartHook")]
    if not (
        speeds.index("_originalGetSpeeds(a_actor, a_name, a_type);")
        < speeds.index("if (found && IsDoro(a_actor)) {\n\t\t\t\tconst float scale = _applied.load(")
        < speeds.index("speed *= scale;")
    ):
        raise AssertionError("Doro's speed is not scaled for Doro alone")
    require(
        speeds,
        "Clock::now().time_since_epoch().count() < _until.load(std::memory_order_relaxed);\n"
        "\t\t\treturn valid ? _wanted.load(std::memory_order_relaxed) : 1.0f;",
        "speed scale that runs out",
    )
    # The legs keep up with the body, and only Doro's. The game keeps the speeds that an actor
    # was given, so a new scale does nothing until the game is made to give them again. That
    # changes the actor and belongs on the main thread.
    update = speeds[speeds.index("static void ModifyAnimationUpdate(") : speeds.index("static bool Install()")]
    if not (
        update.index("_originalModifyAnimationUpdate(a_actor, a_update);")
        < update.index("if (IsDoro(a_actor)) {")
        < update.index("a_update.deltaTime *= applied;")
        < update.index("if (WantedScale() != applied && !_applying.exchange(true)) {")
        < update.index("AddTask([handle = a_actor->GetHandle()] { Apply(handle); });")
    ):
        raise AssertionError("Doro's animation does not follow its speed, or a new speed is not applied")
    apply = speeds[speeds.index("static void Apply(") :]
    if not (
        apply.index("_applying.store(false);")
        < apply.index("_applied.store(WantedScale(), std::memory_order_relaxed);")
        < apply.index("_storeSpeeds(actor.get());")
    ):
        raise AssertionError("the game is not made to give Doro its new speeds")
    guard = speeds.index(
        "if (ReadCallTarget(speedsCall) != getSpeeds.address() || ReadCallTarget(typeCall) != getMovementType.address() ||\n"
        "\t\t\t\t!IsReplaceable(vtable, kModifyAnimationUpdateIndex, RELOCATION_ID(37026, 38054))) {"
    )
    if not (
        guard
        < speeds.index("return false;", guard)
        < speeds.index("write_vfunc(kModifyAnimationUpdateIndex, ModifyAnimationUpdate)")
        < speeds.index("write_call<5>(speedsCall, GetSpeeds)")
    ):
        raise AssertionError("the speed hooks write before checking the game code")
    if plan.index("if (walks) {") > plan.index("CatchUpHook::Follow("):
        raise AssertionError("Doro speeds up without walking to the actor it follows")
    # The scripts are told when she walks and gets nowhere. Time is what her animations are
    # given, before they are sped up: in slow motion she needs longer for every step. Close to
    # the player, right below them, or while she still turns, she is not blocked.
    if update.index("_seconds.store(Seconds() + a_update.deltaTime,") > update.index("a_update.deltaTime *= applied;"):
        raise AssertionError("a blocked Doro is timed with the speed of her own animation")
    if not (
        plan.index("if (isDoro) {\n\t\t\t\tconst auto target")
        < plan.index("if (GetsNowhere(*actor, walks && ShouldAdvance(*actor, *a_plan, a_planner->request, away))) {")
        < plan.index("AddTask([handle = actor->GetHandle()] { TellScripts(handle.get().get(), \"OnDoroBlocked\"); });")
    ):
        raise AssertionError("the scripts are not told on the main thread that Doro is blocked")
    advance = native[native.index("static bool ShouldAdvance(") : native.index("static bool GetsNowhere(")]
    require(advance, "std::abs(turn) <= kFacesTheWay", "no report while turning")
    require(advance, "a_away.Length() > a_request.catchUpRadius", "no report close to the player")
    require(advance, "std::hypot(a_away.x, a_away.y) > a_request.followRadius", "no report right below the player")
    require(
        native,
        "_stallWatch.Step(CatchUpHook::Seconds(), { place.x, place.y, place.z }, a_advances, CatchUpHook::RunSpeed());",
        "game time and Doro's speed for the stall watch",
    )
    # The speeds that the game hands out are already scaled by her size and SpeedMult, so a
    # spell that slows her down is in them.
    if not (
        speeds.index("speed *= scale;")
        < speeds.index("_runSpeed.store(a_type.defaultData.speeds[Directions::kForward][RE::Movement::MaxSpeeds::kRun],")
        < speeds.index("return found;")
    ):
        raise AssertionError("the stall watch does not learn how fast Doro is able to run")
    # Nothing complains when the names differ: the event would just never arrive.
    require(native, 'TellScripts(handle.get().get(), "OnDoroBlocked");', "blocked event")
    require(controller, "Event OnDoroBlocked()", "blocked event handler")
    require(native, '"OnDoroGameLoaded");', "loaded event")
    require(native, "a_message->type == Message::kPostLoadGame", "loaded event trigger")
    require(controller, "Event OnDoroGameLoaded()", "loaded event handler")
    # The foot IK tilts Doro's body further than the body does by itself, and she catches on
    # ledges. Only her tilt is settled. What is done with it is FootTilt's, which has its own
    # test. She is animated out of sight too, so that is where the end of the foot IK is noticed.
    # Neither may touch the game while its code has not been recognised.
    feet = native[native.index("struct FootIkHook") : native.index("// What a movement planner asks")]
    if not (
        feet.index("auto* controller = IsDoro(a_actor) ? a_actor->GetCharController() : nullptr;")
        < feet.index("if (!controller) {\n\t\t\t\treturn _original<Index>(a_actor);")
        < feet.index("return _tilt.Place(\n\t\t\t\tTiltsItself(*controller),\n\t\t\t\tcontroller->pitchAngle,")
        < feet.index("[&]() { return _original<Index>(a_actor); });")
    ):
        raise AssertionError("the foot IK tilts Doro too far, or another actor's tilt is changed")
    if not (
        feet.index("auto* controller = _installed ? a_doro->GetCharController() : nullptr;\n\t\t\tif (!controller) {\n\t\t\t\treturn;")
        < feet.index("const float reach = onGround ? RE::bhkWorld::GetWorldScaleInverse() * a_seconds : 0.0f;")
        < feet.index("const auto* cell = a_doro->GetParentCell();")
        < feet.index("const auto held = _scramble.Step(")
        < feet.index("cell && !cell->IsInteriorCell());")
        < feet.index("_held.store(held, std::memory_order_relaxed);")
        < feet.index("_tilt.Frame(TiltsItself(*controller), controller->pitchAngle, held);")
    ):
        raise AssertionError("Doro's body does not tilt by itself after the foot IK stops, or not as she tries to get on")
    require(update, "if (IsDoro(a_actor)) {\n\t\t\t\tFootIkHook::OnFrame(a_actor, a_update.deltaTime);", "tilt chosen once per frame, for Doro alone, before her animation is sped up")
    if not (
        feet.index("kSettleTilt{ 0x88, 0x8E, 0x1F, 0x03, 0, 0 };")
        < feet.index("kWritePitch{ 0xF3, 0x0F, 0x11, 0x86, 0x4C, 0x02, 0, 0 };")
        < feet.index("kPlaceCode{ kSettleTilt, kWritePitch };")
        < feet.index("reinterpret_cast<const std::uint8_t*>(place.address()), kPlaceSize }, kPlaceCode)) {\n\t\t\t\treturn false;")
        < feet.index(
            "if (!std::ranges::equal(callCode, kPassActor) || !placed || !IsReplaceable(*placed, RELOCATION_ID(42527, 43690))) {\n\t\t\t\t\treturn false;"
        )
        < feet.index("calls[index].replace(")
        < feet.index("_installed = true;")
        < feet.index("constexpr std::size_t kOffset = 0x31F;")
    ) or feet.count("_installed = ") != 2:
        raise AssertionError("the foot IK hook writes before checking every call")
    require(native, "\t\tif (FootIkHook::Install()) {", "foot IK hook installation")
    # Every replaced call takes 14 bytes of the trampoline. Running out ends the game.
    space = int(re.search(r"SKSE::AllocTrampoline\((\d+)\);", native).group(1))
    replaced = native.count("write_call<5>(") - 1 + native.count(", Replace<")
    if replaced * 14 > space:
        raise AssertionError(f"{replaced} replaced calls do not fit into {space} bytes")
    # A graph that is stopping refuses the walking direction, and the game does not send it
    # again. Without this, Doro can run after the player with its walk backward.
    start = native[native.index("struct MoveStartHook") : native.index("struct KeepOffsetHook")]
    if not (
        start.index("const bool accepted = _original(a_holder, a_event);")
        < start.index("if (accepted && a_event == moveStart && IsDoro(static_cast<RE::Actor*>(a_holder))) {")
        < start.index("a_holder->GetGraphVariableInt(walksBackward, backward)")
        < start.index("_original(a_holder, backward ? moveBackward : moveForward);")
        < start.index("return accepted;")
    ):
        raise AssertionError("Doro's animation is not told the walking direction when it starts")
    # Both tables belong to every character in the game, so a table that is laid out
    # differently has to be left alone.
    if not (
        start.index("if (!IsReplaceable(vtable, kNotifyAnimationGraphIndex, RELOCATION_ID(37020, 38048))) {\n\t\t\t\treturn false;")
        < start.index("write_vfunc(kNotifyAnimationGraphIndex, NotifyAnimationGraph)")
    ):
        raise AssertionError("the walking direction hook writes before checking the game code")
    require(native, "\t\tif (MoveStartHook::Install()) {", "walking direction hook installation")
    # The speed hook learns the distance from the follow hook. Without it the log would claim
    # a speed that Doro never gets.
    require(native, "const bool follows = KeepOffsetHook::Install();", "follow hook result")
    require(native, "if (follows && CatchUpHook::Install()) {", "speed hook that needs the follow hook")
    for forbidden in ("SetActorValue", "ModActorValue", "RestoreActorValue", "SetBaseActorValue"):
        if forbidden in native:
            raise AssertionError(f"an actor value that a save keeps is changed: {forbidden}")
    for name, script in (("controller", controller), ("teleport", teleport)):
        if "SpeedMult" in script:
            raise AssertionError(f"the {name} script changes a speed that a save keeps")

    # A script function that nobody registered returns 0 without a word.
    declared = set(re.findall(r"Function (\w+)\(.*\) Global Native", library))
    registered = set(re.findall(r'"(\w+)"sv, (?:actorType|"DoroCollision"sv)', native))
    if not declared or declared != registered:
        raise AssertionError(f"declared for scripts: {sorted(declared)}, registered: {sorted(registered)}")
    # Slow motion may begin and end between two checks. Only a clock that runs in game time
    # tells how much of it passed.
    require(native, "REL::Relocation<float*> seconds{ RELOCATION_ID(517949, 404474) };", "game clock address")
    require(teleport, "float elapsed = DoroCollision.GetGameSeconds() - LastPositionTime", "judgement by game time")
    if "GetCurrentRealTime" in teleport:
        raise AssertionError("the teleport script judges Doro by real time")
    require(controller, "DoroCollision.LiftFootIkHeightLimit(Self)", "Doro-only foot IK call")

    require(controller, "EnsureCharacterCollisionDisabled()", "controller helper")
    require(controller, "Event OnCellAttach()", "cell attach retry")
    require(controller, "Event OnUpdate()", "periodic retry")
    require(teleport, "DoroCollision.SetCharacterCollisionDisabled(Self, true)", "teleport retry")

    print("PASS: player/Doro collision, the foot IK height limit, following and running speed are changed for Doro only")


if __name__ == "__main__":
    main()
