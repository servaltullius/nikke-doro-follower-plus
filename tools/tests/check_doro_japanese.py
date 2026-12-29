"""일본어판이 한국어판과 글자만 다르고, 설치 화면이 어느 언어로도 빠짐없이 까는지 확인한다.

번역이 빠진 글, 쓰이지 않는 번역, 글자가 아닌 곳의 변화는 모두 실패로 본다.
"""

from pathlib import Path
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib


ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import doro_fomod as fomod  # noqa: E402
import doro_japanese as japanese  # noqa: E402
import package_doro_release as package  # noqa: E402
import rebuild_doro_esp as rebuild  # noqa: E402


def require(condition: bool, message: str) -> None:
    if not condition:
        print(f"FAIL: {message}")
        raise SystemExit(1)


def require_error(action, message: str) -> None:
    try:
        action()
    except ValueError:
        return
    require(False, message)


def plugin_records(data: bytes) -> list:
    records = []
    for signature, form_id, payload, offset in rebuild.scan_plugin(data)["record_entries"]:
        header = data[offset + 8:offset + 24]
        if struct.unpack_from("<I", header)[0] & japanese.COMPRESSED:
            payload = zlib.decompress(payload[4:])
        records.append((signature, form_id, header, rebuild.parse_subrecords_strict(payload)))
    return records


def expected_value(label: str, value: bytes) -> bytes:
    """일본어판에 있어야 할 값. 표에 있는 글은 그 번역이고, 나머지는 원래 값 그대로다."""
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError:
        return value
    if text.endswith("\0") and text[:-1] in japanese.PLUGIN_TEXT:
        return japanese.PLUGIN_TEXT[text[:-1]].encode("utf-8") + b"\0"
    require(not japanese.has_hangul(text), f"{label}: 번역 표에 없는 한글입니다: {text!r}")
    return value


def check_plugin(korean: bytes, translated: bytes) -> None:
    before, after = plugin_records(korean), plugin_records(translated)
    head = 24 + struct.unpack_from("<I", korean, 4)[0]
    require(korean[:head] == translated[:head], "일본어판의 파일 머리가 다릅니다")
    require([r[:3] for r in before] == [r[:3] for r in after], "일본어판의 레코드 목록이 다릅니다")
    for old, new in zip(before, after):
        label = f"{old[0].decode()} {old[1]:08X}"
        require([s for s, _ in old[3]] == [s for s, _ in new[3]], f"{label}: 서브레코드가 다릅니다")
        for (signature, was), (_, now) in zip(old[3], new[3]):
            require(now == expected_value(label, was), f"{label} {signature}: 번역 표와 다른 값입니다")


def pex_strings(data: bytes) -> tuple[bytes, list[bytes], bytes]:
    offset = 16
    for _ in range(3):
        offset += 2 + struct.unpack_from(">H", data, offset)[0]
    head = data[:offset]
    count = struct.unpack_from(">H", data, offset)[0]
    offset += 2
    strings = []
    for _ in range(count):
        size = struct.unpack_from(">H", data, offset)[0]
        strings.append(data[offset + 2:offset + 2 + size])
        offset += 2 + size
    return head, strings, data[offset:]


def check_script(stem: str, korean: bytes, translated: bytes) -> None:
    (head, before, code), (new_head, after, new_code) = pex_strings(korean), pex_strings(translated)
    require((head, code) == (new_head, new_code), f"{stem}: 바이트코드가 다릅니다")
    require(len(before) == len(after), f"{stem}: 문자열 수가 다릅니다")
    changed = {old.decode(): new.decode() for old, new in zip(before, after) if old != new}
    require(changed == japanese.SCRIPT_TEXT[stem], f"{stem}: 알림이 아닌 문자열이 바뀌었습니다")


def check_texts() -> None:
    tables = [japanese.PLUGIN_TEXT, *japanese.SCRIPT_TEXT.values()]
    for korean, text in (pair for table in tables for pair in table.items()):
        require(japanese.has_hangul(korean), f"한글이 없는 원문입니다: {korean}")
        require(not japanese.has_hangul(text) and text.strip(), f"번역이 비었거나 한글입니다: {korean}")
        # 뒤에 숫자나 음식 이름을 이어 붙이는 문장은 괄호까지 같아야 한다.
        tail = re.search(r" \(\+?$", korean)
        require(not tail or text.endswith(tail.group()), f"이어 붙이는 자리가 다릅니다: {korean}")


def installed(config: ET.Element, choice: int) -> dict[str, str]:
    """고른 언어로 깔리는 파일. 까는 자리 -> ZIP 안의 이름."""
    plugins = config.findall("./installSteps/installStep/optionalFileGroups/group/plugins/plugin")
    files = [*config.findall("./requiredInstallFiles/file"), *plugins[choice].findall("./files/file")]
    result = {}
    for item in files:
        destination = item.get("destination").replace("\\", "/")
        require(destination not in result, f"두 번 까는 파일이 있습니다: {destination}")
        result[destination] = item.get("source").replace("\\", "/")
    return result


def check_installer(archive: dict[str, bytes]) -> None:
    config = ET.fromstring(archive[fomod.CONFIG_PATH])
    groups = config.findall("./installSteps/installStep/optionalFileGroups/group")
    require([g.get("type") for g in groups] == ["SelectExactlyOne"], "언어를 하나만 고르는 화면이 아닙니다")
    kinds = [t.get("name") for t in groups[0].findall("./plugins/plugin/typeDescriptor/type")]
    require(kinds == ["Recommended", "Optional"], "한국어가 미리 골라져 있지 않습니다")
    for image in config.iter("image"):
        require(image.get("path").replace("\\", "/") in archive, "설치 화면의 그림이 ZIP에 없습니다")

    for choice in range(2):
        files = installed(config, choice)
        require(set(files) == set(package.PACKAGE_ENTRIES), f"{choice}번 언어로 깔면 파일이 다릅니다")
        for destination, source in files.items():
            japanese_file = choice == 1 and destination in package.LANGUAGE_ENTRIES
            expected = f"{fomod.JAPANESE_DIR}/{destination}" if japanese_file else destination
            require(source == expected, f"{destination}: 다른 파일을 깝니다: {source}")
            require(source in archive, f"ZIP에 없는 파일을 깝니다: {source}")
    require(ET.fromstring(archive[fomod.INFO_PATH]).findtext("Version") == package.read_version(),
            "설치 화면의 버전이 VERSION과 다릅니다")


def check_guards(plugin: bytes) -> None:
    """번역 표가 원문과 어긋나면 멈추는지, 어긋난 자료를 넣어 본다."""
    require_error(lambda: japanese.translate_plugin(plugin.replace("도로롱 보관함".encode(), "도로롱 보관하".encode())),
                  "번역이 없는 이름을 넘어갔습니다")
    group = 24 + struct.unpack_from("<I", plugin, 4)[0]
    require(plugin[group:group + 4] == b"GRUP", "ESP의 첫 그룹을 찾지 못했습니다")
    for size in (0, 23, len(plugin)):
        broken = plugin[:group + 4] + struct.pack("<I", size) + plugin[group + 8:]
        require_error(lambda: japanese.translate_plugin(broken), f"크기가 {size}인 그룹을 넘어갔습니다")
    require_error(lambda: japanese.translate_plugin(plugin[:-1]), "끝이 잘린 ESP를 넘어갔습니다")
    sources = {
        stem: (package.SOURCE_DIR / f"{stem}.psc").read_text(encoding="utf-8-sig")
        for stem in package.PAPYRUS_STEMS
    }
    japanese.check_script_sources(sources)
    extra = sources | {"DoroCollision": sources["DoroCollision"] + '\nDebug.Notification("새 알림; 끝") ; 주석\n'}
    require_error(lambda: japanese.check_script_sources(extra), "번역이 없는 알림을 넘어갔습니다")
    stale = sources | {"DoroStorageKeeper": sources["DoroStorageKeeper"].replace("열 수 없습니다", "못 엽니다")}
    require_error(lambda: japanese.check_script_sources(stale), "원문이 바뀐 알림을 넘어갔습니다")
    literals = '{설명 "가"}\n;/ "나" /;\nx = "다;라" ; "마"\ny = "{바}" + ";/ 사 /;"\n'
    require(japanese.shown_literals(literals) == {"다;라", "{바}", ";/ 사 /;"},
            "주석과 문자열을 가르지 못합니다")


def main() -> int:
    plugin = package.ESP_PATH.read_bytes()
    check_texts()
    check_guards(plugin)
    generated = package.installer_files(package.read_version())
    check_plugin(plugin, generated[f"{fomod.JAPANESE_DIR}/{package.ESP_PATH.name}"])
    for stem in japanese.SCRIPT_TEXT:
        name = f"scripts/{stem}.pex"
        check_script(stem, (package.MOD_ROOT / name).read_bytes(), generated[f"{fomod.JAPANESE_DIR}/{name}"])
    check_installer(generated | dict.fromkeys(package.PACKAGE_ENTRIES, b""))
    print(f"PASS: 일본어판은 글자만 다르고, 어느 언어를 골라도 {len(package.PACKAGE_ENTRIES)}개 파일이 깔립니다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
