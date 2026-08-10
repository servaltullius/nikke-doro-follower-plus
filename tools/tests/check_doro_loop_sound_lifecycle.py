"""루프 효과음 인스턴스 핸들의 수명 처리를 검증한다.

LoopAmbientInstance 는 평범한 int 스크립트 변수라 세이브에 저장되지만,
Sound.Play() 가 돌려주는 인스턴스 핸들은 세이브를 다시 불러오면 무효해진다.

EnsureLoopAmbient() 에는 중복 재생을 막는 `if LoopAmbientInstance != 0 return` 가드가 있다.
(OnLoad 와 OnCellAttach 가 연달아 오면 소리가 끊겨 들렸기 때문에 넣은 가드다.)
이 가드가 있는 상태로 OnLoad 가 저장된 핸들을 그대로 믿으면, 도로롱이 로드된 채 저장한
세이브를 불러왔을 때 죽은 핸들에 걸려 루프음이 영영 재생되지 않는다.

따라서 OnLoad 는 반드시 핸들 수명을 먼저 리셋해야 하고(StopLoopAmbient),
같은 세션 안의 연속 호출인 OnCellAttach 는 가드를 그대로 두어야 한다.
"""

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus" / "scripts" / "Source"
CONTROLLER = "DoroFollowerController.psc"


def strip_comments(source: str) -> str:
    out = []
    in_doc = False
    for line in source.splitlines():
        if in_doc:
            if "}" in line:
                line = line.split("}", 1)[1]
                in_doc = False
            else:
                continue
        if "{" in line:
            head, rest = line.split("{", 1)
            if "}" in rest:
                line = head + rest.split("}", 1)[1]
            else:
                line = head
                in_doc = True
        if ";" in line:
            line = line.split(";", 1)[0]
        out.append(line)
    return "\n".join(out)


def event_body(code: str, header: str) -> str:
    if header not in code:
        raise AssertionError(f"이벤트를 찾을 수 없습니다: {header}")
    return code.split(header, 1)[1].split("EndEvent", 1)[0]


def main() -> int:
    failures = []
    code = strip_comments((SOURCE_DIR / CONTROLLER).read_text(encoding="utf-8"))

    if "float LoopAmbientVolume = 0.70" not in code:
        failures.append("루프 음성 기본 볼륨이 70%가 아닙니다")
    if "float Function GetLoopAmbientVolume()" not in code:
        failures.append("구 세이브와 무관하게 현재 볼륨을 정하는 getter가 없습니다")
    else:
        volume_getter = code.split(
            "float Function GetLoopAmbientVolume()", 1
        )[1].split("EndFunction", 1)[0]
        if "return 0.70" not in volume_getter:
            failures.append("GetLoopAmbientVolume()이 70%를 반환하지 않습니다")
    if (
        "Sound.SetInstanceVolume(LoopAmbientInstance, GetLoopAmbientVolume())"
        not in code
    ):
        failures.append("루프 음성 인스턴스에 70% getter를 적용하지 않습니다")
    if "Sound.SetInstanceVolume(LoopAmbientInstance, LoopAmbientVolume)" in code:
        failures.append("구 세이브의 100% 볼륨 필드를 직접 사용하고 있습니다")

    # 가드가 실제로 존재하는지 (없으면 이 테스트의 전제가 사라진 것)
    ensure = code.split("Function EnsureLoopAmbient()", 1)
    if len(ensure) < 2:
        failures.append("EnsureLoopAmbient() 가 없습니다")
    else:
        ensure_body = ensure[1].split("EndFunction", 1)[0]
        if "LoopAmbientInstance != 0" not in ensure_body:
            failures.append(
                "EnsureLoopAmbient() 에 중복 재생 가드가 없습니다. "
                "가드를 없앴다면 이 테스트도 함께 재검토하세요."
            )

    # StopLoopAmbient 가 핸들을 실제로 0으로 되돌리는지
    if "Function StopLoopAmbient()" not in code:
        failures.append("StopLoopAmbient() 가 없습니다")
    else:
        stop_body = code.split("Function StopLoopAmbient()", 1)[1].split("EndFunction", 1)[0]
        if "LoopAmbientInstance = 0" not in stop_body:
            failures.append("StopLoopAmbient() 이 LoopAmbientInstance 를 0으로 되돌리지 않습니다")

    try:
        on_load = event_body(code, "Event OnLoad()")
    except AssertionError as exc:
        failures.append(str(exc))
        on_load = ""

    if on_load:
        if "StopLoopAmbient()" not in on_load:
            failures.append(
                "OnLoad 가 StopLoopAmbient() 를 호출하지 않습니다. "
                "세이브에서 되살아난 죽은 핸들 때문에 루프음이 재생되지 않습니다."
            )
        elif "EnsureLoopAmbient()" in on_load:
            # 순서가 중요하다: 리셋이 먼저여야 한다.
            if on_load.index("StopLoopAmbient()") > on_load.index("EnsureLoopAmbient()"):
                failures.append(
                    "OnLoad 에서 StopLoopAmbient() 가 EnsureLoopAmbient() 뒤에 있습니다. "
                    "리셋이 먼저여야 합니다."
                )
        else:
            failures.append("OnLoad 가 EnsureLoopAmbient() 를 호출하지 않습니다")

    try:
        on_attach = event_body(code, "Event OnCellAttach()")
        if "StopLoopAmbient()" in on_attach:
            failures.append(
                "OnCellAttach 가 StopLoopAmbient() 를 호출합니다. "
                "같은 세션 안의 연속 호출이므로 가드를 유지해야 소리가 끊기지 않습니다."
            )
    except AssertionError as exc:
        failures.append(str(exc))

    # OnUnload 는 계속 사운드만 멈추고 타이머는 건드리지 않아야 한다.
    try:
        on_unload = event_body(code, "Event OnUnload()")
        if "StopLoopAmbient()" not in on_unload:
            failures.append("OnUnload 가 루프음을 멈추지 않습니다")
        if "UnregisterForUpdate()" in on_unload:
            failures.append(
                "OnUnload 가 UnregisterForUpdate() 를 호출합니다. "
                "원거리 자동 복귀가 다시 불능이 됩니다."
            )
    except AssertionError as exc:
        failures.append(str(exc))

    if failures:
        raise AssertionError("\n".join(failures))

    print("Doro loop sound lifecycle checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
