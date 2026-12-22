"""도로롱 전용 동작과 몸 메시가 짝을 이루는지 검증한다.

1.2.0부터 EMBody.nif는 원본 뼈 배치를 쓴다. 바닐라 스키버 동작을 그대로 받으면 몸이 찢어지므로
OAR 동작 35개가 빠짐없이, 도로롱에게만 걸려야 한다.

검사 항목:
1. OAR 설정: 조건은 ESP에 있는 도로롱 NPC 하나, 비활성 표시 없음
2. 동작 파일: 스키버 동작 35개와 이름이 정확히 같고, 모두 SE용(8바이트 포인터) hkx
3. 메시: 원본 뼈 48개를 모두 쓰고, 뼈 이름이 도로롱 뼈대 대응표와 같다
4. 내용: 메시, 동작, 설정이 빌드가 검증한 결과 그대로다(tools/doro_native/outputs.sha256)
5. 배포 목록: 위 파일이 모두 들어 있다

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
from clips import CLIPS  # noqa: E402
from formats import Nif  # noqa: E402
from rig import BONE_MAP  # noqa: E402

PLUGIN = "AE_StellarBlade_Doro.esp"
HKX_MAGIC = bytes.fromhex("57e0e057 10c0c010")
SE_LAYOUT = (8, 1)  # 포인터 크기, 리틀 엔디언


def check_configs(mod_dir: Path) -> list[str]:
    failures = []
    json.loads((mod_dir / package.OAR_MOD_DIR / "config.json").read_text(encoding="utf-8"))
    config = json.loads(
        (mod_dir / package.OAR_CLIP_DIR / "config.json").read_text(encoding="utf-8")
    )
    if config.get("disabled"):
        failures.append("OAR 하위 모드가 꺼져 있습니다")
    if not isinstance(config.get("priority"), int):
        failures.append("OAR 우선순위가 없습니다")
    conditions = config.get("conditions", [])
    if [c.get("condition") for c in conditions] != ["IsActorBase"] or conditions[0].get("negated"):
        failures.append(f"OAR 조건이 도로롱 액터 하나가 아닙니다: {conditions}")
        return failures
    actor = conditions[0].get("Actor base", {})
    local_id = int(actor.get("formID", "0"), 16)
    entries = rebuild.scan_plugin((mod_dir / PLUGIN).read_bytes())["record_entries"]
    npcs = {
        form_id & 0xFFFFFF for signature, form_id, *_ in entries if signature in ("NPC_", b"NPC_")
    }
    doro = rebuild.DORO_NPC_FORMID & 0xFFFFFF
    if doro not in npcs:
        failures.append("ESP에 도로롱 NPC가 없습니다")
    if actor.get("pluginName") != PLUGIN or local_id != doro:
        failures.append(f"OAR 조건의 액터가 도로롱이 아닙니다: {actor}")
    return failures


def check_clips(mod_dir: Path) -> list[str]:
    failures = []
    clip_dir = mod_dir / package.OAR_CLIP_DIR
    actual = {path.stem for path in clip_dir.glob("*.hkx")}
    expected = set(package.SKEEVER_CLIPS)
    if actual != expected:
        failures.append(f"동작 구성이 다릅니다: {sorted(actual ^ expected)}")
    for name in sorted(actual & expected):
        header = (clip_dir / f"{name}.hkx").read_bytes()[:20]
        if header[:8] != HKX_MAGIC or struct.unpack_from("<2B", header, 16) != SE_LAYOUT:
            failures.append(f"SE용 hkx가 아닙니다: {name}")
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
    if set(package.SKEEVER_CLIPS) != set(CLIPS) or len(CLIPS) != 35 or len(native) != 37:
        failures.append(f"배포 목록이 제작 도구의 동작 구성과 다릅니다: {len(native)}개")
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
        *check_body(args.mod_dir),
        *package.native_mismatches(args.mod_dir),
        *check_package(),
    ]
    if failures:
        print("FAIL: 도로롱 전용 동작")
        print("\n".join(f"- {failure}" for failure in failures))
        return 1
    print(f"PASS: 도로롱 전용 동작 {len(package.SKEEVER_CLIPS)}개와 몸 메시가 짝을 이룹니다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
