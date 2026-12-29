"""원본 동작이 접거나 늘인 상체의 살을 펴는 자세 풀이.

원본은 네발 몸을 100도 넘게 일으켜 세워 가슴과 어깨의 살이 접힌다. 지나가는 동작에서는 눈에 띄지 않지만
그 자세로 서 있으면 찌그러져 보인다. 메시의 가중치를 바꾸면 다른 동작까지 달라지므로 뼈의 위치와 회전만
다시 푼다. 살의 모양이 기준 자세와 가장 비슷해지는 값을 찾되, 원본 자세에서 멀어질수록 불리하게 한다
(As-Rigid-As-Possible 변형을 뼈로 제한한 것). 허리를 꺾고 엉덩이를 내민 모습은 자세의 멋이므로
허리 아래의 뼈는 원본 그대로 둔다.
"""

from __future__ import annotations

import numpy as np

from rig import BONE_MAP, HEAD_BONES, Rig

# 원본 그대로 두는 뼈. 머리와 함께 풀이에서 뺀다.
FIXED = ("Pelvis", "SpineLowerSpine", "LLeg", "RLeg")
# 원본 자세에 붙드는 세기(넓이 1, 거리 1마다). 가슴과 쇄골은 거의 놓아 두고, 옆모습이 달라지지 않게 등을
# 조금 붙든다. 팔은 가늘어지거나 몸에 묻히지 않고 손을 얹은 모양이 남도록 더 붙든다. 팔꿈치가 가장 세다.
STAY = 0.001
HOLD = {
    "SpineUpperSpine": 0.01,
    "Arm_Upper": 0.1,
    "Arm_Pinky1": 0.1,
    "Arm_Forearm": 0.3,
    "Arm_Ring1": 0.3,
    "Arm_Index1": 0.1,
    "Arm_Palm": 0.1,
    "Arm_Middle1": 0.1,
}
MIN_EDGE = 0.3  # 이보다 짧은 변의 비율 변화는 눈에 보이지 않는다
STRUT_FACING = 0.85  # 버팀이 살의 안쪽 방향과 이루는 각의 코사인 하한
STRUT_OPPOSITE = -0.4  # 버팀 양 끝의 바깥 방향이 이루는 각의 코사인 상한
MAX_STEPS = 80
MAX_TURN = 0.3  # 한 걸음에 도는 각도의 한계(라디안)
SETTLED = 0.003  # 모든 뼈가 이보다 적게 움직이면 끝낸다
# 살의 변이 기준 자세의 이 비율을 벗어나면 접히거나 늘어난 것으로 센다.
CREASED_BELOW, CREASED_ABOVE = 0.6, 1.6


class SkinRelaxer:
    def __init__(self, rig: Rig):
        self.rig = rig
        model = rig.model
        head = {rig.bone_names.index(BONE_MAP[name]) for name in HEAD_BONES}
        used = sorted({rig.target_of_source[bone] for bone in np.unique(model.weight_bones)})
        self.used = np.array(used)
        self.free = np.array([
            slot
            for slot, bone in enumerate(used)
            if bone not in head and not rig.bone_names[bone].startswith(FIXED)
        ])
        slots = {bone: slot for slot, bone in enumerate(used)}
        weights = np.zeros((len(rig.points), len(used)))
        columns = [slots[rig.target_of_source[bone]] for bone in model.weight_bones]
        np.add.at(weights, (model.weight_points, columns), model.weights)

        movable = weights[:, self.free].sum(axis=1) > 1e-6
        faces = model.wedge_points[model.faces]
        faces = faces[movable[faces].all(axis=1)]
        points, faces = np.unique(faces, return_inverse=True)
        faces = faces.reshape(-1, 3)
        self.points = rig.points[points]
        self.weights = weights[points]
        self.free_weights = self.weights[:, self.free]
        self.homogeneous = np.c_[self.points, np.ones(len(points))]

        corners = self.points[faces]
        normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        areas = np.linalg.norm(normals, axis=1) / 2
        self.areas = np.zeros(len(points))
        for column in range(3):
            np.add.at(self.areas, faces[:, column], areas / 3)
        self._connect(faces, normals, areas)

        names = [rig.bone_names[bone] for bone in self.used[self.free]]
        self.holds = np.array([STAY + HOLD.get(name, HOLD.get(name[1:], 0.0)) for name in names])

    def _connect(self, faces: np.ndarray, normals: np.ndarray, areas: np.ndarray) -> None:
        """모양을 지킬 변. 살 표면의 변과, 두께를 지키도록 마주 보는 살을 잇는 버팀으로 이뤄진다."""
        sides = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
        edges, index = np.unique(sides, axis=0, return_inverse=True)
        shares = np.bincount(index.ravel(), np.tile(areas / 3, 3), len(edges))

        outward = np.zeros_like(self.points)
        for column in range(3):
            np.add.at(outward, faces[:, column], normals)
        outward /= np.linalg.norm(outward, axis=1, keepdims=True) + 1e-12
        if (self.points[faces[:, 0]] * normals).sum() < 0:  # 면이 감긴 방향이 안쪽이다
            outward = -outward
        struts = []
        for point, direction in enumerate(outward):
            offset = self.points - self.points[point]
            distance = np.linalg.norm(offset, axis=1) + 1e-9
            facing = (offset @ -direction / distance > STRUT_FACING) & (
                outward @ direction < STRUT_OPPOSITE
            )
            if facing.any():
                opposite = np.flatnonzero(facing)[distance[facing].argmin()]
                struts.append((point, opposite, self.areas[point]))
        struts = np.array(struts)

        self.surface_edges = len(edges)
        self.edges = np.concatenate([edges, struts[:, :2].astype(int)])
        self.rest = self.points[self.edges[:, 0]] - self.points[self.edges[:, 1]]
        length = np.linalg.norm(self.rest, axis=1).clip(MIN_EDGE)
        self.stiffness = np.concatenate([shares, struts[:, 2]]) / length**2

    def relax(self, world: np.ndarray) -> np.ndarray:
        """프레임마다 상체의 뼈를 다시 푼다. 앞 프레임의 결과에서 시작해 움직임이 이어진다."""
        skin = world[:, self.used] @ self.rig.inverse_bind[self.used]
        result = world.copy()
        moved = np.tile(np.eye(4), (len(self.used), 1, 1))
        for frame, original in enumerate(skin):
            relaxed = self._solve(original, original @ moved)
            moved = np.linalg.inv(original) @ relaxed
            result[frame, self.used] = relaxed @ self.rig.bind[self.used]
        return result

    def creased(self, world: np.ndarray) -> float:
        """상체 살의 변 가운데 접히거나 늘어난 것의 비율. 가장 심한 프레임의 값이다."""
        first, second = self.edges[: self.surface_edges].T
        rest = np.linalg.norm(self.rest[: self.surface_edges], axis=1)
        worst = 0.0
        for skin in world[:, self.used] @ self.rig.inverse_bind[self.used]:
            points = (self._carried(skin) * self.weights.T[..., None]).sum(axis=0)
            ratio = np.linalg.norm(points[first] - points[second], axis=1) / rest
            worst = max(worst, float(((ratio < CREASED_BELOW) | (ratio > CREASED_ABOVE)).mean()))
        return worst

    def _solve(self, original: np.ndarray, start: np.ndarray) -> np.ndarray:
        """가우스 뉴턴법. 살의 회전을 어림하고, 그 회전에 맞는 뼈의 작은 움직임을 푸는 일을 되풀이한다."""
        skin = start.copy()
        free, count = self.free, len(self.free)
        first, second = self.edges.T
        goal = self._carried(original[free])
        still = self._carried(skin) * self.weights.T[..., None]
        still = still[np.setdiff1d(np.arange(len(self.used)), free)].sum(axis=0)
        held = self.holds[:, None] * self.free_weights.T * self.areas
        root = np.sqrt(self.stiffness)[:, None]
        for _ in range(MAX_STEPS):
            carried = self._carried(skin[free])
            points = still + (carried * self.free_weights.T[..., None]).sum(axis=0)
            edges = points[first] - points[second]
            turns = self._local_rotations(edges)
            wanted = np.einsum("eij,ej->ei", (turns[first] + turns[second]) / 2, self.rest)

            slopes = self._slopes(carried - skin[free][:, None, :3, 3])  # (뼈, 점, 3, 6)
            jacobian = (slopes * self.free_weights.T[..., None, None]).transpose(1, 2, 0, 3)
            jacobian = jacobian.reshape(len(points), 3, 6 * count)
            lines = ((jacobian[first] - jacobian[second]) * root[..., None]).reshape(-1, 6 * count)
            matrix = lines.T @ lines
            pull = lines.T @ ((wanted - edges) * root).ravel()
            for bone in range(count):
                block = slice(6 * bone, 6 * bone + 6)
                slope, weight = slopes[bone], held[bone]
                matrix[block, block] += np.einsum("v,vij,vik->jk", weight, slope, slope)
                pull[block] += np.einsum("v,vij,vi->j", weight, slope, goal[bone] - carried[bone])
            step = np.linalg.solve(matrix, pull).reshape(count, 6)
            skin[free, :3, :3] = _small_rotations(step[:, :3]) @ skin[free, :3, :3]
            skin[free, :3, 3] += step[:, 3:]
            if np.abs(step).max() < SETTLED:
                break
        return skin

    def _carried(self, skin: np.ndarray) -> np.ndarray:
        """뼈마다 모든 점을 옮긴 자리. (뼈, 점, 3)"""
        return np.einsum("bij,vj->bvi", skin[:, :3], self.homogeneous)

    def _local_rotations(self, edges: np.ndarray) -> np.ndarray:
        """점마다 둘레의 변이 기준 자세에서 얼마나 돌았는지."""
        products = self.stiffness[:, None, None] * self.rest[:, :, None] * edges[:, None, :]
        gathered = np.zeros((len(self.points), 3, 3))
        np.add.at(gathered, self.edges[:, 0], products)
        np.add.at(gathered, self.edges[:, 1], products)
        u, _, vt = np.linalg.svd(gathered)
        v, ut = vt.swapaxes(-1, -2), u.swapaxes(-1, -2)
        v[..., 2] *= np.sign(np.linalg.det(v @ ut))[:, None]  # 뒤집힌 것은 회전이 아니다
        return v @ ut

    @staticmethod
    def _slopes(arms: np.ndarray) -> np.ndarray:
        """뼈가 조금 돌고 움직일 때 점이 움직이는 비율. 앞 세 열이 회전, 뒤 세 열이 이동이다."""
        x, y, z = np.moveaxis(arms, -1, 0)
        zero, one = np.zeros_like(x), np.ones_like(x)
        rows = [
            [zero, z, -y, one, zero, zero],
            [-z, zero, x, zero, one, zero],
            [y, -x, zero, zero, zero, one],
        ]
        return np.stack([np.stack(row, -1) for row in rows], -2)


def _small_rotations(turns: np.ndarray) -> np.ndarray:
    """회전 벡터를 행렬로 바꾼다. 한 번에 MAX_TURN 넘게 돌지 않는다."""
    angles = np.linalg.norm(turns, axis=1)
    x, y, z = (turns / (angles[:, None] + 1e-12)).T
    zero = np.zeros_like(x)
    cross = np.stack([zero, -z, y, z, zero, -x, -y, x, zero], -1).reshape(-1, 3, 3)
    angles = angles.clip(max=MAX_TURN)[:, None, None]
    return np.eye(3) + np.sin(angles) * cross + (1 - np.cos(angles)) * cross @ cross
