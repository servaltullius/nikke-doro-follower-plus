#!/usr/bin/env python3
"""Build and verify the versioned MO2 runtime archive."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import sys
import time
import zipfile

import doro_fomod
import doro_japanese
import scrub_doro_build
from doro_native.manifest import find_mismatches


ROOT = Path(__file__).resolve().parents[1]
MOD_ROOT = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus"
VERSION_FILE = ROOT / "VERSION"
ESP_BUILDER = ROOT / "rebuild_doro_esp.py"
ESP_PATH = MOD_ROOT / "AE_StellarBlade_Doro.esp"
ESP_BACKUP_PATH = MOD_ROOT / "AE_StellarBlade_Doro.esp.bak"
SOURCE_DIR = MOD_ROOT / "scripts" / "Source"
INSTALLED_SCRIPT_DIR = MOD_ROOT / "scripts"
PAPYRUS_BUILD_ROOT = ROOT / ".wine-papyrus" / "drive_c" / "PapyrusBuild"
STAGED_SOURCE_DIR = PAPYRUS_BUILD_ROOT / "src"
COMPILED_SCRIPT_DIR = PAPYRUS_BUILD_ROOT / "out"
FOMOD_IMAGES = {
    doro_fomod.KOREAN_IMAGE: ROOT / "tools" / "doro_fomod_ko.jpg",
    doro_fomod.JAPANESE_IMAGE: ROOT / "tools" / "doro_fomod_ja.jpg",
}

PAPYRUS_STEMS = (
    "DoroAutoTeleport",
    "DoroCommandDismiss",
    "DoroCommandFollow",
    "DoroCommandToggleRest",
    "DoroCommandWait",
    "DoroCollision",
    "DoroFollowerController",
    "DoroHealer",
    "DoroOpenActorInventory",
    "DoroOpenInventory",
    "DoroStorageKeeper",
)

UTF8_BOM = b"\xef\xbb\xbf"

OAR_MOD_DIR = (
    "Meshes/actors/skeever/animations/OpenAnimationReplacer/NikkeDoroFollowerPlus"
)
NATIVE_BODY = "Meshes/SB_Doro/EMBody.nif"

# 도로롱 메시는 바닐라 스키버 동작을 그대로 받으면 찢어진다. 스키버의 동작 35개가 모두 있어야 한다.
SKEEVER_CLIPS = (
    "aggrowarning1",
    "attack1",
    "attack2",
    "attackpowerforward",
    "attackpowerforward_large",
    "attackpowerforward_medium",
    "attackpowerforward_short",
    "combatidle",
    "getupleft",
    "getupright",
    "idlecombat1",
    "mt_idle",
    "recoil",
    "runforward",
    "runforwardl",
    "runforwardr",
    "staggerbacklarge",
    "staggerbacksmall",
    "staggerforward",
    "staggerleft",
    "staggerright",
    "swimforward",
    "trotforward",
    "trotforwardl",
    "trotforwardr",
    "turncannedl180",
    "turncannedl90",
    "turncannedr180",
    "turncannedr90",
    "turnloopingl",
    "turnloopingr",
    "walkbackward",
    "walkforward",
    "walkforwardl",
    "walkforwardr",
)

# 폴짝 뛰어 서는 동작. 도는 동안 플레이어를 쳐다보지 않게 하는 하위 모드에 따로 둔다.
STARTLE_CLIPS = ("aggrowarning1", "idlecombat1")
# 상태에 따라 덮어쓰는 동작. 없는 이름은 평소 동작을 쓴다.
TIRED_CLIPS = ("aggrowarning1", "combatidle", "idlecombat1", "mt_idle")
CHEER_CLIPS = (
    *TIRED_CLIPS,
    *(clip for clip in SKEEVER_CLIPS if clip.startswith("turn")),
)
OAR_SUBMODS = {
    "Doro": tuple(clip for clip in SKEEVER_CLIPS if clip not in STARTLE_CLIPS),
    "DoroStartle": STARTLE_CLIPS,
    "DoroTired": TIRED_CLIPS,
    "DoroCheer": CHEER_CLIPS,
}

PACKAGE_ENTRIES = (
    "AE_StellarBlade_Doro.esp",
    "scripts/DoroAutoTeleport.pex",
    "scripts/DoroCommandDismiss.pex",
    "scripts/DoroCommandFollow.pex",
    "scripts/DoroCommandToggleRest.pex",
    "scripts/DoroCommandWait.pex",
    "scripts/DoroCollision.pex",
    "scripts/DoroFollowerController.pex",
    "scripts/DoroHealer.pex",
    "scripts/DoroOpenActorInventory.pex",
    "scripts/DoroOpenInventory.pex",
    "scripts/DoroStorageKeeper.pex",
    "Meshes/SB_Doro/Doro_HeadACC.nif",
    "Meshes/SB_Doro/GND.nif",
    "Meshes/SB_Doro/EMBody.nif",
    "Meshes/SB_Doro/DoroHead.nif",
    "Seq/AE_StellarBlade_Doro.seq",
    "Sound/FX/DORO_V001_LP.wav",
    "Sound/FX/DORO_V002_LP.wav",
    "Textures/SB_Doro/CH_NPC_Dororog_A.dds",
    "SKSE/Plugins/DoroCollision.dll",
    f"{OAR_MOD_DIR}/config.json",
    *(
        f"{OAR_MOD_DIR}/{submod}/{name}"
        for submod, clips in OAR_SUBMODS.items()
        for name in ("config.json", *(f"{clip}.hkx" for clip in clips))
    ),
)

# 언어마다 다른 파일. 나머지는 어느 언어를 골라도 같다.
LANGUAGE_ENTRIES = (
    "AE_StellarBlade_Doro.esp",
    *(f"scripts/{stem}.pex" for stem in doro_japanese.SCRIPT_TEXT),
)


def hash_stream(stream) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest().upper()


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hash_stream(stream)


def read_version() -> str:
    version = VERSION_FILE.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"VERSION is not a three-part semantic version: {version!r}")
    return version


def require_exact_names(
    directory: Path,
    pattern: str,
    expected_names: set[str],
    label: str,
) -> None:
    if not directory.is_dir():
        raise FileNotFoundError(f"{label} directory is missing: {directory}")
    actual_names = {path.name for path in directory.glob(pattern) if path.is_file()}
    if actual_names != expected_names:
        missing = sorted(expected_names - actual_names)
        unexpected = sorted(actual_names - expected_names)
        raise RuntimeError(
            f"{label} file set differs; missing={missing}, unexpected={unexpected}"
        )


def verify_papyrus_build() -> None:
    source_names = {f"{stem}.psc" for stem in PAPYRUS_STEMS}
    compiled_names = {f"{stem}.pex" for stem in PAPYRUS_STEMS}

    require_exact_names(SOURCE_DIR, "Doro*.psc", source_names, "repository source")
    require_exact_names(
        STAGED_SOURCE_DIR, "*.psc", source_names, "compiler staging"
    )
    require_exact_names(
        COMPILED_SCRIPT_DIR, "Doro*.pex", compiled_names, "compiler output"
    )
    require_exact_names(
        INSTALLED_SCRIPT_DIR, "Doro*.pex", compiled_names, "installed scripts"
    )

    for stem in PAPYRUS_STEMS:
        source_path = SOURCE_DIR / f"{stem}.psc"
        staged_path = STAGED_SOURCE_DIR / f"{stem}.psc"
        compiled_path = COMPILED_SCRIPT_DIR / f"{stem}.pex"
        installed_path = INSTALLED_SCRIPT_DIR / f"{stem}.pex"

        source_text = source_path.read_text(encoding="utf-8-sig")
        expected_staged = UTF8_BOM + source_text.encode("utf-8")
        if staged_path.read_bytes() != expected_staged:
            raise RuntimeError(
                f"compiler staging differs from repository source: {stem}.psc"
            )
        if compiled_path.stat().st_mtime_ns < staged_path.stat().st_mtime_ns:
            raise RuntimeError(
                f"compiler output is older than staged source: {stem}.pex"
            )
        if file_hash(compiled_path) != file_hash(installed_path):
            raise RuntimeError(
                f"installed PEX differs from compiler output: {stem}.pex"
            )


def verify_esp_build() -> None:
    for path, label in (
        (ESP_BUILDER, "ESP builder"),
        (ESP_BACKUP_PATH, "ESP backup"),
        (ESP_PATH, "built ESP"),
    ):
        if not path.is_file():
            raise FileNotFoundError(f"{label} is missing: {path}")

    newest_input_mtime = max(
        ESP_BUILDER.stat().st_mtime_ns,
        ESP_BACKUP_PATH.stat().st_mtime_ns,
    )
    if ESP_PATH.stat().st_mtime_ns < newest_input_mtime:
        raise RuntimeError(
            "built ESP is older than rebuild_doro_esp.py or its .esp.bak input"
        )


def native_mismatches(mod_root: Path) -> list[str]:
    """몸 메시와 OAR 동작이 tools/build_doro_native.py가 검증한 결과 그대로인지 본다."""
    names = [NATIVE_BODY, *(name for name in PACKAGE_ENTRIES if name.startswith(OAR_MOD_DIR))]
    return find_mismatches(mod_root, names)


def verify_native_build() -> None:
    problems = native_mismatches(MOD_ROOT)
    if problems:
        raise RuntimeError("native Doro assets differ from the build:\n" + "\n".join(problems))


def verify_no_user_name() -> None:
    named = [
        path.name
        for path in scrub_doro_build.build_outputs(MOD_ROOT)
        if scrub_doro_build.scrub(path.name, path.read_bytes()) != path.read_bytes()
    ]
    if named:
        raise RuntimeError(
            "built files still name their builder; run tools/scrub_doro_build.py: " + ", ".join(named)
        )


def japanese_files() -> dict[str, bytes]:
    """한국어 완성본에서 만든 일본어판 파일. 이름은 까는 자리다."""
    doro_japanese.check_script_sources({
        stem: (SOURCE_DIR / f"{stem}.psc").read_text(encoding="utf-8-sig")
        for stem in PAPYRUS_STEMS
    })
    files = {}
    for name in LANGUAGE_ENTRIES:
        data = (MOD_ROOT / name).read_bytes()
        if name.endswith(".esp"):
            files[name] = doro_japanese.translate_plugin(data)
        else:
            files[name] = doro_japanese.translate_script(Path(name).stem, data)
    return files


def installer_files(version: str) -> dict[str, bytes]:
    """설치 화면과 일본어판. 모드 폴더에는 없고 ZIP에만 들어간다."""
    return {
        doro_fomod.CONFIG_PATH: doro_fomod.module_config(PACKAGE_ENTRIES, LANGUAGE_ENTRIES),
        doro_fomod.INFO_PATH: doro_fomod.info(version),
        **{name: path.read_bytes() for name, path in FOMOD_IMAGES.items()},
        **{
            f"{doro_fomod.JAPANESE_DIR}/{name}": data
            for name, data in japanese_files().items()
        },
    }


def build_archive(output_path: Path, version: str, replace: bool = False) -> None:
    verify_papyrus_build()
    verify_esp_build()
    verify_native_build()
    verify_no_user_name()

    missing = [
        relative
        for relative in PACKAGE_ENTRIES
        if not (MOD_ROOT / Path(relative)).is_file()
    ]
    if missing:
        raise FileNotFoundError("missing runtime files: " + ", ".join(missing))

    if output_path.exists() and not replace:
        raise FileExistsError(
            f"release archive already exists: {output_path}\n"
            "Use --replace only after rebuilding and revalidating the same version."
        )

    generated = installer_files(version)
    # 같은 입력이면 같은 ZIP이 나오도록, 만들어 낸 파일의 시각도 원본인 ESP에서 가져온다.
    generated_time = time.localtime(ESP_PATH.stat().st_mtime)[:6]

    partial_path = output_path.with_suffix(output_path.suffix + ".partial")
    if partial_path.exists():
        raise FileExistsError(f"partial archive already exists: {partial_path}")

    try:
        with zipfile.ZipFile(
            partial_path,
            mode="x",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as archive:
            for relative in PACKAGE_ENTRIES:
                archive.write(MOD_ROOT / Path(relative), arcname=relative)
            for relative, data in generated.items():
                entry = zipfile.ZipInfo(relative, generated_time)
                entry.external_attr = 0o644 << 16
                archive.writestr(entry, data, zipfile.ZIP_DEFLATED, compresslevel=9)

        with zipfile.ZipFile(partial_path, mode="r") as archive:
            names = archive.namelist()
            if names != [*PACKAGE_ENTRIES, *generated]:
                raise RuntimeError("release archive manifest or entry order differs")
            if archive.testzip() is not None:
                raise RuntimeError("release archive CRC verification failed")

            for relative in PACKAGE_ENTRIES:
                source_hash = file_hash(MOD_ROOT / Path(relative))
                with archive.open(relative, mode="r") as stream:
                    archived_hash = hash_stream(stream)
                if archived_hash != source_hash:
                    raise RuntimeError(
                        f"archived bytes differ from source: {relative}"
                    )
            for relative, data in generated.items():
                if archive.read(relative) != data:
                    raise RuntimeError(f"archived bytes differ from the build: {relative}")

        partial_path.replace(output_path)
    except Exception:
        partial_path.unlink(missing_ok=True)
        raise


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build and verify the versioned Doro MO2 archive."
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="atomically replace an existing archive for the same VERSION",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    version = read_version()
    output_path = ROOT / f"Nikke Doro Follower Plus - {version}.zip"
    build_archive(output_path, version, replace=args.replace)

    print(f"archive={output_path}")
    with zipfile.ZipFile(output_path) as archive:
        print(f"entries={len(archive.namelist())}")
    print(f"bytes={output_path.stat().st_size}")
    print(f"sha256={file_hash(output_path)}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
