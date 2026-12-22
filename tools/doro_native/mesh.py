"""EMBody.nif의 셰이더·텍스처·UV·면은 두고 위치와 스킨만 원본 모델 기준으로 바꾼다."""

from __future__ import annotations

import struct

import numpy as np

from formats import Nif, NifShape, PartitionLayout, SourceModel
from rig import SOURCE_SCALE, Rig

# 1.1.5까지의 메시가 원본에서 떨어진 거리. 그 메시를 입력으로 받을 때만 쓴다.
LEGACY_OFFSETS = (np.array([0, 8.354, 12.24]), np.array([-1.121, 8.354, 12.24]))
UV_STEPS = 65536


def rebuild_body(nif_bytes: bytes, rig: Rig) -> bytes:
    nif = Nif(nif_bytes)
    node_blocks = {name.lower(): index for index, name in nif.node_names().items()}
    replaced: dict[int, bytes] = {}
    for shape in nif.skinned_shapes():
        replaced |= _rebuild_shape(nif, shape, rig, node_blocks)
    return _assemble(nif, replaced)


def match_points(shape: NifShape, rig: Rig) -> np.ndarray:
    """메시 정점마다 같은 원본 점을 찾는다. 새 메시와 1.1.5 메시를 모두 입력으로 받는다.

    좌우가 같은 UV를 쓰고 겹친 점도 있어 정점 하나로는 원본 점이 정해지지 않는다. 그래서 UV가
    같은 면끼리 짝짓고, 후보가 여럿이면 가까운 쪽을 고른다.
    """
    model = rig.model
    legacy = SOURCE_SCALE * model.points @ np.array([[0, 1, 0], [-1, 0, 0], [0, 0, 1]])
    layouts = (rig.points, *(legacy + offset for offset in LEGACY_OFFSETS))
    return min((_match_faces(shape, model, layout) for layout in layouts), key=lambda m: m[0])[1]


def _uv_key(uvs: np.ndarray) -> tuple[int, ...]:
    return tuple(np.round(uvs * UV_STEPS).astype(int).ravel())


def _match_faces(
    shape: NifShape, model: SourceModel, layout: np.ndarray
) -> tuple[float, np.ndarray]:
    """(정점과 원본 점 사이 거리의 합, 정점별 원본 점)."""
    faces: dict[tuple[int, ...], list[np.ndarray]] = {}
    for face in model.faces:
        for order in ((0, 1, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0), (1, 0, 2), (0, 2, 1)):
            wedges = face[list(order)]
            faces.setdefault(_uv_key(model.wedge_uvs[wedges]), []).append(
                model.wedge_points[wedges]
            )
    result = np.full(len(shape.positions), -1)
    total = 0.0
    for triangle in shape.triangles:
        candidates = faces.get(_uv_key(shape.uvs[triangle]))
        if not candidates:
            raise ValueError("원본에 없는 면이 있습니다")
        gaps = [np.linalg.norm(layout[c] - shape.positions[triangle], axis=1).sum() for c in candidates]
        points = candidates[int(np.argmin(gaps))]
        known = result[triangle]
        if ((known >= 0) & (known != points)).any():
            total = np.inf  # 이 배치로는 이웃한 면끼리 다른 점을 고른다
        result[triangle] = points
        total += min(gaps)
    if (result < 0).any():
        raise ValueError("면에 쓰이지 않는 정점이 있습니다")
    return total, result


def _skin_tables(points: np.ndarray, rig: Rig) -> tuple[list[int], np.ndarray, np.ndarray]:
    """정점마다 스키버 뼈 네 개까지의 번호와 가중치."""
    model = rig.model
    influences: dict[int, dict[int, float]] = {}
    for point, bone, weight in zip(model.weight_points, model.weight_bones, model.weights):
        bones = influences.setdefault(int(point), {})
        target = rig.target_of_source[bone]  # 합친 뼈는 가중치도 더한다
        bones[target] = bones.get(target, 0.0) + float(weight)
    if max(map(len, influences.values())) > 4:
        raise ValueError("정점당 영향이 네 개를 넘습니다")
    used = sorted({bone for p in points for bone in influences[p]})
    slots = {bone: slot for slot, bone in enumerate(used)}
    indices = np.zeros((len(points), 4), "u1")
    weights = np.zeros((len(points), 4))
    for vertex, point in enumerate(points):
        ordered = sorted(influences[point].items(), key=lambda pair: -pair[1])
        for column, (bone, weight) in enumerate(ordered):
            indices[vertex, column] = slots[bone]
            weights[vertex, column] = weight
    return used, indices, weights / weights.sum(1, keepdims=True)


def _point_normals(rig: Rig) -> np.ndarray:
    model = rig.model
    corners = model.wedge_points[model.faces]
    a, b, c = (rig.points[corners[:, k]] for k in range(3))
    normals = np.zeros_like(rig.points)
    for column in range(3):
        np.add.at(normals, corners[:, column], np.cross(b - a, c - a))
    return _unit(normals)


def _unit(vectors: np.ndarray) -> np.ndarray:
    return vectors / (np.linalg.norm(vectors, axis=-1, keepdims=True) + 1e-9)


def _tangent_space(positions, shape: NifShape, normals):
    """NIF의 탄젠트는 V 방향, 비탄젠트는 U 방향이다. 셋이 서로 직교하게 만든다."""
    triangles, uvs = shape.triangles, shape.uvs
    a, b, c = (positions[triangles[:, k]] for k in range(3))
    faces = np.cross(b - a, c - a)
    if (faces * normals[triangles[:, 0]]).sum() < 0:
        normals = -normals
    e1, e2 = b - a, c - a
    d1, d2 = uvs[triangles[:, 1]] - uvs[triangles[:, 0]], uvs[triangles[:, 2]] - uvs[triangles[:, 0]]
    area = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    area = np.where(np.abs(area) < 1e-12, 1e-12, area)[:, None]

    def gathered(direction: np.ndarray) -> np.ndarray:
        total = np.zeros_like(positions)
        for column in range(3):
            np.add.at(total, triangles[:, column], direction)
        return _unit(total - normals * (total * normals).sum(1, keepdims=True))

    tangent = gathered((e2 * d1[:, :1] - e1 * d2[:, :1]) / area)
    bitangent = gathered((e1 * d2[:, 1:] - e2 * d1[:, 1:]) / area)
    # 좌우가 같은 UV를 쓰는 경계에서는 두 방향이 나란해질 수 있어 방향의 부호만 가져온다.
    square = np.cross(normals, tangent)
    mirrored = (square * bitangent).sum(1, keepdims=True) < 0
    return normals, tangent, np.where(mirrored, -square, square)


def _write_shading(vertices: np.ndarray, layout: PartitionLayout, normals, tangent, bitangent):
    def packed(values):
        return np.clip(np.round((values + 1) * 127.5), 0, 255).astype("u1")

    normal_at, tangent_at = layout.offset(16), layout.offset(20)
    vertices[:, normal_at : normal_at + 3] = packed(normals)
    vertices[:, tangent_at : tangent_at + 3] = packed(tangent)
    # 비탄젠트 세 성분은 위치, 법선, 탄젠트의 남는 자리에 나눠 담긴다.
    vertices[:, 12:16] = bitangent[:, :1].astype("<f4").view("u1")
    vertices[:, normal_at + 3] = packed(bitangent[:, 1])
    vertices[:, tangent_at + 3] = packed(bitangent[:, 2])


def _bounds(points: np.ndarray) -> tuple[np.ndarray, float]:
    center = (points.min(0) + points.max(0)) / 2
    return center, float(np.linalg.norm(points - center, axis=1).max())


def _skin_data(header: bytes, used, indices, weights, positions, rig: Rig) -> bytes:
    result = bytearray(header) + struct.pack("<IB", len(used), 1)
    for slot, bone in enumerate(used):
        bind = rig.inverse_bind[bone]
        vertices, columns = np.nonzero((indices == slot) & (weights > 0))
        center, radius = _bounds(positions[vertices])
        center = (bind @ np.r_[center, 1])[:3]
        result += bind[:3, :3].astype("<f4").tobytes() + bind[:3, 3].astype("<f4").tobytes()
        result += struct.pack("<5fH", 1, *center, radius, len(vertices))
        for vertex, weight in zip(vertices, weights[vertices, columns]):
            result += struct.pack("<Hf", vertex, weight)
    return bytes(result)


def _rebuild_shape(nif: Nif, shape: NifShape, rig: Rig, node_blocks) -> dict[int, bytes]:
    data = nif.data
    points = match_points(shape, rig)
    positions = rig.points[points]
    used, indices, weights = _skin_tables(points, rig)
    bone_names = [rig.bone_names[bone] for bone in used]

    _, skin_at, skin_size = nif.blocks[shape.skin]
    skin_data, partition = struct.unpack_from("<ii", data, skin_at)
    _, partition_at, partition_size = nif.blocks[partition]
    layout = PartitionLayout.read(data, partition_at)

    vertices = layout.vertices(data).copy()
    vertices[:, :12] = positions.astype("<f4").view("u1")
    if "Pelvis" in bone_names:  # 머리는 위치만 옮겼으므로 원래 음영을 그대로 쓴다
        _write_shading(
            vertices, layout, *_tangent_space(positions, shape, _point_normals(rig)[points])
        )
    skin_offset = layout.offset(28)
    vertices[:, skin_offset : skin_offset + 8] = weights.astype("<f2").view("u1")
    vertices[:, skin_offset + 8 : skin_offset + 12] = indices

    new_partition = b"".join(
        (
            data[partition_at : layout.vertex_data_at],
            vertices.tobytes(),
            struct.pack("<5H", len(points), layout.triangle_count, len(used), 0, 4),
            struct.pack(f"<{len(used)}H", *range(len(used))),
            layout.vertex_map,
            b"\1" + weights.astype("<f4").tobytes(),
            b"\1" + shape.triangles.astype("<u2").tobytes(),
            b"\1" + indices.tobytes(),
            data[layout.tail_at : partition_at + partition_size],
        )
    )
    new_skin = b"".join(
        (
            data[skin_at : skin_at + 12],
            struct.pack("<I", len(used)),
            struct.pack(f"<{len(used)}i", *(node_blocks[name.lower()] for name in bone_names)),
            data[skin_at + 16 + 4 * len(shape.bones) : skin_at + skin_size],
        )
    )
    _, shape_at, shape_size = nif.blocks[shape.block]
    new_shape = bytearray(data[shape_at : shape_at + shape_size])
    center, radius = _bounds(positions)
    struct.pack_into("<4f", new_shape, nif.object_end(shape_at) - shape_at, *center, radius)

    skin_data_at = nif.blocks[skin_data][1]
    return {
        shape.block: bytes(new_shape),
        shape.skin: new_skin,
        skin_data: _skin_data(
            data[skin_data_at : skin_data_at + 52], used, indices, weights, positions, rig
        ),
        partition: new_partition,
    }


def _assemble(nif: Nif, replaced: dict[int, bytes]) -> bytes:
    blocks = [
        replaced.get(index, nif.data[offset : offset + size])
        for index, (_, offset, size) in enumerate(nif.blocks)
    ]
    header = bytearray(nif.data[: nif.header_end])
    struct.pack_into(f"<{len(blocks)}I", header, nif.sizes_offset, *map(len, blocks))
    return bytes(header) + b"".join(blocks) + nif.data[nif.end :]


def skin_shape(shape: NifShape, rig: Rig, world: np.ndarray) -> np.ndarray:
    """완성된 메시의 정점을 스키버 뼈 좌표로 움직인다. (프레임, 정점, 3)"""
    lookup = {name.lower(): index for index, name in enumerate(rig.bone_names)}
    matrices = world[:, [lookup[name.lower()] for name in shape.bones]] @ shape.binds
    points = np.c_[shape.positions, np.ones(len(shape.positions))]
    result = np.zeros((len(world), len(points), 3))
    for column in range(4):
        picked = matrices[:, shape.bone_indices[:, column], :3]
        moved = np.einsum("fnij,nj->fni", picked, points)
        result += moved * shape.bone_weights[None, :, column, None]
    return result
