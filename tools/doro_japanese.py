"""한국어 완성본에서 일본어판 파일을 만든다.

플러그인과 스크립트 가운데 화면에 나오는 문자열만 바꾼다. 레코드, 조건, 바이트코드는 한국어판과 같다.
게임의 언어 설정으로 고르지 않고 설치할 때 사용자가 고른다. 한국어 패치 가운데에는 sLanguage=JAPANESE인
게임에 한글을 넣는 것이 있어서 설정만으로는 화면의 언어를 알 수 없다.

번역이 빠진 한글이 남거나 쓰이지 않는 번역이 있으면 ValueError로 멈춘다.
"""

from __future__ import annotations

import re
import struct
import zlib


# 일본에서는 도로롱을 "Doro"라고 부른다. 도로롱의 울음 자막도 원래 "Doro!"다.
# 장소와 종족의 이름은 스카이림 일본어판의 표기를 따른다.
PLUGIN_TEXT = {
    "도로롱": "Doro",
    "스키버": "スキーヴァー",
    "벨레쏘어의 잡화점": "ベレソア一般雑貨店",
    "도로 헤드": "Doroヘッド",
    "도로 머리 장신구": "Doroの髪飾り",
    "도로롱 보관함": "Doroの保管箱",
    "도로롱 동행 상태": "Doroの同行状態",
    "도로롱 대기 상태": "Doroの待機状態",
    "도로롱 치유 포즈": "Doroの治癒ポーズ",
    "도로롱 지친 상태": "Doroの疲労状態",
    "도로롱 쉬지 않기": "Doroの休憩なし",
    "(헥헥)": "(ハァハァ)",
    "*부산스러운 소리*": "*ガサゴソ*",
    "다시 따라와, 도로롱.": "またついて来て、Doro。",
    "여기서 기다리세요.": "ここで待っていて。",
    "짐을 맡아줘, 도로롱.": "荷物を預かってくれる？",
    "소지품 좀 볼게, 도로롱.": "持ち物を見せて。",
    "쉬지 말고 계속 치유해 줘, 도로롱.": "休まずに治癒を続けて。",
    "이제 지치면 쉬어도 돼, 도로롱.": "疲れたら休んでいいよ。",
    "이제 집으로 돌아가세요. 도로롱": "もう家に帰っていいよ。",
}

SCRIPT_TEXT = {
    "DoroFollowerController": {
        "도로롱이 다른 팔로워 시스템에서 관리되고 있습니다.": "Doroは他のフォロワーシステムに管理されています。",
        "도로롱의 이전 추종 상태를 안전하게 이전하지 못했습니다.": "Doroの以前の同行状態を安全に引き継げませんでした。",
    },
    "DoroHealer": {
        "도로롱이 쉬지 않고 치유합니다.": "Doroは休まずに治癒を続けます。",
        "도로롱이 지치면 쉬면서 치유합니다.": "Doroは疲れたら休みながら治癒します。",
        "도로롱이 간식을 먹고 기운을 차렸습니다! (": "Doroはおやつを食べて元気になりました！ (",
        "도로롱이 당신을 치유합니다! (+": "Doroが体力を回復してくれました！ (+",
        "도로롱이 지쳐서 엎드려 쉽니다.": "Doroは疲れて、伏せて休んでいます。",
    },
    "DoroStorageKeeper": {
        "도로롱 보관함을 열 수 없습니다.": "Doroの保管箱を開けません。",
    },
}

COMPRESSED = 0x00040000
RECORD_HEADER = 24
PEX_MAGIC = 0xFA57C0DE

_HANGUL = re.compile("[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")


def has_hangul(text: str) -> bool:
    return _HANGUL.search(text) is not None


def _zstring(data: bytes) -> str | None:
    """끝에 0이 하나 붙은 UTF-8 문자열이면 그 글을, 아니면 None을 돌려준다."""
    if len(data) < 2 or data[-1] != 0 or 0 in data[:-1]:
        return None
    try:
        return data[:-1].decode("utf-8")
    except UnicodeDecodeError:
        return None


def _translate_payload(label: str, payload: bytes, used: set[str]) -> bytes:
    result = bytearray()
    offset = 0
    while offset < len(payload):
        signature, size = struct.unpack_from("<4sH", payload, offset)
        value = payload[offset + 6:offset + 6 + size]
        if len(value) != size or signature == b"XXXX":
            raise ValueError(f"{label}: 읽을 수 없는 서브레코드 {signature!r}")
        text = _zstring(value)
        if text is not None and has_hangul(text):
            if text not in PLUGIN_TEXT:
                raise ValueError(f"{label} {signature.decode()}: 번역이 없습니다: {text!r}")
            used.add(text)
            value = PLUGIN_TEXT[text].encode("utf-8") + b"\0"
        result += struct.pack("<4sH", signature, len(value)) + value
        offset += 6 + size
    return bytes(result)


def _translate_block(data: bytes, used: set[str]) -> bytes:
    result = bytearray()
    offset = 0
    while offset < len(data):
        header = data[offset:offset + RECORD_HEADER]
        if len(header) != RECORD_HEADER:
            raise ValueError("ESP의 레코드 머리가 잘렸습니다")
        signature, size = struct.unpack_from("<4sI", header)
        # GRUP의 크기에는 머리 24바이트가 들어 있고, 레코드의 크기에는 없다.
        end = offset + size + (0 if signature == b"GRUP" else RECORD_HEADER)
        if not offset + RECORD_HEADER <= end <= len(data):
            raise ValueError(f"ESP의 {signature!r} 크기가 맞지 않습니다: {size}")
        body = data[offset + RECORD_HEADER:end]
        offset = end
        if signature == b"GRUP":
            body = _translate_block(body, used)
            result += signature + struct.pack("<I", RECORD_HEADER + len(body)) + header[8:] + body
            continue
        flags, form_id = struct.unpack_from("<II", header, 8)
        label = f"{signature.decode()} {form_id:08X}"
        if flags & COMPRESSED:
            plain = zlib.decompress(body[4:])
            translated = _translate_payload(label, plain, used)
            if translated != plain:
                body = struct.pack("<I", len(translated)) + zlib.compress(translated)
        else:
            body = _translate_payload(label, body, used)
        result += signature + struct.pack("<I", len(body)) + header[8:] + body
    return bytes(result)


def translate_plugin(data: bytes) -> bytes:
    """ESP의 이름, 대화, 자막을 일본어로 바꾼다. 만든 이가 적힌 파일 머리(TES4)는 그대로 둔다."""
    signature, size = struct.unpack_from("<4sI", data)
    if signature != b"TES4":
        raise ValueError("ESP가 아닙니다")
    body_start = RECORD_HEADER + size
    used: set[str] = set()
    result = data[:body_start] + _translate_block(data[body_start:], used)
    if unused := sorted(PLUGIN_TEXT.keys() - used):
        raise ValueError(f"플러그인에 없는 문장의 번역이 있습니다: {unused}")
    return result


def shown_literals(source: str) -> set[str]:
    """PSC에서 설명 주석을 뺀 코드의 문자열 가운데 한글이 든 것. 모두 화면에 나온다."""
    # 문자열 안의 세미콜론과 중괄호를 주석으로 보지 않도록 문자열과 주석을 한 번에 훑는다.
    tokens = re.findall(r'"((?:[^"\\\n]|\\.)*)"|;/.*?/;|\{.*?\}|;[^\n]*', source, flags=re.S)
    return {token for token in tokens if has_hangul(token)}


def check_script_sources(sources: dict[str, str]) -> None:
    """스크립트가 화면에 내보내는 한글과 번역 표가 정확히 맞는지 본다."""
    for stem, source in sources.items():
        shown = shown_literals(source)
        translated = SCRIPT_TEXT.get(stem, {}).keys()
        if missing := sorted(shown - translated):
            raise ValueError(f"{stem}: 번역이 없습니다: {missing}")
        if unused := sorted(translated - shown):
            raise ValueError(f"{stem}: 스크립트에 없는 문장의 번역이 있습니다: {unused}")
    if unknown := sorted(SCRIPT_TEXT.keys() - sources.keys()):
        raise ValueError(f"없는 스크립트의 번역이 있습니다: {unknown}")


def _read_string(data: bytes, offset: int) -> tuple[bytes, int]:
    (size,) = struct.unpack_from(">H", data, offset)
    start = offset + 2
    return data[start:start + size], start + size


def translate_script(stem: str, data: bytes) -> bytes:
    """PEX 문자열 표의 알림 문장만 바꾼다. 코드는 표의 번호로 문자열을 가리키므로 그대로 쓴다."""
    if struct.unpack_from(">I", data)[0] != PEX_MAGIC:
        raise ValueError(f"{stem}: PEX가 아닙니다")
    offset = 16
    for _ in range(3):  # 소스 파일, 사용자, 컴퓨터 이름
        _, offset = _read_string(data, offset)
    table_start = offset
    (count,) = struct.unpack_from(">H", data, offset)
    offset += 2
    remaining = {korean.encode("utf-8"): text.encode("utf-8") for korean, text in SCRIPT_TEXT[stem].items()}
    table = bytearray()
    for _ in range(count):
        text, offset = _read_string(data, offset)
        text = remaining.pop(text, text)
        table += struct.pack(">H", len(text)) + text
    if remaining:
        raise ValueError(f"{stem}: PEX에 없는 문장입니다: {[text.decode() for text in remaining]}")
    return data[:table_start] + struct.pack(">H", count) + bytes(table) + data[offset:]
