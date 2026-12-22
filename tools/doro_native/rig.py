"""원본 도로롱의 뼈 48개를 바닐라 스키버 뼈에 태우는 뼈대 대응."""

from __future__ import annotations

import numpy as np

from formats import SourceClip, SourceModel

# 원본(언리얼, 전방 +X) -> 게임(전방 +Y). 현재 머리 메시에서 역산한 배율이다.
SOURCE_SCALE = 1.4449
FOOT_CLEARANCE = 0.3


def _bone_map() -> dict[str, str]:
    """가중치가 있는 원본 뼈 -> 스키버 뼈.

    몸통과 팔다리는 비슷한 자리의 뼈를 쓴다. 스키버의 얼굴·손가락 뼈는 도로롱 몸에서 할 일이
    없으므로 머리카락, 리본, 볼륨 보조 뼈를 태운다. 자리가 모자라면 움직임이 가장 비슷한 뼈에
    합친다.

    게임이 동작과 별개로 직접 움직이는 뼈가 있어 자리를 아무렇게나 고를 수 없다.
    - 상대를 쳐다볼 때 SpineUpperSpine, Neck, Head를 돌린다. 머리가 통째로 돌도록 머리의
      뼈는 모두 Head와 그 아래에 둔다.
    - 경사에서 발을 맞출 때 뒷다리는 Leg2부터 돌린다. 다리는 Leg2부터, 엉덩이는 Leg1에 둔다.
    - 쓰러지면 꼬리를 스키버의 꼬리 길이로 편다. 꼬리 뼈는 쓰지 않는다.
    """
    mapping = {
        "head": "LEar",
        "head_sq_01": "REar",
        "head_sq_02": "Head",
        "head_sq_01_l": "Tongue02",
        "head_sq_01_r": "Tongue03",
        "ribbon": "UpperLipBack",
        "hair_strap": "UpperLipFront",
        "hair_01": "Jaw",
        "hair_02": "Tongue",
        "pelvis": "Pelvis",
        "spine_01": "SpineLowerSpine",
        "spine_02_bend": "SpineUpperSpine",
        "chest": "Torso",
        "lower_belly": "Pelvis",
    }
    for source, target in (("l", "L"), ("r", "R")):
        mapping |= {
            f"clavicle_{source}": f"{target}Arm_Clavicle",
            f"upperarm_tw_01_{source}": f"{target}Arm_Upper",
            f"upperarm_tw_02_{source}": f"{target}Arm_Pinky1",
            f"elbow_{source}": f"{target}Arm_Forearm",
            f"lowerarm_tw_02_{source}": f"{target}Arm_Ring1",
            f"wrist_{source}": f"{target}Arm_Index1",
            f"hand_{source}": f"{target}Arm_Palm",
            f"hand_tip_{source}": f"{target}Arm_Middle1",
            f"hip_{source}": f"{target}Leg1",
            f"thigh_tw_01_{source}": f"{target}Leg2",
            f"thigh_tw_02_{source}": f"{target}Leg2",
            f"knee_{source}": f"{target}Leg3",
            f"calf_tw_02_{source}": f"{target}LegAnkle",
            f"calf_tw_03_{source}": f"{target}Leg_Toe1",
            f"hair_01_{source}": "Head",
            f"hair_02_{source}": f"{target}Eyebrow",
            f"hair_03_{source}": f"{target}EyelidLow",
        }
    return mapping


BONE_MAP = _bone_map()
HEAD_BONES = tuple(name for name in BONE_MAP if name.startswith(("head", "hair", "ribbon")))
# 정점은 없지만 원본 뼈를 따라가야 하는 스키버 뼈. 몸통 뿌리는 자식 뼈의 값을 작게 남기고,
# 목은 게임이 고개를 돌릴 때의 회전 중심이 된다.
CARRIERS = {"COG": "spine_01", "Neck": "head"}
# 여러 원본 뼈가 합쳐진 스키버 뼈가 따라가는 원본 뼈.
LEADERS = {
    "Head": "head_sq_02",
    "Pelvis": "pelvis",
    "LLeg2": "thigh_tw_01_l",
    "RLeg2": "thigh_tw_01_r",
}


def quaternions_to_matrices(q: np.ndarray) -> np.ndarray:
    q = q / np.linalg.norm(q, axis=-1, keepdims=True)
    x, y, z, w = np.moveaxis(q, -1, 0)
    return np.stack(
        [
            1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
            2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
            2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y),
        ],
        axis=-1,
    ).reshape(q.shape[:-1] + (3, 3))


def matrices_to_quaternions(m: np.ndarray) -> np.ndarray:
    """가장 큰 성분을 기준으로 풀어 특이점을 피한다."""
    xx, yy, zz = m[..., 0, 0], m[..., 1, 1], m[..., 2, 2]
    xy, yx = m[..., 0, 1], m[..., 1, 0]
    xz, zx = m[..., 0, 2], m[..., 2, 0]
    yz, zy = m[..., 1, 2], m[..., 2, 1]
    candidates = np.stack(
        [
            np.stack([1 + xx - yy - zz, yx + xy, xz + zx, zy - yz], -1),
            np.stack([yx + xy, 1 - xx + yy - zz, zy + yz, xz - zx], -1),
            np.stack([xz + zx, zy + yz, 1 - xx - yy + zz, yx - xy], -1),
            np.stack([zy - yz, xz - zx, yx - xy, 1 + xx + yy + zz], -1),
        ],
        axis=-2,
    )
    best = np.diagonal(candidates, axis1=-2, axis2=-1).argmax(-1)
    q = np.take_along_axis(candidates, best[..., None, None], -2)[..., 0, :]
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


def transforms(rotations: np.ndarray, translations: np.ndarray) -> np.ndarray:
    result = np.zeros(translations.shape[:-1] + (4, 4))
    result[..., :3, :3] = rotations
    result[..., :3, 3] = translations
    result[..., 3, 3] = 1
    return result


def chain(parents: list[int], local: np.ndarray) -> np.ndarray:
    world = local.copy()
    for bone, parent in enumerate(parents):
        if parent >= 0:
            world[..., bone, :, :] = world[..., parent, :, :] @ local[..., bone, :, :]
    return world


def between_frames(
    translations: np.ndarray, rotations: np.ndarray, steps: int
) -> tuple[np.ndarray, np.ndarray]:
    """프레임 사이를 게임처럼 보간한다. steps번째마다 원래 프레임이다."""
    last = len(translations) - 1
    time = np.arange(last * steps + 1) / steps
    index = np.minimum(time.astype(int), last - 1)
    ratio = (time - index)[:, None, None]
    start, end = rotations[index], rotations[index + 1]
    end = np.where((start * end).sum(-1, keepdims=True) < 0, -end, end)
    turned = start + ratio * (end - start)
    return (
        translations[index] + ratio * (translations[index + 1] - translations[index]),
        turned / np.linalg.norm(turned, axis=-1, keepdims=True),
    )


class Rig:
    """원본 모델과 스키버 골격을 묶고 자세를 두 뼈대 사이에서 옮긴다.

    자세는 두 가지로 표현한다.
    - delta: 원본 뼈마다 기준 자세에서 얼마나 움직였는지(프레임, 원본 뼈, 4, 4), 게임 좌표
    - world: 스키버 뼈의 게임 좌표(프레임, 스키버 뼈, 4, 4)
    """

    def __init__(self, model: SourceModel, skeleton):
        self.model = model
        self.source_names = model.bones.names
        # psk의 뿌리는 부모가 자기 자신(0)이다.
        self.source_parents = [-1, *model.bones.parents[1:]]
        self.bone_names = list(skeleton.bones)
        self.parents = list(skeleton.parents)
        self.reference_translations = np.array(
            [pose.translation for pose in skeleton.reference_pose]
        )
        self.reference_rotations = np.array([pose.rotation for pose in skeleton.reference_pose])
        self.reference_local = transforms(
            quaternions_to_matrices(self.reference_rotations), self.reference_translations
        )
        self.reference_world = chain(self.parents, self.reference_local)

        weighted = {self.source_names[bone] for bone in np.unique(model.weight_bones)}
        if weighted != set(BONE_MAP):
            raise ValueError(f"뼈 대응표가 모델과 맞지 않습니다: {weighted ^ set(BONE_MAP)}")
        outside = [name for name in HEAD_BONES if not self._under_head(BONE_MAP[name])]
        if outside:
            raise ValueError(f"고개를 돌릴 때 따라가지 않는 머리 뼈가 있습니다: {outside}")

        self.to_game = np.eye(4)
        self.to_game[:3, :3] = SOURCE_SCALE * np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
        self.to_game[2, 3] = FOOT_CLEARANCE
        self.points = (self._homogeneous(model.points) @ self.to_game.T)[:, :3]

        rest = self._source_world(model.bones.rotations, model.bones.translations)
        self._inverse_rest = np.linalg.inv(rest)
        self.joints = (self.to_game @ rest)[:, :3, 3]

        self.target_of_source = {
            self.source_names.index(source): self.bone_names.index(target)
            for source, target in BONE_MAP.items()
        }
        leaders = {target: source for source, target in BONE_MAP.items()} | LEADERS | CARRIERS
        self.source_of_target = {
            self.bone_names.index(target): self.source_names.index(source)
            for target, source in leaders.items()
        }

        # 바인드: 회전은 스키버 기준 자세를 따르고 위치만 원본 관절로 옮긴다.
        self.bind = self.reference_world.copy()
        for target, source in self.source_of_target.items():
            self.bind[target, :3, 3] = self.joints[source]
        self.bind[self.bone_names.index("Head"), :3, 3] = self.joint("head")
        self.inverse_bind = np.linalg.inv(self.bind)

        self._weight_targets = np.array(
            [self.target_of_source[bone] for bone in model.weight_bones]
        )
        self._weight_points = self._homogeneous(self.points)[model.weight_points]

    def _under_head(self, name: str) -> bool:
        bone, head = self.bone_names.index(name), self.bone_names.index("Head")
        while bone >= 0 and bone != head:
            bone = self.parents[bone]
        return bone == head

    @staticmethod
    def _homogeneous(points: np.ndarray) -> np.ndarray:
        return np.c_[points, np.ones(len(points))]

    def _source_world(self, rotations: np.ndarray, translations: np.ndarray) -> np.ndarray:
        """ActorX는 뿌리를 뺀 뼈의 회전을 켤레로 저장한다."""
        rotations = rotations.copy()
        rotations[..., 1:, :3] *= -1
        local = transforms(quaternions_to_matrices(rotations), translations)
        return chain(self.source_parents, local)

    def joint(self, source_name: str) -> np.ndarray:
        return self.joints[self.source_names.index(source_name)]

    def clip_deltas(self, clip: SourceClip, frames: np.ndarray) -> np.ndarray:
        """원본 동작을 소수 프레임 위치에서 읽어 delta로 바꾼다."""
        low = np.floor(frames).astype(int)
        high = np.minimum(low + 1, len(clip.translations) - 1)
        blend = (frames - low)[:, None, None]
        translations = clip.translations[low] * (1 - blend) + clip.translations[high] * blend
        a, b = clip.rotations[low], clip.rotations[high]
        b = np.where((a * b).sum(-1, keepdims=True) < 0, -b, b)
        world = self._source_world(a * (1 - blend) + b * blend, translations)
        return self.to_game @ (world @ self._inverse_rest) @ np.linalg.inv(self.to_game)

    def world_from_deltas(self, deltas: np.ndarray) -> np.ndarray:
        world = np.empty((len(deltas), len(self.bone_names), 4, 4))
        for bone, parent in enumerate(self.parents):
            if bone in self.source_of_target:
                world[:, bone] = deltas[:, self.source_of_target[bone]] @ self.bind[bone]
            elif parent >= 0:
                world[:, bone] = world[:, parent] @ self.reference_local[bone]
            else:
                world[:, bone] = self.reference_local[bone]
        return world

    def local_from_world(self, world: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """부모 기준 위치와 회전. 쓰지 않는 뼈는 기준 자세 값을 그대로 둔다."""
        translations = np.tile(self.reference_translations, (len(world), 1, 1))
        rotations = np.tile(self.reference_rotations, (len(world), 1, 1))
        for bone in self.source_of_target:
            local = np.linalg.inv(world[:, self.parents[bone]]) @ world[:, bone]
            translations[:, bone] = local[:, :3, 3]
            rotations[:, bone] = matrices_to_quaternions(local[:, :3, :3])
        for frame in range(1, len(rotations)):
            flipped = (rotations[frame] * rotations[frame - 1]).sum(-1) < 0
            rotations[frame, flipped] *= -1
        return translations, rotations

    def world_from_local(self, translations: np.ndarray, rotations: np.ndarray) -> np.ndarray:
        return chain(self.parents, transforms(quaternions_to_matrices(rotations), translations))

    def lowest(self, translations: np.ndarray, rotations: np.ndarray, steps: int) -> np.ndarray:
        """프레임마다 steps등분한 시점의 가장 낮은 점 높이."""
        world = self.world_from_local(*between_frames(translations, rotations, steps))
        return self.skin(world)[..., 2].min(axis=1)

    def skin(self, world: np.ndarray) -> np.ndarray:
        """게임과 같은 방식으로 원본 점을 스키닝한다. (프레임, 점, 3)"""
        matrices = world @ self.inverse_bind
        result = np.zeros((len(world), len(self.points), 3))
        weights = self.model.weights[:, None]
        for frame, matrix in enumerate(matrices):
            moved = np.einsum(
                "nij,nj->ni", matrix[self._weight_targets, :3], self._weight_points
            )
            np.add.at(result[frame], self.model.weight_points, moved * weights)
        return result

    def points_of(self, source_names: tuple[str, ...], minimum: float = 0.5) -> np.ndarray:
        """주어진 뼈들의 가중치 합이 minimum을 넘는 점."""
        bones = [self.source_names.index(name) for name in source_names]
        mask = np.isin(self.model.weight_bones, bones)
        total = np.bincount(
            self.model.weight_points[mask], self.model.weights[mask], len(self.points)
        )
        return np.flatnonzero(total > minimum)
