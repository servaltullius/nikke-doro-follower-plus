"""플러그인이 바닐라 레코드를 이유 없이 덮어쓰지 않는지 검증한다.

규칙: **마스터 레코드를 오버라이드해도 되는 경우는, 그 오버라이드가 이 모드 소유의
자식 레코드를 담고 있을 때뿐이다.**

- CELL 0x000165B3 (WhiterunBelethorsGeneralGoods) 은 도로롱 ACHR 를 그 셀에 배치하기
  위해 반드시 필요하다. 셀에 참조를 넣으려면 CELL 레코드와 자식 GRUP 을 함께 실어야 한다.
- DIAL 0x00026E0D (DialogueFollowerDoingFavorBlockingTopic) 은 이 모드의 INFO 를 담는다.

반대로 자식이 하나도 없는 마스터 오버라이드는 순수한 더티 에디트다. 실제로 있었던 사례:
rebuild_doro_esp.py 가 바닐라 follower 토픽(Follow/Wait/Dismiss)에서 도로롱 INFO 를
걷어내면서 비워진 자식 GRUP 만 생략하고 부모 DIAL 레코드는 그대로 남겼다. 그 결과

  - TIFC 가 방금 지운 INFO 개수만큼 부풀려진 채 남고 (예: Follow 21 -> 23),
  - 이 플러그인은 비로컬라이즈이므로 리터럴 FULL 텍스트가 로컬라이즈된 마스터의
    공용 프롬프트 문자열을 모든 팔로워에 대해 덮어썼다.

Skyrim.esm 을 찾을 수 있으면 남은 오버라이드의 헤더 값도 마스터와 대조해 보여준다.
게임이 없는 환경에서도 위 규칙 검사는 그대로 동작한다.
"""

from pathlib import Path
import struct
import sys


ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus" / "AE_StellarBlade_Doro.esp"

MASTER_CANDIDATES = [
    Path("/mnt/g/SteamLibrary/steamapps/common/Skyrim Special Edition/Data/Skyrim.esm"),
    Path("/mnt/f/Skyrim Special Edition2/Data/Skyrim.esm"),
]

# 자식을 담는 GRUP 유형: 6 CellChildren / 7 TopicChildren
# 8 CellPersistentChildren / 9 CellTemporaryChildren
CHILD_GRUP_TYPES = {6, 7, 8, 9}

MOD_INDEX = 0x01000000
MASTER_MASK = 0xFF000000
COMPRESSED = 0x00040000


def parse(data: bytes):
    """(오버라이드 레코드 목록, 부모 FormID -> 자식 FormID 목록) 을 만든다."""
    records = []           # (sig, formid, payload)
    children = {}          # parent formid -> [child formid]

    def walk(buf: bytes, owner):
        off = 0
        while off + 24 <= len(buf):
            sig = buf[off:off + 4]
            size, = struct.unpack_from("<I", buf, off + 4)
            if sig == b"GRUP":
                gtype, = struct.unpack_from("<I", buf, off + 12)
                label, = struct.unpack_from("<I", buf, off + 8)
                walk(buf[off + 24:off + size], label if gtype in CHILD_GRUP_TYPES else owner)
                off += size
            else:
                formid, = struct.unpack_from("<I", buf, off + 12)
                flags, = struct.unpack_from("<I", buf, off + 8)
                records.append(
                    (sig.decode("latin1"), formid, buf[off + 24:off + 24 + size], flags)
                )
                if owner is not None:
                    children.setdefault(owner, []).append(formid)
                off += 24 + size

    tes4_size, = struct.unpack_from("<I", data, 4)
    walk(data[24 + tes4_size:], None)
    return records, children


def edid_of(payload: bytes) -> str:
    off = 0
    while off + 6 <= len(payload):
        sig = payload[off:off + 4]
        size, = struct.unpack_from("<H", payload, off + 4)
        off += 6
        if sig == b"EDID":
            return payload[off:off + size].rstrip(b"\0").decode("utf-8", "replace")
        off += size
    return "?"


def find_master():
    for path in MASTER_CANDIDATES:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def main() -> int:
    data = PLUGIN.read_bytes()
    records, children = parse(data)

    overrides = [r for r in records if (r[1] & MASTER_MASK) == 0]
    failures = []

    print(f"  마스터 오버라이드 {len(overrides)}개:")
    for sig, fid, payload, flags in overrides:
        kids = children.get(fid, [])
        own = [k for k in kids if (k & MASTER_MASK) == MOD_INDEX]
        label = "(압축)" if flags & COMPRESSED else edid_of(payload)
        if own:
            print(f"    OK   {sig} 0x{fid:08X} {label} - 모드 소유 자식 {len(own)}개")
        else:
            print(f"    DIRTY {sig} 0x{fid:08X} {label} - 자식 없음")
            failures.append(
                f"{sig} 0x{fid:08X} ({label}) 는 모드 소유 자식이 없는 마스터 오버라이드입니다. "
                f"더티 에디트이므로 결과 ESP에서 제거해야 합니다."
            )

    master = find_master()
    if master is None:
        print("  (Skyrim.esm 을 찾지 못해 마스터 헤더 대조는 건너뜁니다)")
    else:
        print(f"  마스터 대조: {master}")
        wanted = {r[1] for r in overrides}
        found = {}
        with master.open("rb") as fh:
            size, = struct.unpack_from("<I", fh.read(24), 4)
            fh.seek(24 + size)
            while wanted - set(found):
                head = fh.read(24)
                if len(head) < 24 or head[:4] != b"GRUP":
                    break
                gsize, = struct.unpack_from("<I", head, 4)
                blob = fh.read(gsize - 24)

                def scan(buf: bytes):
                    off = 0
                    while off + 24 <= len(buf):
                        sig = buf[off:off + 4]
                        rsize, = struct.unpack_from("<I", buf, off + 4)
                        if sig == b"GRUP":
                            scan(buf[off + 24:off + rsize])
                            off += rsize
                        else:
                            rfid, = struct.unpack_from("<I", buf, off + 12)
                            if rfid in wanted:
                                found[rfid] = buf[off + 24:off + 24 + rsize]
                            off += 24 + rsize

                scan(blob)
        for sig, fid, payload, flags in overrides:
            if fid not in found:
                print(f"    {sig} 0x{fid:08X} 마스터에서 못 찾음")
            elif flags & COMPRESSED:
                # 플러그인 쪽이 zlib 압축이라 바이트 비교가 성립하지 않는다.
                # 압축 해제 지원은 미구현 - 여기서는 대조를 시도하지 않는다.
                print(f"    {sig} 0x{fid:08X} 압축 레코드 - 마스터 대조 생략")
            else:
                same = "동일(ITM 의심)" if found[fid] == payload else "다름"
                print(f"    {sig} 0x{fid:08X} 본문 마스터 대비 {same}")

    if failures:
        raise AssertionError("\n".join(failures))

    print("Doro dirty override checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
