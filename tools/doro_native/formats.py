"""원본 모델(psk/psa)과 스카이림 메시(nif)를 읽는 최소 판독기."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct

import numpy as np


@dataclass(frozen=True)
class Bones:
    names: list[str]
    parents: list[int]
    rotations: np.ndarray  # (뼈, 4) xyzw
    translations: np.ndarray  # (뼈, 3)


@dataclass(frozen=True)
class SourceModel:
    points: np.ndarray  # (점, 3)
    wedge_points: np.ndarray  # (쐐기,) 점 번호
    wedge_uvs: np.ndarray  # (쐐기, 2)
    faces: np.ndarray  # (면, 3) 쐐기 번호
    weight_points: np.ndarray  # 영향마다 점 번호
    weight_bones: np.ndarray  # 영향마다 뼈 번호
    weights: np.ndarray
    bones: Bones


@dataclass(frozen=True)
class SourceClip:
    translations: np.ndarray  # (프레임, 뼈, 3)
    rotations: np.ndarray  # (프레임, 뼈, 4) xyzw
    fps: float

    @property
    def duration(self) -> float:
        return (len(self.translations) - 1) / self.fps


def _chunks(path: Path) -> dict[str, tuple[int, int, bytes]]:
    data = path.read_bytes()
    chunks = {}
    offset = 0
    while offset + 32 <= len(data):
        name = data[offset : offset + 20].split(b"\0")[0].decode("ascii")
        _, size, count = struct.unpack_from("<iii", data, offset + 20)
        offset += 32
        chunks[name] = (size, count, data[offset : offset + size * count])
        offset += size * count
    return chunks


def _read_bones(chunk: tuple[int, int, bytes]) -> Bones:
    size, count, data = chunk
    names, parents, rotations, translations = [], [], [], []
    for index in range(count):
        record = data[index * size : (index + 1) * size]
        names.append(record[:64].split(b"\0")[0].decode("ascii"))
        parents.append(struct.unpack_from("<i", record, 72)[0])
        rotations.append(struct.unpack_from("<4f", record, 76))
        translations.append(struct.unpack_from("<3f", record, 92))
    return Bones(names, parents, np.array(rotations), np.array(translations))


def read_psk(path: Path) -> SourceModel:
    chunks = _chunks(path)
    points = np.frombuffer(chunks["PNTS0000"][2], "<f4").reshape(-1, 3).astype(float)
    wedges = np.frombuffer(
        chunks["VTXW0000"][2],
        np.dtype([("point", "<u4"), ("uv", "<f4", 2), ("rest", "u1", 4)]),
    )
    faces = np.frombuffer(
        chunks["FACE0000"][2], np.dtype([("wedges", "<u2", 3), ("rest", "u1", 6)])
    )
    weights = np.frombuffer(
        chunks["RAWWEIGHTS"][2],
        np.dtype([("weight", "<f4"), ("point", "<i4"), ("bone", "<i4")]),
    )
    return SourceModel(
        points=points,
        wedge_points=wedges["point"].astype(int),
        wedge_uvs=wedges["uv"].astype(float),
        faces=faces["wedges"].astype(int),
        weight_points=weights["point"].astype(int),
        weight_bones=weights["bone"].astype(int),
        weights=weights["weight"].astype(float),
        bones=_read_bones(chunks["REFSKELT"]),
    )


def read_psa(path: Path, model: SourceModel) -> SourceClip:
    chunks = _chunks(path)
    info = chunks["ANIMINFO"][2]
    bone_count = struct.unpack_from("<i", info, 128)[0]
    fps = struct.unpack_from("<f", info, 152)[0]
    names = _read_bones(chunks["BONENAMES"]).names
    if names != model.bones.names:
        raise ValueError(f"뼈 구성이 모델과 다릅니다: {path}")
    keys = np.frombuffer(chunks["ANIMKEYS"][2], "<f4").reshape(-1, bone_count, 8)
    return SourceClip(keys[..., :3].astype(float), keys[..., 3:7].astype(float), fps)


@dataclass
class NifShape:
    block: int
    skin: int  # NiSkinInstance 계열 블록 번호
    bones: list[str]
    binds: np.ndarray  # (뼈, 4, 4) 스킨 -> 뼈
    positions: np.ndarray
    uvs: np.ndarray
    triangles: np.ndarray
    bone_indices: np.ndarray  # (점, 4)
    bone_weights: np.ndarray  # (점, 4)


class Nif:
    """스카이림 SE NIF. 블록 원문을 보존하고 스키닝된 BSTriShape만 해석한다."""

    NODE_TYPES = ("NiNode", "BSFadeNode")

    def __init__(self, data: bytes):
        self.data = data
        offset = data.index(b"\n") + 1

        def read(fmt: str):
            nonlocal offset
            value = struct.unpack_from("<" + fmt, data, offset)[0]
            offset += struct.calcsize("<" + fmt)
            return value

        def read_text(length_format: str) -> str:
            nonlocal offset
            length = read(length_format)
            text = data[offset : offset + length].decode("latin1")
            offset += length
            return text

        read("I"), read("B"), read("I")
        block_count = read("I")
        read("I")
        for _ in range(3):
            read_text("B")
        types = [read_text("I") for _ in range(read("H"))]
        type_indices = [read("H") & 0x7FFF for _ in range(block_count)]
        self.sizes_offset = offset
        sizes = [read("I") for _ in range(block_count)]
        string_count = read("I")
        read("I")
        self.strings = [read_text("I") for _ in range(string_count)]
        group_count = read("I")
        offset += 4 * group_count
        self.header_end = offset
        self.blocks = []  # (종류, 시작, 크기)
        for type_index, size in zip(type_indices, sizes):
            self.blocks.append((types[type_index], offset, size))
            offset += size
        self.end = offset

    def object_end(self, offset: int) -> int:
        """NiAVObject 공통 부분이 끝나는 위치."""
        extra_count = struct.unpack_from("<I", self.data, offset + 4)[0]
        return offset + 8 + 4 * extra_count + 4 + 4 + 12 + 36 + 4 + 4

    def node_names(self) -> dict[int, str]:
        names = {}
        for index, (kind, offset, _) in enumerate(self.blocks):
            if kind in self.NODE_TYPES:
                name = struct.unpack_from("<i", self.data, offset)[0]
                names[index] = self.strings[name] if name >= 0 else ""
        return names

    def skinned_shapes(self) -> list[NifShape]:
        nodes = self.node_names()
        shapes = []
        for index, (kind, offset, _) in enumerate(self.blocks):
            if kind != "BSTriShape":
                continue
            skin = struct.unpack_from("<i", self.data, self.object_end(offset) + 16)[0]
            if skin >= 0:
                shapes.append(self._skinned_shape(index, skin, nodes))
        return shapes

    def _skinned_shape(self, block: int, skin: int, nodes: dict[int, str]) -> NifShape:
        data = self.data
        start = self.blocks[skin][1]
        skin_data, partition, _, bone_count = struct.unpack_from("<iiiI", data, start)
        bone_blocks = struct.unpack_from(f"<{bone_count}i", data, start + 16)

        offset = self.blocks[skin_data][1] + 52
        data_bones, has_weights = struct.unpack_from("<IB", data, offset)
        offset += 5
        binds = []
        for _ in range(data_bones):
            bind = np.eye(4)
            scale = struct.unpack_from("<f", data, offset + 48)[0]
            bind[:3, :3] = np.frombuffer(data, "<f4", 9, offset).reshape(3, 3) * scale
            bind[:3, 3] = np.frombuffer(data, "<f4", 3, offset + 36)
            binds.append(bind)
            offset += 68
            count = struct.unpack_from("<H", data, offset)[0]
            offset += 2 + (6 * count if has_weights else 0)

        layout = PartitionLayout.read(data, self.blocks[partition][1])
        vertices = layout.vertices(data)
        uv_at, skin_at = layout.offset(8), layout.offset(28)
        return NifShape(
            block=block,
            skin=skin,
            bones=[nodes[bone] for bone in bone_blocks],
            binds=np.array(binds),
            positions=vertices[:, :12].copy().view("<f4").astype(float),
            uvs=vertices[:, uv_at : uv_at + 4].copy().view("<f2").astype(float),
            triangles=np.frombuffer(
                data, "<u2", layout.triangle_count * 3, layout.triangles_at
            ).reshape(-1, 3).astype(int),
            bone_indices=vertices[:, skin_at + 8 : skin_at + 12].astype(int),
            bone_weights=vertices[:, skin_at : skin_at + 8].copy().view("<f2").astype(float),
        )


@dataclass(frozen=True)
class PartitionLayout:
    """파티션이 하나인 NiSkinPartition의 내부 위치."""

    vertex_data_at: int
    vertex_data_size: int
    vertex_size: int
    descriptor: int
    vertex_count: int
    triangle_count: int
    vertex_map: bytes  # 표시 바이트 포함
    triangles_at: int
    tail_at: int

    @classmethod
    def read(cls, data: bytes, start: int) -> PartitionLayout:
        partitions, size, vertex_size, descriptor = struct.unpack_from("<IIIQ", data, start)
        if partitions != 1:
            raise ValueError("스킨 파티션이 하나인 메시만 지원합니다")
        vertex_data_at = start + 20
        offset = vertex_data_at + size
        vertices, triangles, bones, strips, influences = struct.unpack_from("<5H", data, offset)
        if strips or influences != 4 or vertices * vertex_size != size:
            raise ValueError("지원하지 않는 스킨 파티션 형식입니다")
        offset += 10 + 2 * bones
        map_size = 1 + (2 * vertices if data[offset] else 0)
        vertex_map = data[offset : offset + map_size]
        offset += map_size
        for entry_size in (16 * vertices, 6 * triangles, 4 * vertices):
            if data[offset] != 1:
                raise ValueError("가중치·면·뼈 번호가 모두 있어야 합니다")
            if entry_size == 6 * triangles:
                triangles_at = offset + 1
            offset += 1 + entry_size
        return cls(
            vertex_data_at, size, vertex_size, descriptor, vertices, triangles,
            vertex_map, triangles_at, offset,
        )

    def vertices(self, data: bytes) -> np.ndarray:
        return np.frombuffer(
            data, "u1", self.vertex_data_size, self.vertex_data_at
        ).reshape(self.vertex_count, self.vertex_size)

    def offset(self, shift: int) -> int:
        """BSVertexDesc에서 속성 위치(바이트). 8 UV, 16 법선, 20 탄젠트, 28 스킨."""
        return ((self.descriptor >> shift) & 0xF) * 4
