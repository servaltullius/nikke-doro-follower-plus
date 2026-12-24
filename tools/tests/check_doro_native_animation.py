"""도로롱 전용 동작과 몸 메시가 짝을 이루는지 검증한다.

1.2.0부터 EMBody.nif는 원본 뼈 배치를 쓴다. 바닐라 스키버 동작을 그대로 받으면 몸이 찢어지므로
OAR 동작 35개가 빠짐없이, 도로롱에게만 걸려야 한다. 1.3.0부터는 치유 포즈와 지친 자세가
그 위에 겹치므로, 덮어쓰는 하위 모드도 도로롱에게만, 상태 팩션이 있을 때만 걸려야 한다.

검사 항목:
1. OAR 설정: 하위 모드마다 ESP에 있는 도로롱 NPC와 정해진 상태 팩션만 조건으로 쓰고, 비활성 표시 없음
2. 동작 파일: 하위 모드마다 배포 목록과 이름이 정확히 같고, 모두 SE용(8바이트 포인터) hkx
3. 메시: 원본 뼈 48개를 모두 쓰고, 뼈 이름이 도로롱 뼈대 대응표와 같다
4. 쳐다보기: 대기 중에 두 발로 서는 하위 모드는 동작을 시작할 때 쳐다보기를 막고, 다른 하위 모드는 푼다.
   서서 곁의 플레이어를 올려다보면 목이 천장을 볼 만큼 꺾인다. 끝날 때는 아무것도 바꾸지 않는다
5. 내용: 메시, 동작, 설정이 빌드가 검증한 결과 그대로다(tools/doro_native/outputs.sha256)
6. 배포 목록: 위 파일이 모두 들어 있다

`--mod-dir`로 다른 모드 폴더를 지정할 수 있다(위반 주입 검증용).
"""

import argparse
import json
from pathlib import Path
import struct
import sys


ROOT = Path(__file__).resolve().parents[2]
MOD_DIR = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus"

sys.path[:0] = [str(ROOT), str(ROOT / "tools"), str(ROOT / "tools" / "doro_native")]
import package_doro_release as package  # noqa: E402
import rebuild_doro_esp as rebuild  # noqa: E402
from clips import (  # noqa: E402
    CHEER_CLIPS,
    CLIPS,
    STARTLE_CLIPS,
    TIRED_CLIPS,
    Native,
)
from formats import Nif  # noqa: E402
from rig import BONE_MAP  # noqa: E402

PLUGIN = "AE_StellarBlade_Doro.esp"
HKX_MAGIC = bytes.fromhex("57e0e057 10c0c010")
SE_LAYOUT = (8, 1)  # 포인터 크기, 리틀 엔디언
# 바닐라 행동 그래프가 도는 동안에도 쳐다보기를 막지 않는 대기 동작. 비틀거리기, 반동, 공격은
# quadrupedbehavior.hkx의 BSIsActiveModifier가 스스로 막는다.
UNBLOCKED_CLIPS = ("mt_idle", "aggrowarning1", "combatidle", "idlecombat1")
LOOK_BLOCK = "bDisableHeadTrack"
SUBMODS = {
    "Doro": (CLIPS, None),
    "DoroStartle": (STARTLE_CLIPS, None),
    "DoroTired": (TIRED_CLIPS, rebuild.DORO_TIRED_FACTION_FORMID),
    "DoroCheer": (CHEER_CLIPS, rebuild.DORO_CHEER_FACTION_FORMID),
}


def check_configs(mod_dir: Path) -> list[str]:
    failures = []
    json.loads((mod_dir / package.OAR_MOD_DIR / "config.json").read_text(encoding="utf-8"))
    entries = rebuild.scan_plugin((mod_dir / PLUGIN).read_bytes())["record_entries"]
    records = {(signature, form_id & 0xFFFFFF) for signature, form_id, *_ in entries}
    for submod, (_, faction) in SUBMODS.items():
        path = mod_dir / package.OAR_MOD_DIR / submod / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        if config.get("disabled"):
            failures.append(f"OAR 하위 모드가 꺼져 있습니다: {submod}")
        if not isinstance(config.get("priority"), int):
            failures.append(f"OAR 우선순위가 없습니다: {submod}")
        expected = [("IsActorBase", "Actor base", b"NPC_", rebuild.DORO_NPC_FORMID & 0xFFFFFF)]
        if faction is not None:
            expected.append(("IsInFaction", "Faction", b"FACT", faction & 0xFFFFFF))
        conditions = config.get("conditions", [])
        actual = [
            (c.get("condition"), field, signature, int(c.get(field, {}).get("formID", "0"), 16))
            for c, (_, field, signature, _) in zip(conditions, expected)
            if not c.get("negated") and c.get(field, {}).get("pluginName") == PLUGIN
        ]
        if len(conditions) != len(expected) or actual != expected:
            failures.append(f"OAR 조건이 정해진 것과 다릅니다: {submod} {conditions}")
        for _, _, signature, form_id in expected:
            if (signature, form_id) not in records:
                failures.append(f"ESP에 {signature.decode()} {form_id:X}가 없습니다")
    return failures


def check_clips(mod_dir: Path) -> list[str]:
    failures = []
    root = mod_dir / package.OAR_MOD_DIR
    folders = {path.name for path in root.iterdir() if path.is_dir()}
    if folders != set(package.OAR_SUBMODS):
        failures.append(f"하위 모드 구성이 다릅니다: {sorted(folders ^ set(package.OAR_SUBMODS))}")
    for submod, clips in package.OAR_SUBMODS.items():
        actual = {path.stem for path in (root / submod).glob("*.hkx")}
        if actual != set(clips):
            failures.append(f"{submod}의 동작 구성이 다릅니다: {sorted(actual ^ set(clips))}")
        for name in sorted(actual & set(clips)):
            header = (root / submod / f"{name}.hkx").read_bytes()[:20]
            if header[:8] != HKX_MAGIC or struct.unpack_from("<2B", header, 16) != SE_LAYOUT:
                failures.append(f"SE용 hkx가 아닙니다: {submod}/{name}")
    return failures


def check_look(mod_dir: Path) -> list[str]:
    failures = []
    for submod, (clips, _) in SUBMODS.items():
        path = mod_dir / package.OAR_MOD_DIR / submod / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        stands = any(
            isinstance(clips.get(name), Native) and clips[name].source == "Evade"
            for name in UNBLOCKED_CLIPS
        )
        expected = [
            {
                "function": "SetGraphVariable",
                "requiredVersion": "3.0.0.0",
                "Graph variable": {"graphVariable": LOOK_BLOCK, "graphVariableType": "Bool"},
                "Value to set": {"value": int(stands)},
            }
        ]
        if config.get("functionsOnActivate") != expected:
            failures.append(f"쳐다보기를 막거나 푸는 설정이 다릅니다: {submod}")
        if config.get("runFunctionsOnLoop") is not False:
            failures.append(f"반복되는 동작이 다음 동작의 쳐다보기 설정을 덮어씁니다: {submod}")
        if config.get("functionsOnDeactivate"):
            failures.append(f"끝나는 동작이 다음 동작의 쳐다보기 설정을 덮어씁니다: {submod}")
    return failures


def check_body(mod_dir: Path) -> list[str]:
    shapes = Nif((mod_dir / "Meshes/SB_Doro/EMBody.nif").read_bytes()).skinned_shapes()
    used = {bone.lower() for shape in shapes for bone in shape.bones}
    expected = {bone.lower() for bone in BONE_MAP.values()}
    failures = []
    if used != expected:
        failures.append(f"메시의 뼈가 대응표와 다릅니다: {sorted(used ^ expected)}")
    for shape in shapes:
        if abs(shape.bone_weights.sum(1) - 1).max() > 0.01:
            failures.append(f"가중치 합이 1이 아닙니다: 블록 {shape.block}")
    return failures


def check_package() -> list[str]:
    native = [entry for entry in package.PACKAGE_ENTRIES if entry.startswith(package.OAR_MOD_DIR)]
    failures = []
    packaged = {submod: set(clips) for submod, clips in package.OAR_SUBMODS.items()}
    if packaged != {submod: set(clips) for submod, (clips, _) in SUBMODS.items()}:
        failures.append("배포 목록이 제작 도구의 동작 구성과 다릅니다")
    if len({**CLIPS, **STARTLE_CLIPS}) != 35 or len(native) != 1 + sum(len(clips) + 1 for clips in packaged.values()):
        failures.append(f"배포할 동작 파일 수가 맞지 않습니다: {len(native)}개")
    if "Open Animation Replacer" not in (ROOT / "README.md").read_text(encoding="utf-8"):
        failures.append("README 요구 사항에 Open Animation Replacer가 없습니다")
    return failures


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mod-dir", type=Path, default=MOD_DIR)
    args = parser.parse_args(argv)
    failures = [
        *check_configs(args.mod_dir),
        *check_clips(args.mod_dir),
        *check_look(args.mod_dir),
        *check_body(args.mod_dir),
        *package.native_mismatches(args.mod_dir),
        *check_package(),
    ]
    if failures:
        print("FAIL: 도로롱 전용 동작")
        print("\n".join(f"- {failure}" for failure in failures))
        return 1
    counts = ", ".join(f"{submod} {len(clips)}개" for submod, clips in package.OAR_SUBMODS.items())
    print(f"PASS: 도로롱 전용 동작({counts})과 몸 메시가 짝을 이룹니다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
