"""VMAD 오브젝트 프로퍼티가 PSC 선언 타입과 맞는 레코드를 가리키는지 검증한다.

1.1.4까지 `Sound Property LoopAmbientSound`에 SNDR이 들어가 있었다. 그래서 게임이 로드할 때
"cannot be bound because ... is not the right type"로 바인딩을 거부했고, 프로퍼티는 조용히
None이 됐다(Papyrus `Sound`는 SOUN 폼 타입이다). 이런 타입 불일치는 컴파일도 빌드도 통과하므로,
도로롱 NPC VMAD의 플러그인 소유 오브젝트 프로퍼티마다 PSC에 선언된 타입이 요구하는 레코드
시그니처를 대조한다. 모르는 타입은 실패로 처리해 표를 갱신하게 한다.

`--plugin`/`--source-dir`로 다른 파일을 지정할 수 있다(위반 주입 검증용).
"""

import argparse
from pathlib import Path
import re
import struct
import sys


ROOT = Path(__file__).resolve().parents[2]
MOD_DIR = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus"
PLUGIN_NAME = "AE_StellarBlade_Doro.esp"
DORO_NPC_FORMID = 0x01000800
MOD_INDEX = 0x01000000

sys.path.insert(0, str(ROOT))
import rebuild_doro_esp as rebuild  # noqa: E402


# Papyrus 스크립트 타입 -> 바인딩 가능한 레코드 시그니처
PAPYRUS_TYPE_SIGNATURES = {
    "faction": {b"FACT"},
    "sound": {b"SOUN"},
    "sounddescriptor": {b"SNDR"},
    "container": {b"CONT"},
    "quest": {b"QUST"},
    "dialoguefollowerscript": {b"QUST"},
}


def strip_comments(source: str) -> str:
    source = re.sub(r"\{.*?\}", "", source, flags=re.S)
    return "\n".join(line.split(";", 1)[0] for line in source.splitlines())


def declared_property_types(source_dir: Path, script: str) -> dict:
    code = strip_comments((source_dir / f"{script}.psc").read_text(encoding="utf-8"))
    return {
        name.lower(): type_name.lower()
        for type_name, name in re.findall(
            r"^\s*(\w+)\s+Property\s+(\w+)\b", code, flags=re.M | re.I
        )
    }


def doro_vmad(entries) -> bytes:
    for signature, formid, payload, _ in entries:
        if signature == b"NPC_" and formid == DORO_NPC_FORMID:
            vmads = [
                value
                for sub_signature, value in rebuild.parse_subrecords_strict(payload)
                if sub_signature == b"VMAD"
            ]
            if len(vmads) != 1:
                raise AssertionError(f"Doro NPC VMAD count={len(vmads)}, expected 1")
            return vmads[0]
    raise AssertionError("Doro NPC record was not found")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plugin", type=Path, default=MOD_DIR / PLUGIN_NAME)
    parser.add_argument(
        "--source-dir", type=Path, default=MOD_DIR / "scripts" / "Source"
    )
    args = parser.parse_args(argv)

    failures = []
    entries = rebuild.scan_plugin(args.plugin.read_bytes())["record_entries"]
    signatures_by_formid = {}
    for signature, formid, payload, _ in entries:
        signatures_by_formid.setdefault(formid, set()).add(signature)

    _, _, scripts = rebuild.parse_object_vmad(doro_vmad(entries))
    checked = 0
    for script_name, script in scripts.items():
        declared = declared_property_types(args.source_dir, script_name)
        for property_name, prop in script["properties"].items():
            type_name = declared.get(property_name.lower())
            if type_name is None:
                failures.append(f"{script_name}.{property_name}: PSC에 선언이 없습니다")
                continue
            formid = prop["formid"]
            if formid & 0xFF000000 != MOD_INDEX:
                continue  # 마스터 폼은 이 ESP만으로 타입을 확인할 수 없다
            allowed = PAPYRUS_TYPE_SIGNATURES.get(type_name)
            if allowed is None:
                failures.append(
                    f"{script_name}.{property_name}: Papyrus 타입 '{type_name}'의 "
                    "레코드 시그니처가 표에 없습니다"
                )
                continue
            actual = signatures_by_formid.get(formid, set())
            if not actual:
                failures.append(
                    f"{script_name}.{property_name}: 0x{formid:08X} 레코드가 ESP에 없습니다"
                )
            elif not actual <= allowed:
                failures.append(
                    f"{script_name}.{property_name} ({type_name}): 0x{formid:08X}는 "
                    f"{sorted(s.decode() for s in actual)} 레코드라 바인딩되지 않습니다 "
                    f"(필요: {sorted(s.decode() for s in allowed)})"
                )
            checked += 1

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1

    print(f"OK: 플러그인 소유 오브젝트 프로퍼티 {checked}개의 레코드 타입 확인")
    return 0


if __name__ == "__main__":
    sys.exit(main())
