"""설치할 때 언어를 고르는 FOMOD 설정(ModuleConfig.xml, info.xml)을 만든다.

ZIP의 맨 위는 한국어판 그대로라서 FOMOD를 읽지 않는 도구로 풀어도 한국어판이 된다.
모든 언어에 같은 파일은 requiredInstallFiles에, 언어마다 다른 파일은 고르는 항목에만 적는다.
같은 자리에 두 번 까는 파일이 없으므로 모드 관리자가 파일을 덮는 순서와 상관없다.
"""

from __future__ import annotations

from collections.abc import Iterable
import xml.etree.ElementTree as ET


CONFIG_PATH = "fomod/ModuleConfig.xml"
INFO_PATH = "fomod/info.xml"
KOREAN_IMAGE = "fomod/doro_ko.jpg"
JAPANESE_IMAGE = "fomod/doro_ja.jpg"
JAPANESE_DIR = "Japanese"

MOD_NAME = "Nikke Doro Follower Plus"
WEBSITE = "https://github.com/servaltullius/nikke-doro-follower-plus"
SCHEMA = "http://qconsulting.ca/fo3/ModConfig5.0.xsd"
XSI = "http://www.w3.org/2001/XMLSchema-instance"

# MO2의 두 설치기는 설명 칸에 HTML을 그린다. 창의 나머지는 MO2의 테마가 정하므로 모드가 바꿀 수 있는 것은 이 칸과 그림뿐이다.
# body의 바탕색은 기본 설치기의 칸 전체를, 표의 바탕색은 FOMOD Plus에서 글 뒤를 칠한다.
# 어두운 테마의 흰 글자가 묻히지 않도록 글자색도 정한다. 태그를 모르는 관리자에서도 읽히도록 태그는 첫 줄에만 둔다.
def _panel(background: str, text: str, title_color: str, title: str, body: str) -> str:
    return (
        f'<body bgcolor="{background}"><table width="100%" cellpadding="6" bgcolor="{background}"><tr>'
        f'<td style="color:{text};white-space:pre-wrap"><b style="color:{title_color}">{title}</b>\n{body}'
    )


# MO2 기본 설치기의 글 상자에는 다섯 줄까지 스크롤 없이 들어간다.
KOREAN_ABOUT = _panel("#ffe1ec", "#5a2b40", "#cf2f6b", "♥ 도로! 이름과 대화, 알림이 한국어로 나와요.", """\
♥ 만나는 곳: 화이트런의 벨레쏘어 잡화점
♥ 꼭 필요한 모드: SKSE64, Address Library, Open Animation Replacer
♥ 게임 버전이 1.6.1130보다 낮으면 BEES도 필요해요.
♥ Open Animation Replacer가 없으면 도로롱의 몸이 찢어져 보여요.""")

# 한국어로 하는 사람이 잘못 고르지 않게 첫 줄에 한국어로도 알린다.
JAPANESE_ABOUT = _panel("#ece3ff", "#3f2f63", "#6b3fc0", "♥ 日本語で表示されます。한국어 글꼴에서는 네모(□)로 보여요.", """\
♥ 会える場所：ホワイトランのベレソア一般雑貨店
♥ 必須MOD：SKSE64、Address Library、Open Animation Replacer
♥ ゲームのバージョンが1.6.1130未満ならBEESも必要です。
♥ Open Animation ReplacerがないとDoroの体が崩れます。""")


def _windows(path: str) -> str:
    return path.replace("/", "\\")


def _add_files(parent: ET.Element, folder: str, names: Iterable[str]) -> None:
    for name in names:
        source = f"{folder}/{name}" if folder else name
        ET.SubElement(
            parent, "file", source=_windows(source), destination=_windows(name), priority="0"
        )


def _render(root: ET.Element) -> bytes:
    ET.indent(root, space="\t")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"


def module_config(names: Iterable[str], language_names: Iterable[str]) -> bytes:
    """names는 까는 파일 전부, language_names는 그 가운데 언어마다 다른 파일이다."""
    language_names = tuple(language_names)
    common = [name for name in names if name not in language_names]

    root = ET.Element("config", {
        "xmlns:xsi": XSI,
        "xsi:noNamespaceSchemaLocation": SCHEMA,
    })
    ET.SubElement(root, "moduleName").text = MOD_NAME
    ET.SubElement(root, "moduleImage", path=_windows(KOREAN_IMAGE))
    _add_files(ET.SubElement(root, "requiredInstallFiles"), "", common)

    steps = ET.SubElement(root, "installSteps", order="Explicit")
    step = ET.SubElement(steps, "installStep", name="♥ 도로롱 데려가기 / Doroと一緒に ♥")
    groups = ET.SubElement(step, "optionalFileGroups", order="Explicit")
    group = ET.SubElement(groups, "group", name="게임에 나올 글자 / 表示する言語", type="SelectExactlyOne")
    plugins = ET.SubElement(group, "plugins", order="Explicit")
    for name, description, image, folder, kind in (
        ("한국어 ♥ 도로롱", KOREAN_ABOUT, KOREAN_IMAGE, "", "Recommended"),
        ("日本語 ♥ Doro", JAPANESE_ABOUT, JAPANESE_IMAGE, JAPANESE_DIR, "Optional"),
    ):
        plugin = ET.SubElement(plugins, "plugin", name=name)
        ET.SubElement(plugin, "description").text = description
        ET.SubElement(plugin, "image", path=_windows(image))
        _add_files(ET.SubElement(plugin, "files"), folder, language_names)
        ET.SubElement(ET.SubElement(plugin, "typeDescriptor"), "type", name=kind)
    return _render(root)


def info(version: str) -> bytes:
    root = ET.Element("fomod")
    ET.SubElement(root, "Name").text = MOD_NAME
    ET.SubElement(root, "Version").text = version
    ET.SubElement(root, "Website").text = WEBSITE
    return _render(root)
