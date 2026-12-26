#!/usr/bin/env python3
"""
Doro Follower ESP Rebuild Script
Starts from the original backup and applies all modifications:
1. Add VMAD (DoroFollowerController + DoroAutoTeleport + DoroHealer + DoroStorageKeeper) to NPC_ 0x01000800
2. Set AIDT Aggression=0, Confidence=0, Assistance=0 for a passive healer
3. Set ACBS Invulnerable flag — immune to all damage
4. Remove Doro-specific INFOs from vanilla DialogueFollower topics
5. Add Doro-only recruit / wait / resume / dismiss / stash / actor inventory dialogue branches
6. Add hidden storage CONT 0x01000D87 and custom state FACT records
7. Add heal-pose / tired / tireless state FACT records and the rest-toggle dialogue branches
8. Point the loop SNDR at the _LP wavs and set its static attenuation to 70% volume
9. Add PACKs 0x01000DA9 (find a way around an obstacle to the player) and 0x01000DA8 (stay in place) ahead of
   the NPC's sandbox package. Both run only while Doro is with the player
"""

import os
import struct
import sys
import tempfile
import zlib
from collections import Counter
from pathlib import Path

DORO_NPC_FORMID = 0x01000800
DORO_STORAGE_CONT_FORMID = 0x01000D87
DORO_ACTOR_INV_BRANCH_FORMID = 0x01000D88
DORO_ACTOR_INV_DIAL_FORMID = 0x01000D89
DORO_ACTOR_INV_INFO_FORMID = 0x01000D8A
DORO_REHIRE_BRANCH_FORMID = 0x01000D8B
DORO_REHIRE_DIAL_FORMID = 0x01000D8C
DORO_REHIRE_INFO_FORMID = 0x01000D8D
DORO_ACTIVE_FACTION_FORMID = 0x01000D8E
DORO_WAIT_FACTION_FORMID = 0x01000D8F
DORO_USE_ITEM_BRANCH_FORMID = 0x01000D90
DORO_USE_ITEM_DIAL_FORMID = 0x01000D91
DORO_USE_ITEM_INFO_FORMID = 0x01000D92
DORO_WAIT_BRANCH_FORMID = 0x01000D93
DORO_WAIT_DIAL_FORMID = 0x01000D94
DORO_WAIT_INFO_FORMID = 0x01000D95
DORO_RESUME_BRANCH_FORMID = 0x01000D96
DORO_RESUME_DIAL_FORMID = 0x01000D97
DORO_RESUME_INFO_FORMID = 0x01000D98
DORO_DISMISS_BRANCH_FORMID = 0x01000D99
DORO_DISMISS_DIAL_FORMID = 0x01000D9A
DORO_DISMISS_INFO_FORMID = 0x01000D9B
DORO_STORAGE_BRANCH_FORMID = 0x01000D9C
DORO_STORAGE_DIAL_FORMID = 0x01000D9D
DORO_STORAGE_INFO_FORMID = 0x01000D9E
DORO_CHEER_FACTION_FORMID = 0x01000D9F
DORO_TIRED_FACTION_FORMID = 0x01000DA0
DORO_TIRELESS_FACTION_FORMID = 0x01000DA1
DORO_TIRELESS_BRANCH_FORMID = 0x01000DA2
DORO_TIRELESS_DIAL_FORMID = 0x01000DA3
DORO_TIRELESS_INFO_FORMID = 0x01000DA4
DORO_REST_BRANCH_FORMID = 0x01000DA5
DORO_REST_DIAL_FORMID = 0x01000DA6
DORO_REST_INFO_FORMID = 0x01000DA7
DORO_STAY_PACKAGE_FORMID = 0x01000DA8
DORO_DETOUR_PACKAGE_FORMID = 0x01000DA9
DORO_SANDBOX_PACKAGE_FORMID = 0x0001B217  # Skyrim.esm; the package Doro had before the two above
TRAVEL_PACKAGE_TEMPLATE_FORMID = 0x00016FAA  # Skyrim.esm Travel
FOLLOW_PACKAGE_TEMPLATE_FORMID = 0x00019B2C  # Skyrim.esm Follow
PLAYER_REF_FORMID = 0x00000014
DETOUR_ACTOR_VALUE = 72  # Variable05, set by DoroAutoTeleport.TakeDetour
# NoCombatAlert, IgnoreCombat and the bit vanilla sets on every package; type Package; no
# interrupt override; walk; no interrupts.
STAY_PACKAGE_DATA = struct.pack('<IBBBBHH', 0x08101000, 0x12, 0, 0, 0, 0, 0)
# The same with AllowSwimming and PreferredSpeed; run.
DETOUR_PACKAGE_DATA = struct.pack('<IBBBBHH', 0x08143000, 0x12, 0, 2, 0, 0, 0)
# Doro comes this close, and starts moving again beyond the second distance. Both are below the 120 units at which
# DoroAutoTeleport counts Doro as arrived; otherwise Doro could stop short and be teleported.
DETOUR_PACKAGE_RADII = (64.0, 96.0)
DORO_LOOP_SNDR_FORMID = 0x01000D83
# The loop is played by the engine through Doro's inherited audio template
# (NPC_ CSCR -> AudioTemplateDORO CSDT 7 -> SNDR), exactly like vanilla
# AudioTemplateSkeever/NPCSkeeverBreatheLP. Scripts must not Play it as well.
DORO_AUDIO_TEMPLATE_FORMID = 0x01000D85
CREATURE_SOUND_LOOP_TYPE = 7
CURRENT_FOLLOWER_FACTION_FORMID = 0x0005C84E
FOLLOWER_QUEST_FORMID = 0x000750BA
DRINK_SOUND_FORMID = 0x000B6435  # Skyrim.esm ITMPotionUse
DORO_QUEST_FORMID = 0x01000810
DORO_RACE_FORMID = 0x01000004
ORIG_LOOP_PATH_1 = b'Data\\Sound\\FX\\DORO_Voice01.wav\x00'
ORIG_LOOP_PATH_2 = b'Data\\Sound\\FX\\DORO_Voice02.wav\x00'
NEW_LOOP_PATH_1 = b'Data\\Sound\\FX\\DORO_V001_LP.wav\x00'
NEW_LOOP_PATH_2 = b'Data\\Sound\\FX\\DORO_V002_LP.wav\x00'
ORIG_LOOP_BNAM = b'BNAM\x06\x00\x00\x08\x80\x00\x0e\x08'
# Static attenuation is stored in 1/100 dB; 20*log10(0.70) = -3.10 dB.
LOOP_STATIC_ATTENUATION_CDB = 310
NEW_LOOP_BNAM = b'BNAM\x06\x00\x00\x08\x80\x00' + struct.pack('<H', LOOP_STATIC_ATTENUATION_CDB)

FOLLOW_TOPIC_FORMID = 0x00075083
WAIT_TOPIC_FORMID = 0x00075084
DISMISS_TOPIC_FORMID = 0x0005C80C

CRVA_DATA = bytes.fromhex('0101000000000000000000000000000000000000')
VENV_DATA = bytes(12)


def build_subrecord(sig: str, data: bytes) -> bytes:
    """Build a subrecord: 4-byte sig + uint16 size + data."""
    return sig.encode('ascii') + struct.pack('<H', len(data)) + data


def patch_loop_sound_paths(data: bytes) -> bytes:
    """Patch loop sound descriptor paths in-place to filenames ending with _LP."""
    result = data.replace(ORIG_LOOP_PATH_1, NEW_LOOP_PATH_1)
    result = result.replace(ORIG_LOOP_PATH_2, NEW_LOOP_PATH_2)
    return result


def patch_loop_sound_attenuation(data: bytes) -> bytes:
    """Set loop sound static attenuation from 20.62 dB to 3.10 dB (70% volume)."""
    return data.replace(ORIG_LOOP_BNAM, NEW_LOOP_BNAM)


def scan_plugin(data: bytes) -> dict:
    """Walk everything after TES4 and collect header statistics.

    Returns record count, GRUP count and the highest object ID owned by this
    plugin (mod index 0x01). Raises ValueError on any size inconsistency, so a
    malformed assembly can never silently produce a plausible-looking header.
    """
    stats = {
        'records': 0,
        'groups': 0,
        'max_object_id': 0,
        'record_entries': [],
    }

    def walk(buf: bytes, base: int) -> None:
        offset = 0
        while offset < len(buf):
            if offset + 24 > len(buf):
                raise ValueError(f"헤더가 잘렸습니다 @ {base + offset}")
            sig = buf[offset:offset+4]
            size = struct.unpack_from('<I', buf, offset+4)[0]
            if sig == b'GRUP':
                if size < 24 or offset + size > len(buf):
                    raise ValueError(f"GRUP 크기 이상: {size} @ {base + offset}")
                stats['groups'] += 1
                walk(buf[offset+24:offset+size], base + offset + 24)
                offset += size
            else:
                if offset + 24 + size > len(buf):
                    raise ValueError(f"레코드 크기 이상: {sig!r} size={size} @ {base + offset}")
                formid = struct.unpack_from('<I', buf, offset+12)[0]
                payload = buf[offset+24:offset+24+size]
                stats['record_entries'].append(
                    (sig, formid, payload, base + offset)
                )
                if (formid & 0xFF000000) == 0x01000000:
                    stats['max_object_id'] = max(stats['max_object_id'], formid & 0x00FFFFFF)
                stats['records'] += 1
                offset += 24 + size

    tes4_size = struct.unpack_from('<I', data, 4)[0]
    walk(data[24+tes4_size:], 24 + tes4_size)
    return stats


def parse_subrecords_strict(payload: bytes) -> list[tuple[bytes, bytes]]:
    """Parse ordinary 16-bit-size subrecords and reject truncated/trailing data."""
    subrecords = []
    offset = 0
    while offset < len(payload):
        if offset + 6 > len(payload):
            raise ValueError(f"subrecord header is truncated @ {offset}")
        signature = payload[offset:offset+4]
        size = struct.unpack_from('<H', payload, offset+4)[0]
        end = offset + 6 + size
        if end > len(payload):
            raise ValueError(
                f"subrecord {signature!r} extends past record payload @ {offset}"
            )
        subrecords.append((signature, payload[offset+6:end]))
        offset = end
    return subrecords


def single_u32_subrecord(payload: bytes, signature: bytes) -> int:
    values = [
        value
        for sub_signature, value in parse_subrecords_strict(payload)
        if sub_signature == signature
    ]
    if len(values) != 1:
        raise ValueError(
            f"{signature.decode('ascii', errors='replace')} count={len(values)}, "
            "expected exactly 1"
        )
    if len(values[0]) != 4:
        raise ValueError(
            f"{signature.decode('ascii', errors='replace')} size={len(values[0])}, "
            "expected 4"
        )
    return struct.unpack('<I', values[0])[0]


def record_payload(data: bytes, offset: int, payload: bytes) -> bytes:
    """Return a record's subrecord bytes, inflating zlib-compressed records."""
    flags = struct.unpack_from('<I', data, offset + 8)[0]
    if not flags & 0x00040000:
        return payload
    expected_size = struct.unpack_from('<I', payload, 0)[0]
    inflated = zlib.decompress(payload[4:])
    if len(inflated) != expected_size:
        raise ValueError(f"decompressed size {len(inflated)} != {expected_size}")
    return inflated


def validate_loop_sound_source(data: bytes, entries: list) -> list[str]:
    """The loop must have exactly one source: Doro's inherited audio template."""
    errors = []
    payloads = {}
    for signature, formid, payload, offset in entries:
        if formid in (DORO_NPC_FORMID, DORO_AUDIO_TEMPLATE_FORMID, DORO_LOOP_SNDR_FORMID):
            try:
                payloads[(signature, formid)] = parse_subrecords_strict(
                    record_payload(data, offset, payload)
                )
            except (ValueError, struct.error, zlib.error) as exc:
                errors.append(f"{signature.decode()} 0x{formid:08X} is malformed: {exc}")
        if signature == b'SOUN':
            errors.append(
                f"SOUN 0x{formid:08X} exists; a scripted copy of the loop would play twice"
            )

    npc = payloads.get((b'NPC_', DORO_NPC_FORMID))
    template = payloads.get((b'NPC_', DORO_AUDIO_TEMPLATE_FORMID))
    sndr = payloads.get((b'SNDR', DORO_LOOP_SNDR_FORMID))
    if npc is None or template is None or sndr is None:
        return errors + ["Doro NPC / AudioTemplateDORO / loop SNDR record is missing"]

    cscr = [value for signature, value in npc if signature == b'CSCR']
    if cscr != [struct.pack('<I', DORO_AUDIO_TEMPLATE_FORMID)]:
        errors.append(
            f"Doro NPC CSCR={[value.hex() for value in cscr]}, "
            f"expected AudioTemplateDORO 0x{DORO_AUDIO_TEMPLATE_FORMID:08X}"
        )

    loop_types = []
    current_type = None
    for signature, value in template:
        if signature == b'CSDT':
            current_type = struct.unpack('<I', value)[0]
        elif signature == b'CSDI' and struct.unpack('<I', value)[0] == DORO_LOOP_SNDR_FORMID:
            loop_types.append(current_type)
    if loop_types != [CREATURE_SOUND_LOOP_TYPE]:
        errors.append(
            f"AudioTemplateDORO plays the loop SNDR as CSDT {loop_types}, "
            f"expected exactly [{CREATURE_SOUND_LOOP_TYPE}]"
        )

    bnam = [value for signature, value in sndr if signature == b'BNAM']
    if len(bnam) != 1 or len(bnam[0]) != 6:
        errors.append(f"loop SNDR BNAM count/size is invalid: {[len(v) for v in bnam]}")
    else:
        attenuation = struct.unpack_from('<H', bnam[0], 4)[0]
        if attenuation != LOOP_STATIC_ATTENUATION_CDB:
            errors.append(
                f"loop SNDR static attenuation={attenuation / 100:.2f} dB, "
                f"expected {LOOP_STATIC_ATTENUATION_CDB / 100:.2f} dB"
            )
    return errors


def validate_packages(entries: list) -> list[str]:
    """Check that a recruited Doro detours or stays instead of running the sandbox package."""
    packs = [(formid, payload) for signature, formid, payload, _ in entries if signature == b'PACK']
    expected = {
        DORO_DETOUR_PACKAGE_FORMID: build_detour_package_record_data(),
        DORO_STAY_PACKAGE_FORMID: build_stay_package_record_data(),
    }
    if sorted(formid for formid, _ in packs) != sorted(expected):
        return [f"PACK records={[f'0x{formid:08X}' for formid, _ in packs]}, expected the detour and stay packages"]
    errors = [
        f"PACK 0x{formid:08X} is not the package this script builds"
        for formid, payload in packs if payload != expected[formid]
    ]

    npc = [payload for signature, formid, payload, _ in entries if signature == b'NPC_' and formid == DORO_NPC_FORMID]
    if len(npc) != 1:
        return errors + [f"Doro NPC count={len(npc)}, expected exactly 1"]
    packages = [
        struct.unpack('<I', payload)[0]
        for signature, payload in parse_subrecords_strict(npc[0]) if signature == b'PKID'
    ]
    if packages != [*expected, DORO_SANDBOX_PACKAGE_FORMID]:
        errors.append(
            f"Doro packages={[f'0x{formid:08X}' for formid in packages]}, "
            "expected the detour package, the stay package and the sandbox package in this order"
        )
    return errors


def validate_required_records(data: bytes) -> list[str]:
    """Validate actual custom record headers and reciprocal dialogue links."""
    try:
        stats = scan_plugin(data)
    except (ValueError, struct.error) as exc:
        return [f"plugin structure validation failed: {exc}"]

    entries = stats['record_entries']
    type_counts = Counter(signature for signature, _, _, _ in entries)
    formid_counts = Counter(formid for _, formid, _, _ in entries)
    by_key = {}
    for signature, formid, payload, offset in entries:
        by_key.setdefault((signature, formid), []).append((payload, offset))

    errors = []

    def exactly_one(signature: bytes, formid: int, label: str):
        matches = by_key.get((signature, formid), [])
        if len(matches) != 1:
            errors.append(
                f"{label}: {signature.decode()} 0x{formid:08X} count={len(matches)}, "
                "expected exactly 1"
            )
            return None
        if formid_counts[formid] != 1:
            errors.append(
                f"{label}: formID 0x{formid:08X} appears in "
                f"{formid_counts[formid]} record headers, expected exactly 1"
            )
        return matches[0][0]

    expected_factions = (
        (DORO_ACTIVE_FACTION_FORMID, 'DoroActiveFaction'),
        (DORO_WAIT_FACTION_FORMID, 'DoroWaitFaction'),
        (DORO_CHEER_FACTION_FORMID, 'DoroCheerFaction'),
        (DORO_TIRED_FACTION_FORMID, 'DoroTiredFaction'),
        (DORO_TIRELESS_FACTION_FORMID, 'DoroTirelessFaction'),
    )
    if type_counts[b'FACT'] != len(expected_factions):
        errors.append(
            f"FACT record count={type_counts[b'FACT']}, "
            f"expected exactly {len(expected_factions)}"
        )
    for formid, label in expected_factions:
        exactly_one(b'FACT', formid, label)

    if type_counts[b'CONT'] != 1:
        errors.append(
            f"CONT record count={type_counts[b'CONT']}, expected exactly 1"
        )
    exactly_one(b'CONT', DORO_STORAGE_CONT_FORMID, 'DoroHiddenStorage')

    errors.extend(validate_loop_sound_source(data, entries))
    errors.extend(validate_packages(entries))

    dialogue_links = (
        (DORO_REHIRE_BRANCH_FORMID, DORO_REHIRE_DIAL_FORMID, 'Recruit'),
        (DORO_WAIT_BRANCH_FORMID, DORO_WAIT_DIAL_FORMID, 'Wait'),
        (DORO_RESUME_BRANCH_FORMID, DORO_RESUME_DIAL_FORMID, 'Resume'),
        (DORO_STORAGE_BRANCH_FORMID, DORO_STORAGE_DIAL_FORMID, 'Storage'),
        (
            DORO_ACTOR_INV_BRANCH_FORMID,
            DORO_ACTOR_INV_DIAL_FORMID,
            'ActorInventory',
        ),
        (DORO_TIRELESS_BRANCH_FORMID, DORO_TIRELESS_DIAL_FORMID, 'Tireless'),
        (DORO_REST_BRANCH_FORMID, DORO_REST_DIAL_FORMID, 'Rest'),
        (DORO_DISMISS_BRANCH_FORMID, DORO_DISMISS_DIAL_FORMID, 'Dismiss'),
    )
    if type_counts[b'DLBR'] != len(dialogue_links):
        errors.append(
            f"DLBR record count={type_counts[b'DLBR']}, "
            f"expected exactly {len(dialogue_links)}"
        )

    for branch_formid, dial_formid, label in dialogue_links:
        branch_payload = exactly_one(b'DLBR', branch_formid, f'{label} branch')
        dial_payload = exactly_one(b'DIAL', dial_formid, f'{label} topic')

        if branch_payload is not None:
            try:
                actual_dial = single_u32_subrecord(branch_payload, b'SNAM')
                if actual_dial != dial_formid:
                    errors.append(
                        f"{label} DLBR SNAM=0x{actual_dial:08X}, "
                        f"expected DIAL 0x{dial_formid:08X}"
                    )
            except (ValueError, struct.error) as exc:
                errors.append(f"{label} DLBR is malformed: {exc}")

        if dial_payload is not None:
            try:
                actual_branch = single_u32_subrecord(dial_payload, b'BNAM')
                if actual_branch != branch_formid:
                    errors.append(
                        f"{label} DIAL BNAM=0x{actual_branch:08X}, "
                        f"expected DLBR 0x{branch_formid:08X}"
                    )
            except (ValueError, struct.error) as exc:
                errors.append(f"{label} DIAL is malformed: {exc}")

    return errors


def patch_tes4_header(data: bytes) -> bytes:
    """Rewrite HEDR numRecords / nextObjectID to match the assembled plugin.

    numRecords counts records + GRUPs excluding TES4 itself; this convention was
    confirmed against 25 shipped plugins. Both fields are fixed-width, so the
    patch never changes any record or group size.
    """
    stats = scan_plugin(data)
    new_num_records = stats['records'] + stats['groups']
    new_next_object_id = stats['max_object_id'] + 1

    tes4_size = struct.unpack_from('<I', data, 4)[0]
    record = bytearray(data[24:24+tes4_size])
    offset = 0
    patched = False
    while offset + 6 <= len(record):
        sig = record[offset:offset+4]
        sub_size = struct.unpack_from('<H', record, offset+4)[0]
        if sig == b'HEDR':
            if sub_size < 12:
                raise ValueError(f"HEDR 크기가 너무 작습니다: {sub_size}")
            payload = offset + 6
            old_num_records = struct.unpack_from('<I', record, payload+4)[0]
            old_next_object_id = struct.unpack_from('<I', record, payload+8)[0]
            struct.pack_into('<I', record, payload+4, new_num_records)
            struct.pack_into('<I', record, payload+8, new_next_object_id)
            print(f"  HEDR numRecords: {old_num_records} -> {new_num_records} "
                  f"(레코드 {stats['records']} + GRUP {stats['groups']})")
            print(f"  HEDR nextObjectID: 0x{old_next_object_id:X} -> 0x{new_next_object_id:X} "
                  f"(사용된 최대 object ID 0x{stats['max_object_id']:X})")
            if old_next_object_id <= stats['max_object_id']:
                print("    (기존 값이 사용 중인 ID보다 작아 CK에서 FormID 충돌 위험이 있었습니다)")
            patched = True
            break
        offset += 6 + sub_size

    if not patched:
        raise ValueError("TES4에서 HEDR 서브레코드를 찾지 못했습니다")

    return data[:24] + bytes(record) + data[24+tes4_size:]


def build_object_property(prop_name: str, formid: int) -> bytes:
    """Build an object property for VMAD."""
    prop = b''
    pname = prop_name.encode('ascii')
    prop += struct.pack('<H', len(pname)) + pname
    prop += struct.pack('<B', 1)   # type = Object
    prop += struct.pack('<B', 1)   # status = edited
    prop += struct.pack('<H', 0)   # unused
    prop += struct.pack('<h', -1)  # alias = -1
    prop += struct.pack('<I', formid)
    return prop


def parse_object_vmad(vmad: bytes) -> tuple[int, int, dict]:
    """Parse the object-only VMAD layout used by the Doro NPC record.

    Returns ``(version, object_format, scripts)``. Every property must use the
    object layout emitted by :func:`build_object_property`; malformed, duplicate,
    or trailing data is rejected so a plausible script count cannot hide a bad
    binding.
    """
    if len(vmad) < 6:
        raise ValueError("VMAD header is truncated")

    version, object_format, script_count = struct.unpack_from('<HHH', vmad, 0)
    offset = 6
    scripts = {}

    def read_string() -> str:
        nonlocal offset
        if offset + 2 > len(vmad):
            raise ValueError("VMAD string length is truncated")
        size = struct.unpack_from('<H', vmad, offset)[0]
        offset += 2
        if offset + size > len(vmad):
            raise ValueError("VMAD string data is truncated")
        value = vmad[offset:offset + size].decode('ascii')
        offset += size
        return value

    for _ in range(script_count):
        script_name = read_string()
        if script_name in scripts:
            raise ValueError(f"duplicate VMAD script: {script_name}")
        if offset + 3 > len(vmad):
            raise ValueError(f"VMAD script header is truncated: {script_name}")
        script_status = vmad[offset]
        property_count = struct.unpack_from('<H', vmad, offset + 1)[0]
        offset += 3

        properties = {}
        for _ in range(property_count):
            property_name = read_string()
            if property_name in properties:
                raise ValueError(
                    f"duplicate VMAD property: {script_name}.{property_name}"
                )
            if offset + 10 > len(vmad):
                raise ValueError(
                    f"VMAD property is truncated: {script_name}.{property_name}"
                )
            property_type, property_status = struct.unpack_from('<BB', vmad, offset)
            unused, alias, formid = struct.unpack_from('<HhI', vmad, offset + 2)
            offset += 10
            if property_type != 1:
                raise ValueError(
                    f"unsupported VMAD property type {property_type}: "
                    f"{script_name}.{property_name}"
                )
            properties[property_name] = {
                'type': property_type,
                'status': property_status,
                'unused': unused,
                'alias': alias,
                'formid': formid,
            }

        scripts[script_name] = {
            'status': script_status,
            'properties': properties,
        }

    if offset != len(vmad):
        raise ValueError(f"VMAD has {len(vmad) - offset} trailing bytes")

    return version, object_format, scripts


def build_vmad_npc() -> bytes:
    """Build VMAD for DoroFollowerController + helper scripts on NPC_ record."""
    vmad = b''
    vmad += struct.pack('<H', 5)   # version
    vmad += struct.pack('<H', 2)   # objFormat
    vmad += struct.pack('<H', 4)   # scriptCount = 4

    # Script 1: "DoroFollowerController"
    name1 = b'DoroFollowerController'
    vmad += struct.pack('<H', len(name1)) + name1
    vmad += struct.pack('<B', 0)   # status
    vmad += struct.pack('<H', 4)   # propertyCount = 4
    vmad += build_object_property('DoroActiveFaction', DORO_ACTIVE_FACTION_FORMID)
    vmad += build_object_property('DoroWaitFaction', DORO_WAIT_FACTION_FORMID)
    vmad += build_object_property('CurrentFollowerFaction', CURRENT_FOLLOWER_FACTION_FORMID)
    vmad += build_object_property('DialogueFollower', FOLLOWER_QUEST_FORMID)

    # Script 2: "DoroAutoTeleport"
    name2 = b'DoroAutoTeleport'
    vmad += struct.pack('<H', len(name2)) + name2
    vmad += struct.pack('<B', 0)   # status
    vmad += struct.pack('<H', 2)   # propertyCount = 2
    vmad += build_object_property('DoroActiveFaction', DORO_ACTIVE_FACTION_FORMID)
    vmad += build_object_property('DoroWaitFaction', DORO_WAIT_FACTION_FORMID)

    # Script 3: "DoroHealer"
    name3 = b'DoroHealer'
    vmad += struct.pack('<H', len(name3)) + name3
    vmad += struct.pack('<B', 0)   # status
    vmad += struct.pack('<H', 6)   # propertyCount = 6
    vmad += build_object_property('DoroActiveFaction', DORO_ACTIVE_FACTION_FORMID)
    vmad += build_object_property('DoroWaitFaction', DORO_WAIT_FACTION_FORMID)
    vmad += build_object_property('DoroCheerFaction', DORO_CHEER_FACTION_FORMID)
    vmad += build_object_property('DoroTiredFaction', DORO_TIRED_FACTION_FORMID)
    vmad += build_object_property('DoroTirelessFaction', DORO_TIRELESS_FACTION_FORMID)
    vmad += build_object_property('DrinkSound', DRINK_SOUND_FORMID)

    # Script 4: "DoroStorageKeeper"
    name4 = b'DoroStorageKeeper'
    vmad += struct.pack('<H', len(name4)) + name4
    vmad += struct.pack('<B', 0)   # status
    vmad += struct.pack('<H', 1)   # propertyCount = 1
    vmad += build_object_property('StorageContainerBase', DORO_STORAGE_CONT_FORMID)

    return vmad


def build_vmad_info(script_name: str, fragment_name: str = 'Fragment_0',
                    object_properties: list[tuple[str, int]] | None = None) -> bytes:
    """Build VMAD for a TopicInfo fragment script."""
    vmad = b''
    vmad += struct.pack('<H', 5)   # version
    vmad += struct.pack('<H', 2)   # objFormat
    vmad += struct.pack('<H', 1)   # scriptCount (script in array + fragment)

    # Script in array (no properties, just present in script list)
    name = script_name.encode('ascii')
    vmad += struct.pack('<H', len(name)) + name
    vmad += struct.pack('<B', 0)   # status
    properties = object_properties or []
    vmad += struct.pack('<H', len(properties))
    for prop_name, formid in properties:
        vmad += build_object_property(prop_name, formid)

    # Fragment section (TopicInfo format, matches existing mod pattern)
    # Ref: UESP VMAD_Field - TopicInfo fragments
    vmad += struct.pack('<B', 2)   # extra_bind_data_version (always 2)
    vmad += struct.pack('<B', 2)   # fragment_flags (0x02 = has OnEnd fragment)

    # Base script filename
    fname = script_name.encode('ascii')
    vmad += struct.pack('<H', len(fname)) + fname

    # OnEnd fragment (per-fragment unknown byte + script + function name)
    vmad += struct.pack('<B', 1)   # per-fragment unknown (1 for End)
    sname = script_name.encode('ascii')
    vmad += struct.pack('<H', len(sname)) + sname
    fragname = fragment_name.encode('ascii')
    vmad += struct.pack('<H', len(fragname)) + fragname

    return vmad


def build_condition(function_id: int, comparison_value: float, param1: int) -> bytes:
    """Build a CTDA payload."""
    return (
        struct.pack('<I', 0)
        + struct.pack('<f', comparison_value)
        + struct.pack('<I', function_id)
        + struct.pack('<I', param1)
        + bytes(12)
        + bytes.fromhex('ffffffff')
    )


def build_topic_info(script_name: str, prompt_text: str, conditions: list[bytes],
                     fragment_name: str = 'Fragment_0',
                     object_properties: list[tuple[str, int]] | None = None,
                     previous_info_formid: int = 0,
                     response_text: str | None = None) -> bytes:
    """Build a generic TopicInfo record body."""
    data = b''
    vmad = build_vmad_info(script_name, fragment_name=fragment_name, object_properties=object_properties)
    data += build_subrecord('VMAD', vmad)
    data += build_subrecord('ENAM', struct.pack('<I', 0x00000001))
    data += build_subrecord('PNAM', struct.pack('<I', previous_info_formid))
    data += build_subrecord('CNAM', struct.pack('<B', 0))
    trdt = bytes.fromhex('05000000 19000000 00000000 01000000 00000000 01000000')
    data += build_subrecord('TRDT', trdt)
    response = (response_text or prompt_text).encode('utf-8') + b'\x00'
    prompt = prompt_text.encode('utf-8') + b'\x00'
    data += build_subrecord('NAM1', response)
    data += build_subrecord('NAM2', b'\x00')
    data += build_subrecord('NAM3', b'\x00')
    for condition in conditions:
        data += build_subrecord('CTDA', condition)
    data += build_subrecord('RNAM', prompt)
    return data


def build_get_is_doro_condition() -> bytes:
    return build_condition(0x48, 1.0, DORO_NPC_FORMID)


def build_active_condition(is_active: bool) -> bytes:
    return build_condition(0x47, 1.0 if is_active else 0.0, DORO_ACTIVE_FACTION_FORMID)


def build_wait_condition(is_waiting: bool) -> bytes:
    return build_condition(0x47, 1.0 if is_waiting else 0.0, DORO_WAIT_FACTION_FORMID)


def build_tireless_condition(is_tireless: bool) -> bytes:
    return build_condition(0x47, 1.0 if is_tireless else 0.0, DORO_TIRELESS_FACTION_FORMID)


def build_storage_container_record() -> bytes:
    """Build CONT record data for Doro's hidden storage."""
    data = b''
    data += build_subrecord('EDID', b'DoroHiddenStorage\x00')
    data += build_subrecord('OBND', struct.pack('<6h', 0, 0, 0, 0, 0, 0))
    data += build_subrecord('FULL', '도로롱 보관함'.encode('utf-8') + b'\x00')
    data += build_subrecord('COCT', struct.pack('<I', 0))
    data += build_subrecord('DATA', struct.pack('<Bf', 0, 0.0))
    return data


def build_storage_cont_grup() -> bytes:
    """Build top-level CONT GRUP with Doro hidden storage container."""
    cont_data = build_storage_container_record()
    cont_record = build_record_header(
        'CONT', len(cont_data), 0, DORO_STORAGE_CONT_FORMID, internal_ver=44
    ) + cont_data
    return build_grup_header(24 + len(cont_record), b'CONT', 0) + cont_record


def build_faction_record_data(edid: str, full_text: str = '') -> bytes:
    data = b''
    data += build_subrecord('EDID', edid.encode('ascii') + b'\x00')
    if full_text:
        data += build_subrecord('FULL', full_text.encode('utf-8') + b'\x00')
    data += build_subrecord('DATA', struct.pack('<I', 0))
    data += build_subrecord('CRVA', CRVA_DATA)
    data += build_subrecord('VENV', VENV_DATA)
    return data


def build_fact_grup() -> bytes:
    records = []
    for formid, edid, full_text in [
        (DORO_ACTIVE_FACTION_FORMID, 'DoroActiveFaction', '도로롱 동행 상태'),
        (DORO_WAIT_FACTION_FORMID, 'DoroWaitFaction', '도로롱 대기 상태'),
        (DORO_CHEER_FACTION_FORMID, 'DoroCheerFaction', '도로롱 치유 포즈'),
        (DORO_TIRED_FACTION_FORMID, 'DoroTiredFaction', '도로롱 지친 상태'),
        (DORO_TIRELESS_FACTION_FORMID, 'DoroTirelessFaction', '도로롱 쉬지 않기'),
    ]:
        record_data = build_faction_record_data(edid, full_text)
        record = build_record_header('FACT', len(record_data), 0, formid, internal_ver=44) + record_data
        records.append(record)
    content = b''.join(records)
    return build_grup_header(24 + len(content), b'FACT', 0) + content


def build_package_record_data(edid: bytes, pkdt: bytes, conditions: tuple, template: int,
                              template_version: int, inputs: list, xnam: int) -> bytes:
    """Build PACK data that fills in a Skyrim.esm package template.

    `inputs` holds (index, type name, value signature, value) in the template's order.
    """
    event = (
        build_subrecord('INAM', struct.pack('<I', 0))
        + build_subrecord('PDTO', struct.pack('<II', 0, 0))
    )
    data = build_subrecord('EDID', edid + b'\x00')
    data += build_subrecord('PKDT', pkdt)
    data += build_subrecord('PSDT', bytes.fromhex('ffff00ffff00000000000000'))
    for condition in conditions:
        data += build_subrecord('CTDA', condition)
    data += build_subrecord('PKCU', struct.pack('<III', len(inputs), template, template_version))
    for _, type_name, signature, value in inputs:
        data += build_subrecord('ANAM', type_name + b'\x00') + build_subrecord(signature, value)
    for index, *_ in inputs:
        data += build_subrecord('UNAM', struct.pack('<B', index))
    data += build_subrecord('XNAM', struct.pack('<B', xnam))
    for marker in ('POBA', 'POEA', 'POCA'):  # on begin, on end, on change
        data += build_subrecord(marker, b'') + event
    return data


def build_stay_package_record_data() -> bytes:
    """Build PACK data that keeps a recruited Doro from going back to where it was placed.

    Doro's only other package sandboxes around the editor location at a run, so Doro would
    run there as soon as nothing else holds it. This is Skyrim.esm
    DefaultStayAtCurrentLocation (Travel to "near self", radius 0) with an active-faction
    condition: following overrides it with a keep-offset and waiting just drops that offset.
    It must not depend on the wait faction. After a fight the engine can take seconds to act
    on a package change, and Doro would run off in the meantime.
    Being a condition on the NPC record, it also covers saves made by older versions.
    The package ignores combat and allows no interrupts, as Skyrim.esm does for actors that
    must stand still.
    """
    return build_package_record_data(
        b'DoroStayPackage', STAY_PACKAGE_DATA, (build_active_condition(True),),
        TRAVEL_PACKAGE_TEMPLATE_FORMID, 3,
        [
            (0, b'Location', 'PLDT', struct.pack('<III', 12, 0, 0)),  # near self, radius 0
            (2, b'Bool', 'CNAM', b'\x00'),  # ride a horse
            (4, b'Bool', 'CNAM', b'\x00'),  # prefer the preferred path
        ],
        0x01,
    )


def build_detour_package_record_data() -> bytes:
    """Build PACK data that brings a blocked Doro to the player along the navmesh.

    The keep-offset that makes Doro follow heads straight for the player, so a rock or a wall
    stops it for good. DoroAutoTeleport then sets Variable05 and drops the keep-offset, and this
    package walks Doro around the obstacle. The faction conditions make a leftover Variable05
    harmless once Doro waits or is dismissed.
    """
    near, far = DETOUR_PACKAGE_RADII
    return build_package_record_data(
        b'DoroDetourPackage', DETOUR_PACKAGE_DATA,
        (build_active_condition(True), build_wait_condition(False), build_condition(0x0E, 1.0, DETOUR_ACTOR_VALUE)),
        FOLLOW_PACKAGE_TEMPLATE_FORMID, 4,
        [
            (0, b'SingleRef', 'PTDA', struct.pack('<III', 0, PLAYER_REF_FORMID, 0)),
            (1, b'Float', 'CNAM', struct.pack('<f', near)),
            (2, b'Float', 'CNAM', struct.pack('<f', far)),
            (4, b'Bool', 'CNAM', b'\x01'),  # accompany
            (6, b'Bool', 'CNAM', b'\x00'),  # ride a horse
            (8, b'Bool', 'CNAM', b'\x00'),  # need line of sight
        ],
        0x05,
    )


def build_pack_grup() -> bytes:
    """Build top-level PACK GRUP with Doro's stay and detour packages."""
    records = b''
    for formid, pack_data in (
        (DORO_STAY_PACKAGE_FORMID, build_stay_package_record_data()),
        (DORO_DETOUR_PACKAGE_FORMID, build_detour_package_record_data()),
    ):
        records += build_record_header('PACK', len(pack_data), 0, formid, internal_ver=44) + pack_data
    return build_grup_header(24 + len(records), b'PACK', 0) + records


def build_dial_record_data(edid: str, full_text: str, pnam: int, bnam: int,
                           qnam: int, data_value: int, snam: int,
                           tifc: int = 1) -> bytes:
    """Build DIAL record data."""
    data = b''
    data += build_subrecord('EDID', edid.encode('ascii') + b'\x00')
    data += build_subrecord('FULL', full_text.encode('utf-8') + b'\x00')
    data += build_subrecord('PNAM', struct.pack('<I', pnam))
    data += build_subrecord('BNAM', struct.pack('<I', bnam))
    data += build_subrecord('QNAM', struct.pack('<I', qnam))
    data += build_subrecord('DATA', struct.pack('<I', data_value))
    data += build_subrecord('SNAM', struct.pack('<I', snam))
    data += build_subrecord('TIFC', struct.pack('<I', tifc))
    return data


def build_dlbr_record_data(edid: str, qnam: int, snam: int,
                           tnam: int = 0, dnam: int = 1) -> bytes:
    """Build DLBR record data for a dialogue branch."""
    data = b''
    data += build_subrecord('EDID', edid.encode('ascii') + b'\x00')
    data += build_subrecord('QNAM', struct.pack('<I', qnam))
    data += build_subrecord('TNAM', struct.pack('<I', tnam))
    data += build_subrecord('DNAM', struct.pack('<I', dnam))
    data += build_subrecord('SNAM', struct.pack('<I', snam))
    return data


def build_dlbr_record(formid: int, edid: str, qnam: int, snam: int) -> bytes:
    """Build a single DLBR record (header + data), without a GRUP wrapper."""
    dlbr_data = build_dlbr_record_data(edid, qnam, snam)
    return build_record_header(
        'DLBR', len(dlbr_data), 0, formid, internal_ver=44
    ) + dlbr_data


def build_dlbr_grup(records: list[bytes]) -> bytes:
    """Wrap every DLBR record in a single top-level DLBR GRUP.

    A well-formed plugin has exactly one top-level GRUP per record type, so all
    dialogue branches must share one wrapper rather than getting one GRUP each.
    """
    content = b''.join(records)
    return build_grup_header(24 + len(content), b'DLBR', 0) + content


def build_record_header(sig: str, data_size: int, flags: int,
                        formid: int, timestamp: int = 0,
                        vcs: int = 0, internal_ver: int = 44,
                        unknown: int = 0) -> bytes:
    """Build a 24-byte record header."""
    header = sig.encode('ascii')
    header += struct.pack('<I', data_size)
    header += struct.pack('<I', flags)
    header += struct.pack('<I', formid)
    header += struct.pack('<H', timestamp)
    header += struct.pack('<H', vcs)
    header += struct.pack('<H', internal_ver)
    header += struct.pack('<H', unknown)
    return header


def build_grup_header(total_size: int, label: bytes, group_type: int,
                      timestamp: int = 0, vcs: int = 0,
                      unknown1: int = 0, unknown2: int = 0) -> bytes:
    """Build a 24-byte GRUP header."""
    header = b'GRUP'
    header += struct.pack('<I', total_size)
    header += label
    header += struct.pack('<I', group_type)
    header += struct.pack('<H', timestamp)
    header += struct.pack('<H', vcs)
    header += struct.pack('<H', unknown1)
    header += struct.pack('<H', unknown2)
    return header


def main():
    repo_root = Path(__file__).resolve().parent
    mod_dir = repo_root / "[NoDelete] [001-020]Nikke Doro Follower Plus"
    backup_path = mod_dir / "AE_StellarBlade_Doro.esp.bak"
    output_path = mod_dir / "AE_StellarBlade_Doro.esp"

    print("=" * 60)
    print("Doro Follower ESP Rebuild")
    print("=" * 60)

    with open(backup_path, 'rb') as f:
        data = f.read()
    print(f"\n원본 백업 크기: {len(data)} bytes")

    # ================================================================
    # Phase 1: Parse the original ESP into segments
    # ================================================================
    print("\n--- Phase 1: ESP 파싱 ---")

    # Parse top-level structure
    segments = []
    offset = 0
    while offset < len(data):
        sig = data[offset:offset+4].decode('ascii', errors='replace')
        if sig == 'GRUP':
            size = struct.unpack_from('<I', data, offset+4)[0]
            label = data[offset+8:offset+12]
            gtype = struct.unpack_from('<I', data, offset+12)[0]
            label_str = label.decode('ascii', errors='replace') if gtype == 0 else f"0x{struct.unpack('<I', label)[0]:08X}"
            segments.append({
                'type': 'GRUP', 'offset': offset, 'size': size,
                'label': label_str, 'raw_label': label
            })
            offset += size
        else:
            size = struct.unpack_from('<I', data, offset+4)[0]
            formid = struct.unpack_from('<I', data, offset+12)[0]
            segments.append({
                'type': sig, 'offset': offset, 'size': size + 24,
                'formid': formid
            })
            offset += size + 24

    for s in segments:
        if s['type'] == 'GRUP':
            print(f"  {s['type']} @ {s['offset']}, size={s['size']}, label={s['label']}")
        else:
            print(f"  {s['type']} @ {s['offset']}, size={s['size']}")

    # ================================================================
    # Phase 2: Build modified NPC_ GRUP
    # ================================================================
    print("\n--- Phase 2: NPC_ GRUP 수정 (VMAD + AIDT + ACBS) ---")

    npc_grup_seg = [s for s in segments if s['type'] == 'GRUP' and s['label'] == 'NPC_'][0]
    npc_grup_data = data[npc_grup_seg['offset']:npc_grup_seg['offset']+npc_grup_seg['size']]

    # Find NPC_ 0x01000800 inside the GRUP
    inner_offset = 24  # skip GRUP header
    new_npc_grup_content = b''
    while inner_offset < len(npc_grup_data):
        rec_sig = npc_grup_data[inner_offset:inner_offset+4].decode('ascii', errors='replace')
        rec_size = struct.unpack_from('<I', npc_grup_data, inner_offset+4)[0]
        rec_formid = struct.unpack_from('<I', npc_grup_data, inner_offset+12)[0]
        rec_total = rec_size + 24

        if rec_formid == DORO_NPC_FORMID:
            print(f"  NPC_ 0x{rec_formid:08X} 발견 @ offset {inner_offset}")
            old_header = npc_grup_data[inner_offset:inner_offset+24]
            old_data = npc_grup_data[inner_offset+24:inner_offset+rec_total]

            # --- Step A: Modify AIDT and ACBS subrecords ---
            modified_data = b''
            s_off = 0
            aidt_modified = False
            acbs_modified = False
            packages_added = False
            while s_off < len(old_data):
                s_sig = old_data[s_off:s_off+4].decode('ascii', errors='replace')
                s_size = struct.unpack_from('<H', old_data, s_off+4)[0]
                s_total = 6 + s_size

                if s_sig == 'AIDT' and s_size >= 2:
                    # AIDT: byte[0]=Aggression, byte[1]=Confidence
                    aidt_bytes = bytearray(old_data[s_off+6:s_off+s_total])
                    old_aggro = aidt_bytes[0]
                    old_conf = aidt_bytes[1]
                    old_assist = aidt_bytes[5] if len(aidt_bytes) > 5 else None
                    aidt_bytes[0] = 0  # Unaggressive
                    aidt_bytes[1] = 0  # Cowardly fallback if combat is forced
                    if len(aidt_bytes) > 5:
                        aidt_bytes[5] = 0  # Helps nobody
                    modified_data += old_data[s_off:s_off+6] + bytes(aidt_bytes)
                    print(
                        f"  AIDT Aggression/Confidence/Assistance: "
                        f"{old_aggro}/{old_conf}/{old_assist} -> 0/0/0 (Passive)"
                    )
                    aidt_modified = True
                elif s_sig == 'ACBS' and s_size >= 4:
                    # ACBS: first 4 bytes = flags (uint32)
                    acbs_bytes = bytearray(old_data[s_off+6:s_off+s_total])
                    old_flags = struct.unpack_from('<I', acbs_bytes, 0)[0]
                    new_flags = old_flags | 0x80000000  # Add Invulnerable
                    struct.pack_into('<I', acbs_bytes, 0, new_flags)
                    modified_data += old_data[s_off:s_off+6] + bytes(acbs_bytes)
                    print(f"  ACBS Flags: 0x{old_flags:08X} -> 0x{new_flags:08X} (Invulnerable)")
                    acbs_modified = True
                elif s_sig == 'PKID' and not packages_added:
                    # The first package whose conditions pass runs, so ours go in front.
                    for formid in (DORO_DETOUR_PACKAGE_FORMID, DORO_STAY_PACKAGE_FORMID):
                        modified_data += build_subrecord('PKID', struct.pack('<I', formid))
                        print(f"  PKID 0x{formid:08X} 추가")
                    modified_data += old_data[s_off:s_off+s_total]
                    packages_added = True
                else:
                    modified_data += old_data[s_off:s_off+s_total]

                s_off += s_total

            if not aidt_modified:
                print("  경고: AIDT 서브레코드를 찾지 못했습니다!")
            if not acbs_modified:
                print("  경고: ACBS 서브레코드를 찾지 못했습니다!")
            if not packages_added:
                print("  오류: PKID 서브레코드를 찾지 못해 길 찾기와 대기 패키지를 넣지 못했습니다.")
                return False

            # --- Step B: Prepend VMAD subrecord ---
            vmad_data = build_vmad_npc()
            vmad_subrecord = build_subrecord('VMAD', vmad_data)
            print(f"  VMAD 크기: {len(vmad_data)} bytes (4 scripts), 서브레코드: {len(vmad_subrecord)} bytes")

            new_rec_data = vmad_subrecord + modified_data
            new_rec_size = len(new_rec_data)

            # Rebuild header with new size
            new_header = build_record_header(
                'NPC_', new_rec_size,
                struct.unpack_from('<I', old_header, 8)[0],   # flags
                rec_formid,
                struct.unpack_from('<H', old_header, 16)[0],  # timestamp
                struct.unpack_from('<H', old_header, 18)[0],  # vcs
                struct.unpack_from('<H', old_header, 20)[0],  # internal_ver
                struct.unpack_from('<H', old_header, 22)[0],  # unknown
            )
            new_npc_grup_content += new_header + new_rec_data
            print(f"  NPC_ data_size: {rec_size} -> {new_rec_size}")
        else:
            new_npc_grup_content += npc_grup_data[inner_offset:inner_offset+rec_total]

        inner_offset += rec_total

    # Rebuild NPC_ GRUP with new size
    new_npc_grup_size = 24 + len(new_npc_grup_content)
    new_npc_grup = build_grup_header(
        new_npc_grup_size,
        npc_grup_data[8:12],   # label
        struct.unpack_from('<I', npc_grup_data, 12)[0],  # group_type
        struct.unpack_from('<H', npc_grup_data, 16)[0],
        struct.unpack_from('<H', npc_grup_data, 18)[0],
        struct.unpack_from('<H', npc_grup_data, 20)[0],
        struct.unpack_from('<H', npc_grup_data, 22)[0],
    ) + new_npc_grup_content
    print(f"  NPC_ GRUP size: {npc_grup_seg['size']} -> {new_npc_grup_size}")

    # ================================================================
    # Phase 3: Build modified DIAL GRUP
    # ================================================================
    print("\n--- Phase 3: DIAL GRUP 수정 ---")

    dial_grup_seg = [s for s in segments if s['type'] == 'GRUP' and s['label'] == 'DIAL'][0]
    dial_grup_data = data[dial_grup_seg['offset']:dial_grup_seg['offset']+dial_grup_seg['size']]

    # Parse DIAL GRUP into sub-elements
    new_dial_content = b''
    inner_offset = 24  # skip top GRUP header
    follow_dial_meta = None
    removed_info_formids = {
        FOLLOW_TOPIC_FORMID: {0x01000807, 0x01000900, 0x01000D86},
        WAIT_TOPIC_FORMID: {0x01000808},
        DISMISS_TOPIC_FORMID: {0x01000805},
    }
    custom_topics = []

    # 자식 INFO가 전부 제거되어 내용이 비게 될 바닐라 DIAL은 결과 파일에서 통째로 뺀다.
    # 껍데기만 남기면 바닐라 토픽에 대한 순수 더티 오버라이드가 되어
    #   - TIFC가 방금 지운 INFO 개수만큼 부풀려진 채 남고,
    #   - 이 플러그인은 비로컬라이즈이므로 리터럴 FULL 텍스트가
    #     로컬라이즈된 마스터의 공용 프롬프트 문자열을 덮어쓴다.
    # 자식이 하나라도 살아남는 토픽(FavorBlocking)은 그대로 유지해야 한다.
    def count_surviving_infos(grup_raw: bytes, removal: set) -> int:
        surviving = 0
        r_offset = 24
        while r_offset < len(grup_raw):
            r_size = struct.unpack_from('<I', grup_raw, r_offset + 4)[0]
            r_formid = struct.unpack_from('<I', grup_raw, r_offset + 12)[0]
            if r_formid not in removal:
                surviving += 1
            r_offset += r_size + 24
        return surviving

    emptied_dial_formids = set()
    scan_offset = 24
    while scan_offset < len(dial_grup_data):
        scan_size = struct.unpack_from('<I', dial_grup_data, scan_offset + 4)[0]
        if dial_grup_data[scan_offset:scan_offset + 4] == b'GRUP':
            scan_label = struct.unpack_from('<I', dial_grup_data, scan_offset + 8)[0]
            if scan_label in removed_info_formids:
                remaining = count_surviving_infos(
                    dial_grup_data[scan_offset:scan_offset + scan_size],
                    removed_info_formids[scan_label],
                )
                if remaining == 0:
                    emptied_dial_formids.add(scan_label)
            scan_offset += scan_size
        else:
            scan_offset += scan_size + 24

    while inner_offset < len(dial_grup_data):
        sig = dial_grup_data[inner_offset:inner_offset+4].decode('ascii', errors='replace')

        if sig == 'GRUP':
            grup_size = struct.unpack_from('<I', dial_grup_data, inner_offset+4)[0]
            grup_label = struct.unpack_from('<I', dial_grup_data, inner_offset+8)[0]
            grup_raw = dial_grup_data[inner_offset:inner_offset+grup_size]

            if grup_label in removed_info_formids:
                print(f"  기존 바닐라 follower INFO 정리: topic=0x{grup_label:08X}")
                new_topic_content = b''
                r_offset = 24
                while r_offset < len(grup_raw):
                    r_sig = grup_raw[r_offset:r_offset+4].decode('ascii', errors='replace')
                    r_size = struct.unpack_from('<I', grup_raw, r_offset+4)[0]
                    r_formid = struct.unpack_from('<I', grup_raw, r_offset+12)[0]
                    r_total = r_size + 24

                    if r_formid in removed_info_formids[grup_label]:
                        print(f"    INFO 0x{r_formid:08X} 제거")
                    else:
                        new_topic_content += grup_raw[r_offset:r_offset+r_total]

                    r_offset += r_total

                if new_topic_content:
                    new_topic_grup_size = 24 + len(new_topic_content)
                    new_topic_grup = build_grup_header(
                        new_topic_grup_size,
                        grup_raw[8:12],
                        struct.unpack_from('<I', grup_raw, 12)[0],
                        struct.unpack_from('<H', grup_raw, 16)[0],
                        struct.unpack_from('<H', grup_raw, 18)[0],
                        struct.unpack_from('<H', grup_raw, 20)[0],
                        struct.unpack_from('<H', grup_raw, 22)[0],
                    ) + new_topic_content
                    new_dial_content += new_topic_grup
                    print(f"    topic GRUP size: {grup_size} -> {new_topic_grup_size}")
                else:
                    print("    topic GRUP 비움 - 결과 파일에서 생략")
            else:
                new_dial_content += grup_raw

            inner_offset += grup_size
        else:
            # DIAL record
            rec_size = struct.unpack_from('<I', dial_grup_data, inner_offset+4)[0]
            rec_total = rec_size + 24
            rec_formid = struct.unpack_from('<I', dial_grup_data, inner_offset+12)[0]
            rec_chunk = dial_grup_data[inner_offset:inner_offset+rec_total]

            if rec_formid == 0x00075083:
                rec_data = dial_grup_data[inner_offset+24:inner_offset+rec_total]
                meta = {}
                s_off = 0
                while s_off < len(rec_data):
                    s_sig = rec_data[s_off:s_off+4].decode('ascii', errors='replace')
                    s_size = struct.unpack_from('<H', rec_data, s_off+4)[0]
                    payload = rec_data[s_off+6:s_off+6+s_size]
                    if s_sig in ('PNAM', 'BNAM', 'QNAM', 'DATA', 'SNAM', 'TIFC') and s_size == 4:
                        meta[s_sig] = struct.unpack('<I', payload)[0]
                    s_off += 6 + s_size

                follow_dial_meta = {
                    'flags': struct.unpack_from('<I', dial_grup_data, inner_offset+8)[0],
                    'timestamp': struct.unpack_from('<H', dial_grup_data, inner_offset+16)[0],
                    'vcs': struct.unpack_from('<H', dial_grup_data, inner_offset+18)[0],
                    'internal_ver': struct.unpack_from('<H', dial_grup_data, inner_offset+20)[0],
                    'unknown': struct.unpack_from('<H', dial_grup_data, inner_offset+22)[0],
                    'pnam': meta.get('PNAM', 0),
                    'bnam': meta.get('BNAM', 0),
                    'qnam': meta.get('QNAM', 0),
                    'data': meta.get('DATA', 0),
                    'snam': meta.get('SNAM', 0),
                }

            if rec_formid in emptied_dial_formids:
                # Follow DIAL은 위에서 follow_dial_meta를 뽑는 템플릿으로만 쓰고 버린다.
                print(f"  내용이 빈 바닐라 DIAL 0x{rec_formid:08X} 제거 "
                      f"(더티 오버라이드 + 스테일 TIFC 제거)")
            else:
                new_dial_content += rec_chunk
            inner_offset += rec_total

    if follow_dial_meta is None:
        raise RuntimeError("Follow DIAL metadata not found; cannot add separate actor inventory topic")

    recruit_conditions = [build_get_is_doro_condition(), build_active_condition(False)]
    active_conditions = [build_get_is_doro_condition(), build_active_condition(True)]
    wait_conditions = [build_get_is_doro_condition(), build_active_condition(True), build_wait_condition(False)]
    resume_conditions = [build_get_is_doro_condition(), build_active_condition(True), build_wait_condition(True)]
    tireless_conditions = [*active_conditions, build_tireless_condition(False)]
    rest_conditions = [*active_conditions, build_tireless_condition(True)]

    custom_topics = [
        {
            'branch_formid': DORO_REHIRE_BRANCH_FORMID,
            'dial_formid': DORO_REHIRE_DIAL_FORMID,
            'info_formid': DORO_REHIRE_INFO_FORMID,
            'branch_edid': 'DoroRecruitBranch',
            'dial_edid': 'DoroRecruitTopic',
            'prompt_text': '다시 따라와, 도로롱.',
            'script_name': 'DoroCommandFollow',
            'conditions': recruit_conditions,
        },
        {
            'branch_formid': DORO_WAIT_BRANCH_FORMID,
            'dial_formid': DORO_WAIT_DIAL_FORMID,
            'info_formid': DORO_WAIT_INFO_FORMID,
            'branch_edid': 'DoroWaitBranch',
            'dial_edid': 'DoroWaitTopic',
            'prompt_text': '여기서 기다리세요.',
            'script_name': 'DoroCommandWait',
            'conditions': wait_conditions,
        },
        {
            'branch_formid': DORO_RESUME_BRANCH_FORMID,
            'dial_formid': DORO_RESUME_DIAL_FORMID,
            'info_formid': DORO_RESUME_INFO_FORMID,
            'branch_edid': 'DoroResumeBranch',
            'dial_edid': 'DoroResumeTopic',
            'prompt_text': '다시 따라와, 도로롱.',
            'script_name': 'DoroCommandFollow',
            'conditions': resume_conditions,
        },
        {
            'branch_formid': DORO_STORAGE_BRANCH_FORMID,
            'dial_formid': DORO_STORAGE_DIAL_FORMID,
            'info_formid': DORO_STORAGE_INFO_FORMID,
            'branch_edid': 'DoroStorageBranch',
            'dial_edid': 'DoroStorageTopic',
            'prompt_text': '짐을 맡아줘, 도로롱.',
            'script_name': 'DoroOpenInventory',
            'conditions': active_conditions,
        },
        {
            'branch_formid': DORO_ACTOR_INV_BRANCH_FORMID,
            'dial_formid': DORO_ACTOR_INV_DIAL_FORMID,
            'info_formid': DORO_ACTOR_INV_INFO_FORMID,
            'branch_edid': 'DoroActorInventoryBranch',
            'dial_edid': 'DoroActorInventoryTopic',
            'prompt_text': '소지품 좀 볼게, 도로롱.',
            'script_name': 'DoroOpenActorInventory',
            'conditions': active_conditions,
        },
        {
            'branch_formid': DORO_TIRELESS_BRANCH_FORMID,
            'dial_formid': DORO_TIRELESS_DIAL_FORMID,
            'info_formid': DORO_TIRELESS_INFO_FORMID,
            'branch_edid': 'DoroTirelessBranch',
            'dial_edid': 'DoroTirelessTopic',
            'prompt_text': '쉬지 말고 계속 치유해 줘, 도로롱.',
            'script_name': 'DoroCommandToggleRest',
            'conditions': tireless_conditions,
        },
        {
            'branch_formid': DORO_REST_BRANCH_FORMID,
            'dial_formid': DORO_REST_DIAL_FORMID,
            'info_formid': DORO_REST_INFO_FORMID,
            'branch_edid': 'DoroRestBranch',
            'dial_edid': 'DoroRestTopic',
            'prompt_text': '이제 지치면 쉬어도 돼, 도로롱.',
            'script_name': 'DoroCommandToggleRest',
            'conditions': rest_conditions,
        },
        {
            'branch_formid': DORO_DISMISS_BRANCH_FORMID,
            'dial_formid': DORO_DISMISS_DIAL_FORMID,
            'info_formid': DORO_DISMISS_INFO_FORMID,
            'branch_edid': 'DoroDismissBranch',
            'dial_edid': 'DoroDismissTopic',
            'prompt_text': '이제 집으로 돌아가세요. 도로롱',
            'script_name': 'DoroCommandDismiss',
            'conditions': active_conditions,
        },
    ]

    for topic in custom_topics:
        print(f"  새 DIAL 0x{topic['dial_formid']:08X} 추가 ({topic['prompt_text']})")
        dial_data = build_dial_record_data(
            topic['dial_edid'],
            topic['prompt_text'],
            follow_dial_meta['pnam'],
            topic['branch_formid'],
            DORO_QUEST_FORMID,
            0,
            follow_dial_meta['snam'],
            tifc=1,
        )
        dial_header = build_record_header(
            'DIAL',
            len(dial_data),
            follow_dial_meta['flags'],
            topic['dial_formid'],
            follow_dial_meta['timestamp'],
            follow_dial_meta['vcs'],
            follow_dial_meta['internal_ver'],
            follow_dial_meta['unknown'],
        )
        new_dial_content += dial_header + dial_data

        info_data = build_topic_info(
            topic['script_name'],
            topic['prompt_text'],
            topic['conditions'],
        )
        info_header = build_record_header(
            'INFO', len(info_data), 0, topic['info_formid'], internal_ver=44
        )
        info_grup = build_grup_header(
            24 + len(info_header + info_data),
            struct.pack('<I', topic['dial_formid']),
            7
        ) + info_header + info_data
        new_dial_content += info_grup

    # Rebuild DIAL GRUP
    new_dial_size = 24 + len(new_dial_content)
    new_dial_grup = build_grup_header(
        new_dial_size,
        dial_grup_data[8:12],
        struct.unpack_from('<I', dial_grup_data, 12)[0],
        struct.unpack_from('<H', dial_grup_data, 16)[0],
        struct.unpack_from('<H', dial_grup_data, 18)[0],
        struct.unpack_from('<H', dial_grup_data, 20)[0],
        struct.unpack_from('<H', dial_grup_data, 22)[0],
    ) + new_dial_content
    print(f"  DIAL GRUP size: {dial_grup_seg['size']} -> {new_dial_size}")

    # ================================================================
    # Phase 3b: Build new FACT / CONT / PACK / DLBR GRUPs
    # ================================================================
    print("\n--- Phase 3b: FACT / CONT / PACK / DLBR 추가 ---")
    new_fact_grup = build_fact_grup()
    print(f"  FACT GRUP 추가: size={len(new_fact_grup)}")

    new_cont_grup = build_storage_cont_grup()
    print(f"  CONT GRUP 추가: formID=0x{DORO_STORAGE_CONT_FORMID:08X}, size={len(new_cont_grup)}")

    new_pack_grup = build_pack_grup()
    print(f"  PACK GRUP 추가: size={len(new_pack_grup)}")

    dlbr_records = []
    for topic in custom_topics:
        dlbr_record = build_dlbr_record(
            topic['branch_formid'],
            topic['branch_edid'],
            DORO_QUEST_FORMID,
            topic['dial_formid'],
        )
        dlbr_records.append(dlbr_record)
        print(f"  DLBR 레코드 추가: formID=0x{topic['branch_formid']:08X}, size={len(dlbr_record)}")

    new_dlbr_grup = build_dlbr_grup(dlbr_records)
    print(f"  DLBR GRUP 1개로 통합: 레코드 {len(dlbr_records)}개, size={len(new_dlbr_grup)}")

    # ================================================================
    # Phase 4: Reassemble the ESP
    # ================================================================
    print("\n--- Phase 4: ESP 재조립 ---")

    result = b''
    for seg in segments:
        if seg['type'] == 'GRUP' and seg['label'] == 'NPC_':
            result += new_npc_grup
            print(f"  NPC_ GRUP 교체 ({seg['size']} -> {len(new_npc_grup)})")
        elif seg['type'] == 'GRUP' and seg['label'] == 'DIAL':
            result += new_dial_grup
            print(f"  DIAL GRUP 교체 ({seg['size']} -> {len(new_dial_grup)})")
        else:
            chunk = data[seg['offset']:seg['offset']+seg['size']]
            result += chunk

    result += new_fact_grup
    print(f"  FACT GRUP 추가 ({len(new_fact_grup)})")
    result += new_cont_grup
    print(f"  CONT GRUP 추가 ({len(new_cont_grup)})")
    result += new_pack_grup
    print(f"  PACK GRUP 추가 ({len(new_pack_grup)})")
    result += new_dlbr_grup
    print(f"  DLBR GRUP 추가 ({len(new_dlbr_grup)})")

    print(f"\n최종 ESP 크기: {len(result)} bytes (원본: {len(data)})")

    # ================================================================
    # Phase 4b: Patch loop sound paths
    # ================================================================
    print("\n--- Phase 4b: 루프 사운드 경로 보정 ---")
    patched = patch_loop_sound_paths(result)
    if patched == result:
        print("  경고: 루프 사운드 경로 치환이 적용되지 않았습니다.")
        return False
    result = patched
    print("  DORO 루프 사운드 경로를 _LP 파일명으로 보정했습니다.")

    patched = patch_loop_sound_attenuation(result)
    if patched == result:
        print("  경고: 루프 사운드 감쇠값 치환이 적용되지 않았습니다.")
        return False
    result = patched
    print(f"  DORO 루프 사운드 Static Attenuation을 {LOOP_STATIC_ATTENUATION_CDB / 100:.2f} dB로 조정했습니다.")

    # ================================================================
    # Phase 4c: Update the TES4 header to match the assembled plugin
    # ================================================================
    print("\n--- Phase 4c: TES4 헤더 갱신 ---")
    try:
        result = patch_tes4_header(result)
    except ValueError as exc:
        print(f"  오류: TES4 헤더를 갱신하지 못했습니다 - {exc}")
        return False

    # ================================================================
    # Phase 5: Verify the result
    # ================================================================
    print("\n--- Phase 5: 무결성 검증 ---")

    offset = 0
    errors = []
    while offset < len(result):
        sig = result[offset:offset+4].decode('ascii', errors='replace')
        if sig == 'GRUP':
            size = struct.unpack_from('<I', result, offset+4)[0]
            if offset + size > len(result):
                errors.append(f"GRUP @ {offset}: size {size} extends beyond file end {len(result)}")
                break
            # Verify inner records
            inner = offset + 24
            inner_end = offset + size
            while inner < inner_end:
                isig = result[inner:inner+4].decode('ascii', errors='replace')
                if isig == 'GRUP':
                    isz = struct.unpack_from('<I', result, inner+4)[0]
                    if inner + isz > inner_end:
                        errors.append(f"  Inner GRUP @ {inner}: size {isz} extends beyond parent GRUP end {inner_end}")
                        break
                    # Verify records inside inner GRUP
                    r = inner + 24
                    r_end = inner + isz
                    while r < r_end:
                        rsig = result[r:r+4].decode('ascii', errors='replace')
                        if rsig == 'GRUP':
                            rsz = struct.unpack_from('<I', result, r+4)[0]
                            r += rsz
                        else:
                            rsz = struct.unpack_from('<I', result, r+4)[0]
                            r += 24 + rsz
                    if r != r_end:
                        errors.append(f"  Records in GRUP @ {inner}: parse end {r} != declared end {r_end}")
                    inner += isz
                else:
                    isz = struct.unpack_from('<I', result, inner+4)[0]
                    inner += 24 + isz
            if inner != inner_end:
                errors.append(f"GRUP @ {offset}: inner parse end {inner} != declared end {inner_end}")
            offset += size
        else:
            size = struct.unpack_from('<I', result, offset+4)[0]
            offset += size + 24

    if offset != len(result):
        errors.append(f"File parse end {offset} != file size {len(result)}")

    if errors:
        print("  오류 발견!")
        for e in errors:
            print(f"    {e}")
        return False
    else:
        print("  모든 레코드/GRUP 크기 일치 - 무결성 OK!")

    # ================================================================
    # Phase 5b: Verify NPC_ modifications
    # ================================================================
    print("\n--- Phase 5b: NPC_ 수정사항 검증 ---")

    # Find NPC_ 0x01000800 in result (enter GRUPs to scan contents)
    npc_start = None
    scan = 0
    while scan < len(result):
        s = result[scan:scan+4]
        if s == b'GRUP':
            scan += 24  # enter GRUP: skip header, scan contents
        elif s == b'NPC_':
            fid = struct.unpack_from('<I', result, scan+12)[0]
            if fid == DORO_NPC_FORMID:
                npc_start = scan
                break
            scan += 24 + struct.unpack_from('<I', result, scan+4)[0]
        else:
            scan += 24 + struct.unpack_from('<I', result, scan+4)[0]

    if npc_start is not None:
        npc_size = struct.unpack_from('<I', result, npc_start+4)[0]
        npc_data = result[npc_start+24:npc_start+24+npc_size]

        # Scan subrecords
        vmad_count = 0
        s_off = 0
        while s_off < len(npc_data):
            s_sig = npc_data[s_off:s_off+4].decode('ascii', errors='replace')
            s_size = struct.unpack_from('<H', npc_data, s_off+4)[0]

            if s_sig == 'VMAD':
                vmad_count += 1
                vmad_payload = npc_data[s_off+6:s_off+6+s_size]
                try:
                    ver, fmt, scripts = parse_object_vmad(vmad_payload)
                    print(
                        f"  VMAD: version={ver}, objFormat={fmt}, "
                        f"scriptCount={len(scripts)}"
                    )
                    expected_vmad = {
                        'DoroFollowerController': {
                            'DoroActiveFaction': DORO_ACTIVE_FACTION_FORMID,
                            'DoroWaitFaction': DORO_WAIT_FACTION_FORMID,
                            'CurrentFollowerFaction': CURRENT_FOLLOWER_FACTION_FORMID,
                            'DialogueFollower': FOLLOWER_QUEST_FORMID,
                        },
                        'DoroAutoTeleport': {
                            'DoroActiveFaction': DORO_ACTIVE_FACTION_FORMID,
                            'DoroWaitFaction': DORO_WAIT_FACTION_FORMID,
                        },
                        'DoroHealer': {
                            'DoroActiveFaction': DORO_ACTIVE_FACTION_FORMID,
                            'DoroWaitFaction': DORO_WAIT_FACTION_FORMID,
                            'DoroCheerFaction': DORO_CHEER_FACTION_FORMID,
                            'DoroTiredFaction': DORO_TIRED_FACTION_FORMID,
                            'DoroTirelessFaction': DORO_TIRELESS_FACTION_FORMID,
                            'DrinkSound': DRINK_SOUND_FORMID,
                        },
                        'DoroStorageKeeper': {
                            'StorageContainerBase': DORO_STORAGE_CONT_FORMID,
                        },
                    }
                    if ver != 5 or fmt != 2:
                        errors.append(
                            f"VMAD header expected version=5/objFormat=2, got {ver}/{fmt}"
                        )
                    if set(scripts) != set(expected_vmad):
                        errors.append(
                            f"VMAD scripts={sorted(scripts)}, "
                            f"expected={sorted(expected_vmad)}"
                        )
                    for script_name, expected_properties in expected_vmad.items():
                        script = scripts.get(script_name)
                        if script is None:
                            continue
                        if script['status'] != 0:
                            errors.append(
                                f"VMAD {script_name} status={script['status']}, expected 0"
                            )
                        properties = script['properties']
                        if set(properties) != set(expected_properties):
                            errors.append(
                                f"VMAD {script_name} properties={sorted(properties)}, "
                                f"expected={sorted(expected_properties)}"
                            )
                        for property_name, expected_formid in expected_properties.items():
                            prop = properties.get(property_name)
                            if prop is None:
                                continue
                            expected_layout = {
                                'type': 1,
                                'status': 1,
                                'unused': 0,
                                'alias': -1,
                                'formid': expected_formid,
                            }
                            if prop != expected_layout:
                                errors.append(
                                    f"VMAD {script_name}.{property_name}={prop}, "
                                    f"expected={expected_layout}"
                                )
                except (UnicodeDecodeError, ValueError, struct.error) as exc:
                    errors.append(f"VMAD parse failed: {exc}")
            elif s_sig == 'AIDT':
                aggro = npc_data[s_off+6]
                conf = npc_data[s_off+6+1]
                assist = npc_data[s_off+6+5] if s_size > 5 else None
                passive = aggro == 0 and conf == 0 and assist == 0
                print(
                    f"  AIDT Aggression={aggro}, Confidence={conf}, Assistance={assist} "
                    f"{'(OK - Passive)' if passive else '(ERROR!)'}"
                )
                if not passive:
                    errors.append(
                        f"AIDT expected 0/0/0, got {aggro}/{conf}/{assist}"
                    )
            elif s_sig == 'ACBS':
                flags = struct.unpack_from('<I', npc_data, s_off+6)[0]
                inv = bool(flags & 0x80000000)
                print(f"  ACBS Flags=0x{flags:08X}, Invulnerable={inv} {'(OK)' if inv else '(ERROR!)'}")
                if not inv:
                    errors.append(f"ACBS missing Invulnerable flag: 0x{flags:08X}")

            s_off += 6 + s_size

        if vmad_count != 1:
            errors.append(
                f"Doro NPC VMAD subrecord count={vmad_count}, expected exactly 1"
            )
    else:
        errors.append("Doro NPC record 0x01000800 was not found")

    if errors:
        print("\n  검증 실패!")
        for e in errors:
            print(f"    {e}")
        return False
    else:
        print("  NPC_ 수정사항 검증 OK!")

    print("\n--- Phase 5c/5d: FACT / CONT / PACK / DLBR 실제 레코드 검증 ---")
    required_record_errors = validate_required_records(result)
    if required_record_errors:
        print("  검증 실패!")
        for error in required_record_errors:
            print(f"    {error}")
        return False
    print("  FACT 5개 / CONT 1개 / PACK 2개 / DLBR 8개와 양방향 DIAL 연결 확인 OK!")

    # Preserve the last valid ESP until the fully written replacement is durable.
    temp_output_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='wb',
            dir=output_path.parent,
            prefix=f'.{output_path.name}.',
            suffix='.tmp',
            delete=False,
        ) as f:
            temp_output_path = Path(f.name)
            f.write(result)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_output_path, output_path)
    except OSError as exc:
        print(f"  ESP 저장 실패: {exc}")
        return False
    finally:
        if temp_output_path is not None:
            temp_output_path.unlink(missing_ok=True)
    print(f"\n  저장 완료: {output_path}")

    return True


if __name__ == '__main__':
    success = main()
    if success:
        print("\n" + "=" * 60)
        print("ESP 재빌드 완료!")
        print("=" * 60)
    else:
        print("\nESP 재빌드 실패! 오류를 확인하세요.")
    # Exit non-zero on failure so `rebuild && package` chains cannot ship a stale ESP.
    sys.exit(0 if success else 1)
