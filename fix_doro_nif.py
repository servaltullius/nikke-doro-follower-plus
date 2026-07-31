#!/usr/bin/env python3
"""
Skyrim SE NIF String Table Editor
Fixes bone name mismatches in Doro Follower head meshes.

Replaces:
  "NPC Head [Head]"  -> "HEAD"
  "NPC Spine2 [Spn2]" -> "Neck"
"""

import struct
import sys
import shutil
from pathlib import Path


def read_sized_string(data: bytes, offset: int) -> tuple[str, int]:
    """Read a 4-byte length-prefixed string from NIF data."""
    length = struct.unpack_from('<I', data, offset)[0]
    offset += 4
    if length == 0:
        return "", offset
    string = data[offset:offset + length].decode('utf-8', errors='replace')
    offset += length
    return string, offset


def read_short_string(data: bytes, offset: int) -> tuple[str, int]:
    """Read a 1-byte length-prefixed string (export info)."""
    length = struct.unpack_from('<B', data, offset)[0]
    offset += 1
    string = data[offset:offset + length].decode('utf-8', errors='replace')
    offset += length
    return string, offset


def parse_nif_header(data: bytes):
    """Parse the NIF SSE header and return string table info."""
    # 1. Find end of header line (terminated by 0x0A)
    header_line_end = data.index(0x0A) + 1
    header_line = data[:header_line_end - 1].decode('utf-8')
    print(f"  Header: {header_line}")
    offset = header_line_end

    # 2. Version (uint32)
    version = struct.unpack_from('<I', data, offset)[0]
    offset += 4
    print(f"  Version: 0x{version:08X}")

    # 3. Endian type (byte)
    endian = struct.unpack_from('<B', data, offset)[0]
    offset += 1

    # 4. User version (uint32)
    user_version = struct.unpack_from('<I', data, offset)[0]
    offset += 4
    print(f"  User Version: {user_version}")

    # 5. Num blocks (uint32)
    num_blocks = struct.unpack_from('<I', data, offset)[0]
    offset += 4
    print(f"  Num Blocks: {num_blocks}")

    # 6. User version 2 (uint32)
    user_version_2 = struct.unpack_from('<I', data, offset)[0]
    offset += 4
    print(f"  User Version 2: {user_version_2}")

    # 7. Export info (3 short strings for BSStream header)
    export_info = []
    for i in range(3):
        s, offset = read_short_string(data, offset)
        export_info.append(s)
    print(f"  Export Info: {export_info}")

    # 8. Num block types (ushort)
    num_block_types = struct.unpack_from('<H', data, offset)[0]
    offset += 2
    print(f"  Num Block Types: {num_block_types}")

    # 9. Block type names (array of sized strings)
    block_type_names = []
    for i in range(num_block_types):
        length = struct.unpack_from('<I', data, offset)[0]
        offset += 4
        name = data[offset:offset + length].decode('utf-8', errors='replace')
        offset += length
        block_type_names.append(name)

    # 10. Block type index (array of ushorts)
    offset += num_blocks * 2  # skip block type indices

    # 11. Block sizes (array of uint32)
    offset += num_blocks * 4  # skip block sizes

    # 12. Num strings (uint32)
    num_strings = struct.unpack_from('<I', data, offset)[0]
    num_strings_offset = offset
    offset += 4
    print(f"  Num Strings: {num_strings}")

    # 13. Max string length (uint32)
    max_string_length = struct.unpack_from('<I', data, offset)[0]
    max_string_length_offset = offset
    offset += 4
    print(f"  Max String Length: {max_string_length}")

    # 14. String table
    string_table_start = offset
    strings = []
    for i in range(num_strings):
        length = struct.unpack_from('<I', data, offset)[0]
        string_offset = offset
        offset += 4
        if length > 0:
            s = data[offset:offset + length].decode('utf-8', errors='replace')
            offset += length
        else:
            s = ""
        strings.append({
            'index': i,
            'value': s,
            'offset': string_offset,  # offset of the length field
            'length': length
        })

    string_table_end = offset

    # 15. Num groups (uint32)
    num_groups = struct.unpack_from('<I', data, offset)[0]
    offset += 4

    header_end = offset  # start of block data

    print(f"  String Table: [{string_table_start} - {string_table_end}]")
    print(f"  Header End (Block Data Start): {header_end}")
    print(f"  Strings:")
    for s in strings:
        print(f"    [{s['index']}] \"{s['value']}\"")

    return {
        'strings': strings,
        'string_table_start': string_table_start,
        'string_table_end': string_table_end,
        'max_string_length_offset': max_string_length_offset,
        'header_end': header_end,
        'data_before_string_table': data[:string_table_start],
        'data_after_string_table': data[string_table_end:],
        'num_strings': num_strings,
    }


def rebuild_string_table(header_info: dict, replacements: dict[str, str]) -> bytes:
    """Rebuild the NIF file with modified string table."""
    strings = header_info['strings']

    # Apply replacements
    new_strings = []
    max_len = 0
    for s in strings:
        new_value = replacements.get(s['value'], s['value'])
        if new_value != s['value']:
            print(f"  Replacing [{s['index']}]: \"{s['value']}\" -> \"{new_value}\"")
        new_strings.append(new_value)
        encoded_len = len(new_value.encode('utf-8'))
        if encoded_len > max_len:
            max_len = encoded_len

    # Build new string table bytes
    table_bytes = bytearray()
    for s in new_strings:
        encoded = s.encode('utf-8')
        table_bytes += struct.pack('<I', len(encoded))
        table_bytes += encoded

    # Update max string length in the pre-table data
    pre_table = bytearray(header_info['data_before_string_table'])
    struct.pack_into('<I', pre_table, header_info['max_string_length_offset'], max_len)

    # Reconstruct: pre_table + new_string_table + post_table
    result = bytes(pre_table) + bytes(table_bytes) + header_info['data_after_string_table']
    return result


def fix_nif_file(input_path: str, output_path: str, replacements: dict[str, str]):
    """Fix bone names in a NIF file."""
    print(f"\nProcessing: {input_path}")

    with open(input_path, 'rb') as f:
        data = f.read()

    # Parse header
    header_info = parse_nif_header(data)

    # Check if any replacements are needed
    existing_names = {s['value'] for s in header_info['strings']}
    needed_replacements = {k: v for k, v in replacements.items() if k in existing_names}

    if not needed_replacements:
        print("  No replacements needed for this file.")
        return False

    # Rebuild with replacements
    new_data = rebuild_string_table(header_info, needed_replacements)

    # Write output
    with open(output_path, 'wb') as f:
        f.write(new_data)

    print(f"  Written to: {output_path}")
    print(f"  Original size: {len(data)} bytes")
    print(f"  New size: {len(new_data)} bytes")
    return True


def main():
    repo_root = Path(__file__).resolve().parent
    mod_dir = repo_root / "[NoDelete] [001-020]Nikke Doro Follower Plus"
    meshes_dir = mod_dir / "Meshes" / "SB_Doro"

    # Bone name replacements:
    # "NPC Head [Head]" -> "HEAD" (skeever skeleton bone name)
    # "NPC Spine2 [Spn2]" -> "Neck" (closest skeever equivalent)
    replacements = {
        "NPC Head [Head]": "HEAD",
        "NPC Spine2 [Spn2]": "Neck",
    }

    files_to_fix = [
        meshes_dir / "DoroHead.nif",
        meshes_dir / "Doro_HeadACC.nif",
    ]

    print("=" * 60)
    print("Doro Follower NIF Bone Name Fixer")
    print("=" * 60)
    print(f"\nReplacements:")
    for old, new in replacements.items():
        print(f"  \"{old}\" -> \"{new}\"")

    for nif_path in files_to_fix:
        if not nif_path.exists():
            print(f"\nERROR: File not found: {nif_path}")
            continue

        # Create backup
        backup_path = nif_path.with_suffix('.nif.bak')
        if not backup_path.exists():
            shutil.copy2(nif_path, backup_path)
            print(f"\n  Backup created: {backup_path}")

        # Fix the file (write back to original path)
        fix_nif_file(str(nif_path), str(nif_path), replacements)

    print("\n" + "=" * 60)
    print("Done! Backup files (.nif.bak) have been created.")
    print("=" * 60)


if __name__ == "__main__":
    main()
