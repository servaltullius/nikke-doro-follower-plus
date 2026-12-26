"""ESP 빌더가 참조 바이트가 아니라 실제 커스텀 레코드를 검증하는지 확인한다."""

from pathlib import Path
import struct
import sys


ROOT = Path(__file__).resolve().parents[2]
PLUGIN = (
    ROOT
    / "[NoDelete] [001-020]Nikke Doro Follower Plus"
    / "AE_StellarBlade_Doro.esp"
)

sys.path.insert(0, str(ROOT))
import rebuild_doro_esp as rebuild  # noqa: E402


def strip_top_level_group(data: bytes, label: bytes) -> bytes:
    tes4_size = struct.unpack_from("<I", data, 4)[0]
    offset = 24 + tes4_size
    result = data[:offset]
    removed = 0

    while offset < len(data):
        signature = data[offset : offset + 4]
        size = struct.unpack_from("<I", data, offset + 4)[0]
        total = size if signature == b"GRUP" else 24 + size
        is_target = (
            signature == b"GRUP"
            and struct.unpack_from("<I", data, offset + 12)[0] == 0
            and data[offset + 8 : offset + 12] == label
        )
        if is_target:
            removed += 1
        else:
            result += data[offset : offset + total]
        offset += total

    if removed != 1:
        raise AssertionError(
            f"top-level {label.decode()} GRUP count={removed}, expected exactly 1"
        )
    return result


def corrupt_recruit_dlbr_link(data: bytes) -> bytes:
    result = bytearray(data)
    stats = rebuild.scan_plugin(data)
    matches = [
        (payload, offset)
        for signature, formid, payload, offset in stats["record_entries"]
        if signature == b"DLBR" and formid == rebuild.DORO_REHIRE_BRANCH_FORMID
    ]
    if len(matches) != 1:
        raise AssertionError(f"Recruit DLBR count={len(matches)}, expected 1")

    payload, record_offset = matches[0]
    sub_offset = 0
    while sub_offset < len(payload):
        signature = payload[sub_offset : sub_offset + 4]
        size = struct.unpack_from("<H", payload, sub_offset + 4)[0]
        if signature == b"SNAM":
            if size != 4:
                raise AssertionError(f"Recruit DLBR SNAM size={size}, expected 4")
            struct.pack_into(
                "<I",
                result,
                record_offset + 24 + sub_offset + 6,
                rebuild.DORO_WAIT_DIAL_FORMID,
            )
            return bytes(result)
        sub_offset += 6 + size

    raise AssertionError("Recruit DLBR SNAM was not found")


def replace_once(data: bytes, old: bytes, new: bytes, label: str) -> bytes:
    if len(old) != len(new) or data.count(old) != 1:
        raise AssertionError(f"{label} count={data.count(old)}, expected exactly 1")
    return data.replace(old, new)


def duplicate_package(data: bytes, payload: bytes) -> bytes:
    """같은 FormID의 패키지 레코드를 하나 더 넣고 그룹 크기를 맞춘다."""
    start, end = data.index(payload) - 24, data.index(payload) + len(payload)
    group = data.index(b"PACK", data.index(b"GRUP")) - 8
    result = bytearray(data[:end] + data[start:end] + data[end:])
    if data[start : start + 4] != b"PACK" or data[group : group + 4] != b"GRUP":
        raise AssertionError("PACK record or group was not found where expected")
    struct.pack_into("<I", result, group + 4, struct.unpack_from("<I", data, group + 4)[0] + end - start)
    return bytes(result)


def package_mutations(data: bytes) -> dict[str, bytes]:
    """함께하는 도로롱이 길을 찾지 못하거나, 원래 자리로 달려가거나, 적을 보고 자리를 뜨게 만드는 잘못들."""
    detour, stay, sandbox = (
        rebuild.build_subrecord("PKID", struct.pack("<I", formid))
        for formid in (rebuild.DORO_DETOUR_PACKAGE_FORMID, rebuild.DORO_STAY_PACKAGE_FORMID,
                       rebuild.DORO_SANDBOX_PACKAGE_FORMID)
    )
    ours = detour + stay + sandbox
    packages = {"stay": rebuild.build_stay_package_record_data(), "detour": rebuild.build_detour_package_record_data()}
    recruited, dismissed = (rebuild.build_active_condition(value) for value in (True, False))
    variable = [rebuild.build_condition(0x0E, value, rebuild.DETOUR_ACTOR_VALUE) for value in (1.0, 0.0)]
    changes = (
        ("stay", "only while waiting", "CTDA", recruited, rebuild.build_wait_condition(True)),
        ("stay", "after dismissal", "CTDA", recruited, dismissed),
        ("stay", "at the editor location", "PLDT", struct.pack("<III", 12, 0, 0), struct.pack("<III", 3, 0, 0)),
        ("stay", "running from enemies", "PKDT", rebuild.STAY_PACKAGE_DATA,
         struct.pack("<IBBBBHH", 0x1000, 0x12, 0, 0, 0, 0, 0)),
        ("stay", "reacting to its surroundings", "PKDT", rebuild.STAY_PACKAGE_DATA,
         struct.pack("<IBBBBHH", 0x08101000, 0x12, 0, 0, 0, 0xFEFF, 0)),
        ("detour", "after dismissal", "CTDA", recruited, dismissed),
        ("detour", "while waiting", "CTDA", *(rebuild.build_wait_condition(value) for value in (False, True))),
        ("detour", "without being asked", "CTDA", *variable),
        ("detour", "behind someone else", "PTDA", struct.pack("<III", 0, rebuild.PLAYER_REF_FORMID, 0),
         struct.pack("<III", 0, rebuild.DORO_NPC_FORMID, 0)),
        ("detour", "stopping at the shore", "PKDT", rebuild.DETOUR_PACKAGE_DATA,
         struct.pack("<IBBBBHH", 0x08141000, 0x12, 0, 2, 0, 0, 0)),
    )
    return {
        "sandbox package first": replace_once(data, ours, sandbox + detour + stay, "Doro PKID list"),
        "stay package before the detour package": replace_once(data, ours, stay + detour + sandbox, "Doro PKID list"),
        "stay package instead of the sandbox package": replace_once(data, ours, detour + stay + stay, "Doro PKID list"),
        **{f"{name} package twice": duplicate_package(data, payload) for name, payload in packages.items()},
        **{
            f"{name} package {label}": replace_once(
                data, packages[name],
                replace_once(packages[name], *(rebuild.build_subrecord(field, value) for value in (right, wrong)),
                             f"{name} {field}"),
                f"{name} PACK")
            for name, label, field, right, wrong in changes
        },
    }


def main() -> int:
    data = PLUGIN.read_bytes()
    errors = rebuild.validate_required_records(data)
    if errors:
        raise AssertionError("installed ESP validation failed:\n" + "\n".join(errors))

    for label in (b"FACT", b"CONT", b"PACK", b"DLBR"):
        mutated = strip_top_level_group(data, label)
        errors = rebuild.validate_required_records(mutated)
        if not errors:
            raise AssertionError(
                f"validator accepted an ESP with the {label.decode()} GRUP removed"
            )

    for label, mutated in package_mutations(data).items():
        if not rebuild.validate_required_records(mutated):
            raise AssertionError(f"validator accepted an ESP with the {label}")

    corrupted_link = corrupt_recruit_dlbr_link(data)
    errors = rebuild.validate_required_records(corrupted_link)
    if not any("Recruit DLBR SNAM" in error for error in errors):
        raise AssertionError(
            "validator accepted a corrupt Recruit DLBR -> DIAL link"
        )

    print("Doro builder record checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, ValueError, struct.error) as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
