#!/usr/bin/env python3
"""원본 도로롱 모델과 동작으로 EMBody.nif와 OAR 동작 파일을 다시 만들고 검증한다.

입력은 저장소에 두지 않는다.
- --source: CH_NPC_Dororong.psk와 Animation/N_Dororong_*.psa가 있는 폴더
- --skeever: Skyrim - Animations.bsa에서 푼 meshes/actors/skeever 폴더
  (character assets/skeleton.hkx, animations/*.hkx)
- --pynifly: PyNifly 저장소(BadDogSkyrim/PyNifly, c100d12에서 확인). hkx를 읽고 쓰는 데만 쓴다.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools" / "doro_native"), str(ROOT)]

from clips import (  # noqa: E402
    CHEER_CLIPS,
    CLIPS,
    FLOOR_STEPS,
    STARTLE_CLIPS,
    TIRED_CLIPS,
    ClipBuilder,
    Native,
    Retargeted,
    animation_world,
    track_arrays,
)
from formats import Nif, read_psa, read_psk  # noqa: E402
from manifest import write_manifest  # noqa: E402
from mesh import match_points, rebuild_body, skin_shape  # noqa: E402
from rebuild_doro_esp import (  # noqa: E402
    DORO_CHEER_FACTION_FORMID,
    DORO_NPC_FORMID,
    DORO_TIRED_FACTION_FORMID,
)
from rig import Rig  # noqa: E402

MOD_ROOT = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus"
BODY = Path("Meshes/SB_Doro/EMBody.nif")
OAR_MOD = Path(
    "Meshes/actors/skeever/animations/OpenAnimationReplacer/NikkeDoroFollowerPlus"
)
SE_POINTER_SIZE = 8

MOD_CONFIG = {
    "name": "Nikke Doro Follower Plus",
    "author": "Nikke Doro Follower Plus",
    "description": "도로롱이 원본 동작으로 움직이게 합니다. EMBody.nif와 짝이므로 끄지 마세요.",
}
PLUGIN = "AE_StellarBlade_Doro.esp"
POSE_CHANGE_SECONDS = 0.5  # 치유하거나 지쳐서 서 있는 자세가 바뀔 때 두 자세를 섞는 시간


@dataclass(frozen=True)
class Submod:
    """OAR 하위 모드 하나. 도로롱이 faction에 들어 있는 동안만 clips를 쓴다."""

    clips: dict[str, Native | Retargeted]
    priority: int
    description: str
    faction: int | None = None
    # 두 발로 선 채 곁의 플레이어를 올려다보면 목이 천장을 볼 만큼 꺾인다. 서는 동작은 쳐다보기를 막는다.
    stands: bool = False

    def config(self, name: str) -> dict:
        def condition(kind: str, field: str, form: int) -> dict:
            return {
                "condition": kind,
                "requiredVersion": "1.0.0.0",
                field: {"pluginName": PLUGIN, "formID": f"{form & 0xFFF:X}"},
            }

        conditions = [condition("IsActorBase", "Actor base", DORO_NPC_FORMID)]
        if self.faction is not None:
            conditions.append(condition("IsInFaction", "Faction", self.faction))
        return {
            "name": name,
            "description": self.description,
            "priority": self.priority,
            # 상태가 바뀌면 재생 중인 동작이 끝나기를 기다리지 않고 바로 자세를 바꾼다.
            "interruptible": True,
            # 네발에서 두 발로 서거나 엎드리는 큰 변화다. OAR의 기본값 0.3초로는 자세가 튀어 보인다.
            "hasCustomBlendTimeOnInterrupt": True,
            "blendTimeOnInterrupt": POSE_CHANGE_SECONDS,
            "conditions": conditions,
            "functionsOnActivate": [_block_look(self.stands)],
            # OAR은 동작이 반복될 때마다 위 함수를 다시 부른다. 폴짝 뛰기로 섞이는 동안 앞의 대기 동작이
            # 한 바퀴를 마치면 막음이 풀리므로 끈다.
            "runFunctionsOnLoop": False,
        }


def _block_look(blocked: bool) -> dict:
    """쳐다보기를 막거나 푸는 OAR 함수. OAR 3.0보다 낮으면 무시된다.

    끝나는 동작이 풀지 않고 시작하는 동작이 막거나 푼다. 동작이 바뀔 때는 새 동작이 시작한 뒤에 옛 동작이
    끝나므로, 끝날 때 풀면 서는 동작에서 서는 동작으로 이어질 때 새 동작의 막음까지 풀린다.

    동작 파일의 HeadTrackingOff 이벤트로는 막지 못한다. 평소 대기를 맡는 noncombatidle.hkx의
    이벤트 목록에 그 이름이 없어 게임에 전달되지 않는다.
    """
    return {
        "function": "SetGraphVariable",
        "requiredVersion": "3.0.0.0",
        "Graph variable": {"graphVariable": "bDisableHeadTrack", "graphVariableType": "Bool"},
        "Value to set": {"value": float(blocked)},
    }


SUBMODS = {
    "Doro": Submod(CLIPS, 2000000, "도로롱의 기본 동작입니다."),
    "DoroStartle": Submod(
        STARTLE_CLIPS, 2000001, "도로롱이 폴짝 뛰어 허리에 손을 얹습니다.", stands=True
    ),
    "DoroTired": Submod(
        TIRED_CLIPS, 2000002, "지친 도로롱이 엎드려 쉽니다.", DORO_TIRED_FACTION_FORMID
    ),
    "DoroCheer": Submod(
        CHEER_CLIPS,
        2000003,
        "치유하는 도로롱이 허리에 손을 얹고 섭니다.",
        DORO_CHEER_FACTION_FORMID,
        stands=True,
    ),
}

MAX_CLIP_ERROR = 0.15
MAX_MESH_ERROR = 0.05  # 메시가 가중치를 반정밀도로 저장해 0.03 안팎이 남는다
# 몸이 판정 위치에서 옆으로 벗어나는 거리. 바닐라에서 가장 큰 일어나기 동작이 38이다.
MAX_SIDE_SHIFT = 40
# 원본 동작의 저장된 프레임에서 가장 낮은 점의 높이. 이보다 높으면 도로롱이 떠 보인다.
MAX_LANDING_HEIGHT = 3.0
# 멈춰 서는 포즈에서 접히거나 늘어난 상체 살의 비율. 원본 자세를 그대로 쓰면 0.18이라 가슴과 어깨가 찌그러져 보인다.
MAX_CREASED_POSE = 0.14
# 몸의 겉면이 1초에 움직이는 평균 거리. 달리기가 340이다. 원본의 회피 동작은 한 프레임에 자세가 바뀌어 1,600까지 가고,
# 그대로 틀면 동작이 끊긴 것처럼 보인다.
MAX_BODY_SPEED = 550


def load_animation_library(pynifly: Path):
    folder = pynifly / "io_scene_nifly" / "hkx"
    if not (folder / "anim_skyrim.py").is_file():
        raise FileNotFoundError(f"PyNifly의 anim_skyrim.py가 없습니다: {folder}")
    sys.path.insert(0, str(folder))
    import anim_skyrim

    return anim_skyrim


def load_builder(source: Path, skeever: Path, library) -> ClipBuilder:
    model = read_psk(source / "CH_NPC_Dororong.psk")
    rig = Rig(model, library.load_skyrim_skeleton(str(skeever / "character assets/skeleton.hkx")))
    vanilla = {
        path.stem.lower(): library.load_skyrim_animation(str(path))
        for path in sorted((skeever / "animations").glob("*.hkx"))
    }
    replaced = {**CLIPS, **STARTLE_CLIPS}
    if set(vanilla) != set(replaced):
        raise ValueError(f"바닐라 동작 구성이 다릅니다: {sorted(set(vanilla) ^ set(replaced))}")
    names = {
        recipe.source
        for submod in SUBMODS.values()
        for recipe in submod.clips.values()
        if isinstance(recipe, Native)
    }
    sources = {
        name: read_psa(source / f"Animation/N_Dororong_{name}.psa", model) for name in names
    }
    return ClipBuilder(rig, sources, vanilla)


_worker: tuple = ()


def _start_worker(source: Path, skeever: Path, pynifly: Path) -> None:
    global _worker
    library = load_animation_library(pynifly)
    _worker = library, load_builder(source, skeever, library)


def _build_clip(job: tuple[str, str, Path]) -> dict:
    """클립을 쓰고, 쓴 파일을 다시 읽어 의도한 자세와 비교한다."""
    submod, name, path = job
    library, builder = _worker
    recipe = SUBMODS[submod].clips[name]
    animation, world = builder.build(name, recipe)
    library.write_skyrim_animation(str(path), animation, SE_POINTER_SIZE)
    written = library.load_skyrim_animation(str(path))
    expected = builder.rig.skin(world)
    actual = builder.rig.skin(animation_world(builder.rig, written))
    return {
        "name": f"{submod}/{name}",
        "native": isinstance(recipe, Native),
        "on_ground": not isinstance(recipe, Retargeted) or recipe.on_ground,
        "duration": written.duration,
        "error": float(np.linalg.norm(actual - expected, axis=-1).max()),
        "lowest": float(builder.rig.lowest(*track_arrays(written), FLOOR_STEPS).min()),
        "landing": float(actual[..., 2].min()),
        "speed": float(
            np.linalg.norm(np.diff(actual, axis=0), axis=-1).mean(axis=1).max()
            * (len(actual) - 1)
            / written.duration
        ),
        "side_shift": float(
            np.abs(actual[..., 0].max(axis=1) + actual[..., 0].min(axis=1)).max() / 2
        ),
        "creased": builder.relaxer.creased(animation_world(builder.rig, written))
        if isinstance(recipe, Native) and recipe.pose is not None
        else 0.0,
        "events": [(a.time, a.text) for a in written.annotations]
        == [(np.float32(a.time), a.text) for a in animation.annotations],
    }


def check_mesh(nif_bytes: bytes, builder: ClipBuilder) -> float:
    """완성된 메시를 실제 동작으로 움직였을 때 원본 점에서 벗어나는 최대 거리."""
    _, world = builder.build("runforward", CLIPS["runforward"])
    source = builder.rig.skin(world)
    return max(
        float(
            np.linalg.norm(
                skin_shape(shape, builder.rig, world) - source[:, match_points(shape, builder.rig)],
                axis=-1,
            ).max()
        )
        for shape in Nif(nif_bytes).skinned_shapes()
    )


def write_json(path: Path, value: dict) -> None:
    text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def build(source: Path, skeever: Path, pynifly: Path, base_nif: Path, output: Path) -> None:
    """임시 폴더에서 모두 만들고 검증한 뒤에만 output의 파일을 바꾼다."""
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".doro-native-", dir=output) as folder:
        staging = Path(folder)
        _build_into(staging, source, skeever, pynifly, base_nif)
        built = sorted(path.relative_to(staging) for path in staging.rglob("*") if path.is_file())
        for relative in built:
            (output / relative).parent.mkdir(parents=True, exist_ok=True)
            (staging / relative).replace(output / relative)
    if output.resolve() == MOD_ROOT.resolve():
        write_manifest(output, [relative.as_posix() for relative in built])


def _build_into(
    output: Path, source: Path, skeever: Path, pynifly: Path, base_nif: Path
) -> None:
    library = load_animation_library(pynifly)
    builder = load_builder(source, skeever, library)
    body = rebuild_body(base_nif.read_bytes(), builder.rig)
    failures = []
    mesh_error = check_mesh(body, builder)
    print(f"메시: 원본과 최대 차이 {mesh_error:.4f}")
    if mesh_error > MAX_MESH_ERROR:
        failures.append(f"메시가 원본과 {mesh_error:.3f} 어긋납니다")

    (output / BODY).parent.mkdir(parents=True, exist_ok=True)
    jobs = []
    for name, submod in SUBMODS.items():
        folder = output / OAR_MOD / name
        folder.mkdir(parents=True, exist_ok=True)
        jobs += [(name, clip, folder / f"{clip}.hkx") for clip in submod.clips]
    with ProcessPoolExecutor(4, initializer=_start_worker, initargs=(source, skeever, pynifly)) as pool:
        for report in pool.map(_build_clip, jobs):
            print(
                f"{report['name']:36s} {'원본' if report['native'] else '바닐라 변환'} "
                f"{report['duration']:.2f}초, 오차 {report['error']:.3f}, 최저 {report['lowest']:.2f}, "
                f"옆 이동 {report['side_shift']:.1f}, 빠르기 {report['speed']:.0f}"
            )
            if report["error"] > MAX_CLIP_ERROR:
                failures.append(f"{report['name']}: 압축 오차 {report['error']:.3f}")
            if report["on_ground"] and report["lowest"] < 0:
                failures.append(f"{report['name']}: 바닥 아래 {report['lowest']:.2f}")
            if report["native"] and report["landing"] > MAX_LANDING_HEIGHT:
                failures.append(f"{report['name']}: 바닥에서 {report['landing']:.2f} 떠 있음")
            if report["side_shift"] > MAX_SIDE_SHIFT:
                failures.append(f"{report['name']}: 옆으로 {report['side_shift']:.1f} 벗어남")
            if report["speed"] > MAX_BODY_SPEED:
                failures.append(f"{report['name']}: 자세가 초당 {report['speed']:.0f}으로 튐")
            if report["creased"] > MAX_CREASED_POSE:
                failures.append(f"{report['name']}: 접히거나 늘어난 살 {report['creased']:.1%}")
            if not report["events"]:
                failures.append(f"{report['name']}: 이벤트가 달라졌습니다")
    if failures:
        raise RuntimeError("검증 실패\n" + "\n".join(failures))
    (output / BODY).write_bytes(body)
    write_json(output / OAR_MOD / "config.json", MOD_CONFIG)
    for name, submod in SUBMODS.items():
        write_json(output / OAR_MOD / name / "config.json", submod.config(name))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--skeever", type=Path, required=True)
    parser.add_argument("--pynifly", type=Path, required=True)
    parser.add_argument("--base-nif", type=Path, default=MOD_ROOT / BODY)
    parser.add_argument("--output", type=Path, default=MOD_ROOT)
    args = parser.parse_args(argv)
    build(args.source, args.skeever, args.pynifly, args.base_nif, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
