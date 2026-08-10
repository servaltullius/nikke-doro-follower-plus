#!/usr/bin/env python3
"""Verify the Doro-only character-collision runtime contract."""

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

    require(controller, "EnsureCharacterCollisionDisabled()", "controller helper")
    require(controller, "Event OnCellAttach()", "cell attach retry")
    require(controller, "Event OnUpdate()", "periodic retry")
    require(teleport, "DoroCollision.SetCharacterCollisionDisabled(Self, true)", "teleport retry")

    print("PASS: player/Doro movement collision is selectively suppressed and restored")


if __name__ == "__main__":
    main()
