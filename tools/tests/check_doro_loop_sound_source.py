"""도로롱 루프 효과음의 재생 경로가 오디오 템플릿 하나뿐인지 검증한다.

루프음은 엔진이 재생한다. 도로롱 NPC가 CSCR로 AudioTemplateDORO를 상속하고, 템플릿의
CSDT 7 슬롯이 SNDR DORO_SkeeverBreatheLP를 가리킨다(바닐라 AudioTemplateSkeever의
NPCSkeeverBreatheLP와 같은 구조). 엔진이 로드/언로드에 맞춰 시작과 정지를 맡는다.

1.1.4까지 스크립트에도 Sound.Play 경로가 있었지만 프로퍼티 바인딩이 깨져 죽어 있었다.
그 바인딩을 살린 테스트 빌드에서 같은 루프가 두 겹으로 들렸다. 그래서 스크립트 경로는 제거했고,
볼륨(70%)은 SNDR 정적 감쇠로 조절한다.

검사 항목:
1. ESP: CSCR → AudioTemplateDORO, CSDT 7 → 루프 SNDR, 정적 감쇠 3.10 dB, SOUN 레코드 없음
   (rebuild_doro_esp.validate_loop_sound_source).
2. 도로롱 PSC 어디에서도 Sound를 재생하거나 Sound 프로퍼티를 두지 않는다.

`--plugin`/`--source-dir`로 다른 파일을 지정할 수 있다(위반 주입 검증용).
"""

import argparse
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[2]
MOD_DIR = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus"

sys.path.insert(0, str(ROOT))
import rebuild_doro_esp as rebuild  # noqa: E402

SCRIPT_SOUND_PATTERNS = (
    (r"^\s*Sound\s+Property\b", "Sound 프로퍼티"),
    (r"\.Play\s*\(", "Sound.Play 호출"),
    (r"\bSound\.(?:SetInstanceVolume|StopInstance)\s*\(", "사운드 인스턴스 제어"),
    (r"\bLoopAmbient\w*", "구 LoopAmbient 루프음 코드"),
)


def strip_comments(source: str) -> str:
    source = re.sub(r"\{.*?\}", "", source, flags=re.S)
    return "\n".join(line.split(";", 1)[0] for line in source.splitlines())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--plugin", type=Path, default=MOD_DIR / "AE_StellarBlade_Doro.esp"
    )
    parser.add_argument(
        "--source-dir", type=Path, default=MOD_DIR / "scripts" / "Source"
    )
    args = parser.parse_args(argv)

    data = args.plugin.read_bytes()
    entries = rebuild.scan_plugin(data)["record_entries"]
    failures = [f"ESP: {error}" for error in rebuild.validate_loop_sound_source(data, entries)]

    sources = sorted(args.source_dir.glob("Doro*.psc"))
    if not sources:
        failures.append(f"PSC 소스를 찾지 못했습니다: {args.source_dir}")
    for path in sources:
        code = strip_comments(path.read_text(encoding="utf-8"))
        for pattern, label in SCRIPT_SOUND_PATTERNS:
            if re.search(pattern, code, flags=re.M | re.I):
                failures.append(
                    f"{path.name}: {label} 발견 — 오디오 템플릿 루프와 두 겹으로 재생됩니다"
                )

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1

    print(f"OK: 루프음은 오디오 템플릿 단일 경로이고 PSC {len(sources)}개에 재생 코드가 없습니다")
    return 0


if __name__ == "__main__":
    sys.exit(main())
