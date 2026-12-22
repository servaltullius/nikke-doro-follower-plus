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
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "doro_native"))

from clips import (  # noqa: E402
    CLIPS,
    FLOOR_STEPS,
    ClipBuilder,
    Native,
    Retargeted,
    animation_world,
    track_arrays,
)
from formats import Nif, read_psa, read_psk  # noqa: E402
from manifest import write_manifest  # noqa: E402
from mesh import match_points, rebuild_body, skin_shape  # noqa: E402
from rig import Rig  # noqa: E402

MOD_ROOT = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus"
BODY = Path("Meshes/SB_Doro/EMBody.nif")
OAR_MOD = Path(
    "Meshes/actors/skeever/animations/OpenAnimationReplacer/NikkeDoroFollowerPlus"
)
OAR_SUBMOD = OAR_MOD / "Doro"
SE_POINTER_SIZE = 8

MOD_CONFIG = {
    "name": "Nikke Doro Follower Plus",
    "author": "Nikke Doro Follower Plus",
    "description": "도로롱이 원본 동작으로 움직이게 합니다. EMBody.nif와 짝이므로 끄지 마세요.",
}
SUBMOD_CONFIG = {
    "name": "Doro",
    "description": "도로롱(AE_StellarBlade_Doro.esp 0x800)에게만 적용합니다.",
    "priority": 2000000,
    "conditions": [
        {
            "condition": "IsActorBase",
            "requiredVersion": "1.0.0.0",
            "Actor base": {"pluginName": "AE_StellarBlade_Doro.esp", "formID": "800"},
        }
    ],
}

MAX_CLIP_ERROR = 0.15
MAX_MESH_ERROR = 0.05  # 메시가 가중치를 반정밀도로 저장해 0.03 안팎이 남는다
# 몸이 판정 위치에서 옆으로 벗어나는 거리. 바닐라에서 가장 큰 일어나기 동작이 38이다.
MAX_SIDE_SHIFT = 40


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
    if set(vanilla) != set(CLIPS):
        raise ValueError(f"바닐라 동작 구성이 다릅니다: {sorted(set(vanilla) ^ set(CLIPS))}")
    names = {recipe.source for recipe in CLIPS.values() if isinstance(recipe, Native)}
    sources = {
        name: read_psa(source / f"Animation/N_Dororong_{name}.psa", model) for name in names
    }
    return ClipBuilder(rig, sources, vanilla)


_worker: tuple = ()


def _start_worker(source: Path, skeever: Path, pynifly: Path) -> None:
    global _worker
    library = load_animation_library(pynifly)
    _worker = library, load_builder(source, skeever, library)


def _build_clip(job: tuple[str, Path]) -> dict:
    """클립을 쓰고, 쓴 파일을 다시 읽어 의도한 자세와 비교한다."""
    name, path = job
    library, builder = _worker
    animation, world = builder.build(name)
    library.write_skyrim_animation(str(path), animation, SE_POINTER_SIZE)
    written = library.load_skyrim_animation(str(path))
    expected = builder.rig.skin(world)
    actual = builder.rig.skin(animation_world(builder.rig, written))
    recipe = CLIPS[name]
    return {
        "name": name,
        "native": isinstance(recipe, Native),
        "on_ground": not isinstance(recipe, Retargeted) or recipe.on_ground,
        "duration": written.duration,
        "error": float(np.linalg.norm(actual - expected, axis=-1).max()),
        "lowest": float(builder.rig.lowest(*track_arrays(written), FLOOR_STEPS).min()),
        "side_shift": float(
            np.abs(actual[..., 0].max(axis=1) + actual[..., 0].min(axis=1)).max() / 2
        ),
        "events": [(a.time, a.text) for a in written.annotations]
        == [(np.float32(a.time), a.text) for a in animation.annotations],
    }


def check_mesh(nif_bytes: bytes, builder: ClipBuilder) -> float:
    """완성된 메시를 실제 동작으로 움직였을 때 원본 점에서 벗어나는 최대 거리."""
    _, world = builder.build("runforward")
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

    submod = output / OAR_SUBMOD
    submod.mkdir(parents=True, exist_ok=True)
    (output / BODY).parent.mkdir(parents=True, exist_ok=True)
    jobs = [(name, submod / f"{name}.hkx") for name in CLIPS]
    with ProcessPoolExecutor(4, initializer=_start_worker, initargs=(source, skeever, pynifly)) as pool:
        for report in pool.map(_build_clip, jobs):
            print(
                f"{report['name']:26s} {'원본' if report['native'] else '바닐라 변환'} "
                f"{report['duration']:.2f}초, 오차 {report['error']:.3f}, 최저 {report['lowest']:.2f}, "
                f"옆 이동 {report['side_shift']:.1f}"
            )
            if report["error"] > MAX_CLIP_ERROR:
                failures.append(f"{report['name']}: 압축 오차 {report['error']:.3f}")
            if report["on_ground"] and report["lowest"] < 0:
                failures.append(f"{report['name']}: 바닥 아래 {report['lowest']:.2f}")
            if report["side_shift"] > MAX_SIDE_SHIFT:
                failures.append(f"{report['name']}: 옆으로 {report['side_shift']:.1f} 벗어남")
            if not report["events"]:
                failures.append(f"{report['name']}: 이벤트가 달라졌습니다")
    if failures:
        raise RuntimeError("검증 실패\n" + "\n".join(failures))
    (output / BODY).write_bytes(body)
    write_json(output / OAR_MOD / "config.json", MOD_CONFIG)
    write_json(submod / "config.json", SUBMOD_CONFIG)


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
