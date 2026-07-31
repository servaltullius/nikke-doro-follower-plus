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


def main() -> int:
    data = PLUGIN.read_bytes()
    errors = rebuild.validate_required_records(data)
    if errors:
        raise AssertionError("installed ESP validation failed:\n" + "\n".join(errors))

    for label in (b"FACT", b"CONT", b"DLBR"):
        mutated = strip_top_level_group(data, label)
        errors = rebuild.validate_required_records(mutated)
        if not errors:
            raise AssertionError(
                f"validator accepted an ESP with the {label.decode()} GRUP removed"
            )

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
