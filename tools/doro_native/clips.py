"""스키버 동작 35개와 상태별 자세를 원본 동작이나 바닐라 동작에서 만든다."""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from formats import SourceClip
from relax import SkinRelaxer
from rig import (
    HEAD_BONES,
    Rig,
    between_frames,
    matrices_to_quaternions,
    quaternions_to_matrices,
)

FRAME_RATE = 30
CONTACT_HEIGHT = 1.5
# 가장 낮을 때도 이보다 높은 발은 바닥을 딛지 않는다. 네발로 뛸 때 앞발은 3, 치유 포즈의 손은 33 위에 머문다.
AIRBORNE_HEIGHT = 20.0
SAME_STEP_SECONDS = 0.1
FLOOR = 0.2
FLOOR_STEPS = 8  # 바닥 높이를 볼 때 프레임 하나를 나누는 수
# 스키버는 물 때 고개를 80도 넘게 젖힌다. 도로롱은 머리가 커서 그만큼 젖히면 등에 묻힌다.
MAX_HEAD_BEND = np.radians(35)
# 멈춘 자세에서 숨을 한 번 쉬는 시간과 그동안 움직이는 크기. 원본의 대기 동작만큼은 움직여야 굳어 보이지 않는다.
BREATH_SECONDS = 3.0
BREATH_LEAN = np.radians(6)  # 들숨에 가슴을 젖히는 각도
BREATH_RISE = 3.0  # 들숨에 가슴이 올라가는 높이
BODY_SWAY = np.radians(4)  # 발목을 축으로 온몸이 좌우로 기우는 각도
CHEST_SWAY = np.radians(6)  # 상체가 그보다 더 기우는 각도
CHEST_DELAY = 1 / 6  # 상체가 늦게 따라오는 정도 (한 번 쉬는 시간의 비율)
# 제자리에서 한 번 뛰는 시간.
HOP_SECONDS = 0.5
# 원본에서 고른 자세를 이을 때 앞뒤로 이 시간만큼 평균해 빠르기를 둥글린다.
EASE_SECONDS = 0.07
# 뛰어내린 뒤 다리를 굽혀 무게를 받는 시간.
LANDING_SECONDS = 0.36
# 상체의 살이 접히거나 늘어나는 원본 동작. 네발 몸을 일으켜 세워 가슴과 어깨가 찌그러지므로 살을 편 자세로 바꾼다.
CREASED_SOURCES = {"Evade"}


@dataclass(frozen=True)
class Span:
    """클립의 start~end초에 원본의 first~last초를 보여 준다. 앞 구간과 떨어져 있으면 두 자세를 이어 준다."""

    start: float
    end: float
    first: float
    last: float
    # 앞 구간에서 넘어오는 동안 뛰어오르는 높이
    leap: float = 0.0
    # 뛰어내린 뒤 앞 구간의 끝 자세로 되돌아가는 정도 (0이면 그대로 선다)
    landing: float = 0.0
    # 두 발 사이를 축으로 자세를 돌리는 각 (도, 몸의 오른쪽이 +)
    turn: float = 0.0
    # 클립이 더 길면 이 구간을 늘려 맞춘다. 숨을 쉬며 머문다.
    stays: bool = False


@dataclass(frozen=True)
class Native:
    """원본 동작을 쓰는 클립."""

    source: str
    # 초. None이면 바닐라 길이에 맞춘다. 행동 그래프가 시간으로 끊는 동작은 길이를 지켜야 한다.
    duration: float | None = None
    # 대기 자세에서 원본 자세까지의 비율. 1보다 작으면 같은 동작을 작은 보폭으로 한다.
    stride: float = 1.0
    # 원본을 되풀이하는 횟수. 정수가 아니면 그만큼만 잘라 쓴다.
    repeats: float = 1
    # 1초에 저장하는 프레임 수. 발을 빠르게 구르는 동작을 30으로 줄이면 착지가 뭉개져 몸이 뜬다.
    frame_rate: int = FRAME_RATE
    # 원본에서 골라 쓰는 구간들. 클립이 이보다 길면 stays인 구간을 늘리고, 짧으면 전체를 고르게 줄인다.
    spans: tuple[Span, ...] = ()
    # 몸이 옆으로 벗어날 수 있는 최대 거리. 판정과 충돌은 제자리에 있으므로 크게 뛰는 동작은 줄인다.
    sidestep: float | None = None
    # 원본의 이 순간(초)에 멈춰 숨을 쉰다. 발목 아래는 그대로라 디딘 발이 미끄러지지 않는다.
    pose: float | None = None
    # 숨 쉬는 대신 제자리에서 이 높이로 뛴다. 멈춘 자세로 돌 때 발이 바닥에 끌리지 않게 한다.
    hop: float = 0.0
    loop: bool = False


@dataclass(frozen=True)
class Retargeted:
    """원본에 없어 바닐라 스키버 동작을 도로롱 몸으로 옮기는 클립."""

    on_ground: bool = True
    loop: bool = False


IDLE = Native("Idle", duration=3.1, loop=True)
# 발이 땅에 닿는 순간이 1/30초보다 짧다. 초당 30장으로 저장하면 그 순간이 빠져 발이 떠 보인다.
RUN = Native("Move_Quadrupedal", duration=0.7, frame_rate=60, loop=True)
# 속보는 초당 약 170으로 움직인다. 디딘 발이 그 속도로 뒤로 가도록 박자와 보폭을 줄인다.
TROT = Native("Move_Quadrupedal", duration=1.0, stride=0.65, loop=True)
# 원본은 전투 중에 피하는 동작이다. 몸을 길게 늘인 잔상 자세로 좌우 80유닛을 오가고, 한두 프레임 만에 다음
# 자세로 바뀐다. 대기 중에 그대로 틀면 동작이 끊긴 것처럼 보이고, 느리게 틀면 몸이 고무처럼 늘어난다.
# 잔상을 건너뛰고 웅크린 자세에서 두 발로 서는 자세로 곧바로 뛴다.
STARTLE = Native(
    "Evade",
    spans=(
        Span(0.00, 0.05, 0.00, 0.03),
        # 웅크린다. 원본은 옆으로 피하느라 등을 보일 만큼 돌아 있어 앞쪽으로 되돌린다.
        Span(0.28, 0.42, 0.25, 0.28, turn=58),
        # 뛰어올라 두 발로 서고, 무릎을 굽혔다 편다
        Span(0.64, 0.84, 0.61, 0.67, leap=14, landing=0.4),
        Span(0.84, 1.04, 0.67, 0.95, stays=True),  # 허리와 머리 뒤에 손을 얹고 머문다
        Span(1.04, 1.44, 0.95, 1.05),  # 네발로 내려온다
    ),
    sidestep=6,
)
WALK = Retargeted(loop=True)
ATTACK = Retargeted()

CLIPS: dict[str, Native | Retargeted] = {
    "mt_idle": IDLE,
    "combatidle": IDLE,
    "runforward": RUN,
    "runforwardl": RUN,
    "runforwardr": RUN,
    "trotforward": TROT,
    "trotforwardl": TROT,
    "trotforwardr": TROT,
    "walkforward": WALK,
    "walkforwardl": WALK,
    "walkforwardr": WALK,
    "walkbackward": WALK,
    "turncannedl90": Native("Turn_90L"),
    "turncannedr90": Native("Turn_90R"),
    "turncannedl180": Native("Turn_180L"),
    "turncannedr180": Native("Turn_180R"),
    "turnloopingl": Native("Turn_90L", repeats=2, loop=True),
    "turnloopingr": Native("Turn_90R", repeats=2, loop=True),
    "staggerbacksmall": STARTLE,
    "staggerbacklarge": STARTLE,
    "staggerforward": STARTLE,
    "staggerleft": STARTLE,
    "staggerright": STARTLE,
    "recoil": Retargeted(),
    "attack1": ATTACK,
    "attack2": ATTACK,
    "attackpowerforward": ATTACK,
    "attackpowerforward_short": ATTACK,
    "attackpowerforward_medium": ATTACK,
    "attackpowerforward_large": ATTACK,
    "getupleft": Retargeted(),
    "getupright": Retargeted(),
    "swimforward": Retargeted(on_ground=False, loop=True),
}

# 두 발로 서는데 행동 그래프가 쳐다보기를 막지 않는 동작. 막아 주는 하위 모드에 따로 둔다.
# aggrowarning1은 평소 대기 중의 킁킁거리기(IdleSniff)가, idlecombat1은 전투 대기가 재생한다.
# 비틀거리기는 그래프가 스스로 막으므로 여기에 없다.
STARTLE_CLIPS: dict[str, Native | Retargeted] = {
    "aggrowarning1": STARTLE,
    "idlecombat1": STARTLE,
}

# 회피 동작의 끝에서 허리와 머리 뒤에 손을 대고 서는 자세. 걷거나 달릴 때는 평소처럼 네발로 움직인다.
# 제자리에서 돌 때도 같은 자세라서, 도는 동안 엎드렸다 일어나지 않는다.
CHEER_ONCE = Native("Evade", pose=0.8)
CHEER = replace(CHEER_ONCE, duration=BREATH_SECONDS, loop=True)
CHEER_TURN = replace(CHEER_ONCE, hop=5)
CHEER_CLIPS: dict[str, Native | Retargeted] = {
    "mt_idle": CHEER,
    "combatidle": CHEER,
    "aggrowarning1": CHEER_ONCE,
    "idlecombat1": CHEER_ONCE,
    "turncannedl90": CHEER_TURN,
    "turncannedr90": CHEER_TURN,
    "turncannedl180": CHEER_TURN,
    "turncannedr180": CHEER_TURN,
    "turnloopingl": replace(CHEER_TURN, loop=True),
    "turnloopingr": replace(CHEER_TURN, loop=True),
}

# 배를 깔고 엎드린 동작. 움직일 때는 평소처럼 걷고 멈추면 엎드린다.
TIRED = Native("Exhaust", duration=4.0, loop=True)
TIRED_CLIPS: dict[str, Native | Retargeted] = {
    "mt_idle": TIRED,
    "combatidle": TIRED,
    "aggrowarning1": Native("Exhaust", repeats=0.65),
    "idlecombat1": Native("Exhaust", repeats=0.65),
}


def track_arrays(animation) -> tuple[np.ndarray, np.ndarray]:
    def at(values, frame):
        return values[min(frame, len(values) - 1)]

    frames = range(animation.num_frames)
    return (
        np.array([[at(t.translations, f) for t in animation.tracks] for f in frames]),
        np.array([[at(t.rotations, f) for t in animation.tracks] for f in frames]),
    )


def animation_world(rig: Rig, animation) -> np.ndarray:
    return rig.world_from_local(*track_arrays(animation))


def _window(values: np.ndarray, reduce, loop: bool, radius: int = 3) -> np.ndarray:
    """앞뒤 radius 프레임을 훑어 최댓값이나 최솟값을 고른 뒤 평균해 부드럽게 만든다.

    평균에 들어가는 값이 모두 자기 프레임의 요구를 만족하므로 결과도 만족한다.
    """
    index = np.arange(len(values))[:, None] + np.arange(-radius, radius + 1)[None]
    if loop:  # 첫 프레임과 마지막 프레임은 같은 자세다
        index %= len(values) - 1
    else:
        index = index.clip(0, len(values) - 1)
    return reduce(values[index], axis=1)[index].mean(axis=1)


class ClipBuilder:
    def __init__(self, rig: Rig, sources: dict[str, SourceClip], vanilla: dict[str, object]):
        self.rig = rig
        self.sources = sources
        self.vanilla = vanilla
        self.relaxer = SkinRelaxer(rig)
        self.head_points = rig.points_of(HEAD_BONES)
        self.chest = self._with_children("SpineUpperSpine")
        self.ankles = [rig.bone_names.index(f"{side}LegAnkle") for side in "LR"]
        feet = self._with_children("LLegAnkle") + self._with_children("RLegAnkle")
        # 0번은 제자리에 두는 뿌리
        self.above_ankles = [bone for bone in range(1, len(rig.bone_names)) if bone not in feet]
        self.feet = {
            "FootFront": [rig.points_of((f"hand_tip_{s}", f"hand_{s}")) for s in "lr"],
            "FootBack": [rig.points_of((f"calf_tw_03_{s}", f"calf_tw_02_{s}")) for s in "lr"],
        }
        self.stance = rig.world_from_deltas(rig.clip_deltas(sources["Idle"], np.zeros(1)))
        self.vanilla_rest = animation_world(rig, vanilla["mt_idle"])[0]

    def _with_children(self, name: str) -> list[int]:
        bones = [self.rig.bone_names.index(name)]
        for bone, parent in enumerate(self.rig.parents):
            if parent in bones:
                bones.append(bone)
        return bones

    def build(self, name: str, recipe: Native | Retargeted):
        """(기록할 애니메이션, 스키버 뼈 좌표)를 돌려준다."""
        vanilla = self.vanilla[name]
        if isinstance(recipe, Native):
            duration = recipe.duration or vanilla.duration
            world = self._native_world(recipe, duration)
        else:
            duration = vanilla.duration
            deltas = self._retargeted_deltas(animation_world(self.rig, vanilla))
            if recipe.on_ground:
                deltas = self._lift_head(deltas, recipe.loop)
            world = self.rig.world_from_deltas(deltas)
        if not isinstance(recipe, Retargeted) or recipe.on_ground:
            world = self._keep_above_floor(world, recipe.loop)

        scale = duration / vanilla.duration
        annotations = [replace(a, time=min(a.time * scale, duration)) for a in vanilla.annotations]
        if isinstance(recipe, Native):
            annotations = self._native_footsteps(annotations, world, duration, recipe.loop)
        return self._animation(vanilla, world, duration, annotations), world

    def _native_world(self, recipe: Native, duration: float) -> np.ndarray:
        clip = self.sources[recipe.source]
        times = np.linspace(0, duration, round(duration * recipe.frame_rate) + 1)
        if recipe.spans:
            return self._join_spans(recipe, times)
        if recipe.pose is not None:
            source_times = np.full_like(times, recipe.pose)
        else:
            phase = times / duration * recipe.repeats
            whole = float(recipe.repeats).is_integer()
            source_times = np.where(whole & (phase == recipe.repeats), 1, phase % 1) * clip.duration
        world = self._source_world(recipe, source_times)
        if recipe.stride != 1:
            world = self._scale_stride(world, recipe.stride)
        if recipe.source in CREASED_SOURCES:
            world = self.relaxer.relax(world)
        if recipe.pose is not None and not recipe.hop:
            world = self._breathe(world, times)
        if recipe.hop:
            phase = times / duration * max(1, round(duration / HOP_SECONDS)) % 1
            world[:, 1:, 2, 3] += (recipe.hop * 4 * phase * (1 - phase))[:, None]
        return world

    def _source_world(self, recipe: Native, source_times: np.ndarray) -> np.ndarray:
        clip = self.sources[recipe.source]
        frames = (source_times * clip.fps).clip(0, len(clip.translations) - 1)
        world = self.rig.world_from_deltas(self.rig.clip_deltas(clip, frames))
        if recipe.sidestep:
            side = world[:, self.rig.bone_names.index("Pelvis"), 0, 3]
            shift = recipe.sidestep * np.tanh(side / recipe.sidestep) - side
            world[:, 1:, 0, 3] += shift[:, None]  # 0번은 제자리에 두는 뿌리
        return world

    def _join_spans(self, recipe: Native, times: np.ndarray) -> np.ndarray:
        """원본에서 고른 구간들을 클립 길이에 맞춰 놓고, 사이가 뜬 곳은 두 자세를 이어 준다."""
        spans = recipe.spans
        start, end = np.array([(span.start, span.end) for span in spans]).T
        stay = next(index for index, span in enumerate(spans) if span.stays)
        extra = times[-1] - end[-1]
        if extra < 0:
            start, end = start * times[-1] / end[-1], end * times[-1] / end[-1]
        else:
            end[stay:] += extra
            start[stay + 1 :] += extra
        # 구간의 양 끝을 차례로 늘어놓는다. 짝수에서 홀수까지가 구간이고, 홀수에서 짝수까지가 이어 주는 곳이다.
        marks = np.stack([start, end], axis=1).ravel()
        shown = np.array([(span.first, span.last) for span in spans]).ravel()
        turned = np.repeat([span.turn for span in spans], 2)

        def pose(at: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            at = at.clip(0, times[-1])
            index = (np.searchsorted(marks, at, side="right") - 1).clip(0, len(marks) - 2)
            ratio = (at - marks[index]) / (marks[index + 1] - marks[index]).clip(1e-6)
            bridging = index % 2 == 1
            before = np.where(bridging, shown[index], np.interp(at, marks, shown))
            after = np.where(bridging, shown[index + 1], before)
            mixed = self._mix(
                self._turned_pose(recipe, before, turned[index]),
                self._turned_pose(recipe, after, turned[index + bridging]),
                ratio[:, None, None],
            )
            for number, span in enumerate(spans):
                if span.landing:
                    since = ((at - start[number]) / LANDING_SECONDS).clip(0, 1)
                    bend = span.landing * np.sin(np.pi * since**0.6) ** 2  # 빨리 굽히고 천천히 편다
                    crouch = spans[number - 1]
                    mixed = self._mix(
                        mixed,
                        self._turned_pose(
                            recipe, np.full_like(at, crouch.last), np.full_like(at, crouch.turn)
                        ),
                        bend[:, None, None],
                    )
            return mixed

        offsets = np.linspace(-EASE_SECONDS, EASE_SECONDS, 15)
        weights = np.cos(offsets / EASE_SECONDS * np.pi / 2) ** 2
        middle = pose(times)[1]
        translations, rotations = 0.0, 0.0
        for offset, weight in zip(offsets, weights / weights.sum()):
            moved, rotated = pose(times + offset)
            rotated = np.where((rotated * middle).sum(-1, keepdims=True) < 0, -rotated, rotated)
            translations = translations + weight * moved
            rotations = rotations + weight * rotated
        world = self.relaxer.relax(self.rig.world_from_local(translations, rotations))

        for index, span in enumerate(spans):
            if span.leap:
                rise = ((times - end[index - 1]) / (start[index] - end[index - 1])).clip(0, 1)
                world[:, 1:, 2, 3] += (span.leap * 4 * rise * (1 - rise))[:, None]
        # 머무는 동안 좌우로 한 번 살랑인다. 짧게 머물면 그만큼 작게 움직이고, 처음과 끝에서는 움직이지 않는다.
        length = end[stay] - start[stay]
        staying = ((times - start[stay]) / length).clip(0, 1)
        edge = (4 * np.minimum(staying, 1 - staying)).clip(0, 1)
        strength = edge * edge * (3 - 2 * edge) * min(1, length)
        return self._breathe(world, staying * BREATH_SECONDS, strength)

    def _turned_pose(self, recipe: Native, source_times: np.ndarray, degrees: np.ndarray):
        world = self._source_world(recipe, source_times)
        ankles = world[:, self.ankles][..., :3, 3].mean(axis=1)
        everything = list(range(1, len(self.rig.bone_names)))  # 0번은 제자리에 두는 뿌리
        _turn(world, everything, ankles, _rotation("z", -np.radians(degrees)))
        return self.rig.local_from_world(world)

    @staticmethod
    def _mix(first, second, ratio) -> tuple[np.ndarray, np.ndarray]:
        """두 자세를 뼈마다 섞는다. ratio가 0이면 first다."""
        (first_t, first_q), (second_t, second_q) = first, second
        first_q = np.where((second_q * first_q).sum(-1, keepdims=True) < 0, -first_q, first_q)
        return first_t + ratio * (second_t - first_t), first_q + ratio * (second_q - first_q)

    def _breathe(
        self, world: np.ndarray, times: np.ndarray, strength: np.ndarray | float = 1.0
    ) -> np.ndarray:
        """발은 디딘 채 온몸을 좌우로 살랑이며 숨을 쉰다.
        가슴 위는 통째로 움직인다. 팔과 머리가 함께 움직여 머리에 댄 손이 떨어지지 않는다."""
        cycle = times / BREATH_SECONDS
        inhale = strength * (1 - np.cos(2 * np.pi * cycle)) / 2
        body_sway = strength * BODY_SWAY * np.sin(2 * np.pi * cycle)
        chest_sway = strength * CHEST_SWAY * np.sin(2 * np.pi * (cycle - CHEST_DELAY))

        breathing = world.copy()
        ankles = world[:, self.ankles][..., :3, 3].mean(axis=1)
        _turn(breathing, self.above_ankles, ankles, _rotation("y", body_sway))
        chest = breathing[:, self.chest[0], :3, 3].copy()
        _turn(
            breathing, self.chest, chest,
            _rotation("y", chest_sway) @ _rotation("x", BREATH_LEAN * inhale),
        )
        breathing[:, self.chest, 2, 3] += (BREATH_RISE * inhale)[:, None]
        return breathing

    def _scale_stride(self, world: np.ndarray, stride: float) -> np.ndarray:
        """대기 자세와 동작을 뼈마다 섞는다."""
        rest = self.rig.local_from_world(self.stance)
        return self.rig.world_from_local(
            *self._mix(rest, self.rig.local_from_world(world), stride)
        )

    def _retargeted_deltas(self, world: np.ndarray) -> np.ndarray:
        """몸통과 머리는 회전 차이를, 팔다리는 뿌리에서 발끝까지의 방향과 길이 비율을 옮긴다."""
        rig, rest = self.rig, self.vanilla_rest
        target = rig.bone_names.index
        source = rig.source_names.index
        deltas = np.tile(np.eye(4), (len(world), len(rig.source_names), 1, 1))

        def turn(bone: str) -> np.ndarray:
            return world[:, target(bone), :3, :3] @ rest[target(bone), :3, :3].T

        def place(names, rotation, pivot, position) -> None:
            for name in names:
                deltas[:, source(name), :3, :3] = rotation
                deltas[:, source(name), :3, 3] = position - rotation @ pivot

        def carried(name: str, parent: str) -> np.ndarray:
            matrix = deltas[:, source(parent)]
            return matrix[:, :3, :3] @ rig.joint(name) + matrix[:, :3, 3]

        leg_ratio = np.linalg.norm(rig.joint("thigh_l") - rig.joint("calf_tw_03_l")) / (
            np.linalg.norm(rest[target("LLeg1"), :3, 3] - rest[target("LLeg_Toe1"), :3, 3])
        )
        pelvis_shift = world[:, target("Pelvis"), :3, 3] - rest[target("Pelvis"), :3, 3]
        pelvis = rig.joint("pelvis")
        place(
            ("pelvis", "spine_01", "lower_belly", "hip_l", "hip_r"),
            turn("Pelvis"), pelvis, pelvis + leg_ratio * pelvis_shift,
        )
        spine, chest, head = "spine_02_bend", "chest", "head"
        place((spine,), turn("SpineUpperSpine"), rig.joint(spine), carried(spine, "spine_01"))
        place(
            (chest, "clavicle_l", "clavicle_r"),
            turn("Torso"), rig.joint(chest), carried(chest, spine),
        )
        torso = turn("Torso")
        bend = _limit_rotation(torso.swapaxes(-1, -2) @ turn("Head"), MAX_HEAD_BEND)
        place(HEAD_BONES, torso @ bend, rig.joint(head), carried(head, chest))

        for s, t in (("l", "L"), ("r", "R")):
            leg = ("thigh_tw_01", "thigh_tw_02", "knee", "calf_tw_02", "calf_tw_03")
            arm = (
                "upperarm_tw_01", "upperarm_tw_02", "elbow", "lowerarm_tw_02",
                "wrist", "hand", "hand_tip",
            )
            for start, end, top, tip, parent, names in (
                (f"{t}Leg1", f"{t}Leg_Toe1", f"thigh_{s}", f"calf_tw_03_{s}", "pelvis", leg),
                (f"{t}Arm_Upper", f"{t}Arm_Palm", f"upperarm_{s}", f"hand_tip_{s}", chest, arm),
            ):
                reach = world[:, target(end), :3, 3] - world[:, target(start), :3, 3]
                rest_reach = rest[target(end), :3, 3] - rest[target(start), :3, 3]
                rotation = _rotation_between(rest_reach, reach)
                length = np.linalg.norm(reach, axis=1) / np.linalg.norm(rest_reach)
                position = carried(top, parent)
                limb = rig.joint(tip) - rig.joint(top)
                for name in (f"{part}_{s}" for part in names):
                    # 길이 변화는 뼈를 팔다리 축을 따라 밀어 흡수한다.
                    along = ((rig.joint(name) - rig.joint(top)) @ limb / (limb @ limb)).clip(0, 1)
                    slide = rotation @ (limb * along) * (length[:, None] - 1) * 0.8
                    place((name,), rotation, rig.joint(top), position + slide)
        return deltas

    def _lift_head(self, deltas: np.ndarray, loop: bool) -> np.ndarray:
        """큰 머리가 바닥에 닿지 않을 만큼만 고개 숙임을 줄인다."""
        head = [self.rig.source_names.index(name) for name in HEAD_BONES]
        pivot = self.rig.joint("head")
        original = deltas[:, head[0]]
        position = original[:, :3, :3] @ pivot + original[:, :3, 3]
        points = self.rig.points[self.head_points] - pivot
        amounts = np.linspace(1, 0, 21)
        heights = np.stack(
            [
                (_scale_rotation(original[:, :3, :3], amount) @ points.T)[:, 2].min(1)
                for amount in amounts
            ],
            axis=1,
        ) + position[:, 2:3]
        clear = heights >= FLOOR
        amount = np.where(clear.any(1), amounts[clear.argmax(1)], amounts[heights.argmax(1)])
        amount = _window(amount, np.min, loop)
        rotation = _scale_rotation(original[:, :3, :3], amount[:, None])
        result = deltas.copy()
        for bone in head:
            result[:, bone, :3, :3] = rotation
            result[:, bone, :3, 3] = position - rotation @ pivot
        return result

    def _keep_above_floor(self, world: np.ndarray, loop: bool) -> np.ndarray:
        """빠르게 도는 자세는 프레임 사이에서 바닥을 뚫을 수 있어 보간한 자세까지 본다."""
        depth = (FLOOR - self.rig.lowest(*self.rig.local_from_world(world), FLOOR_STEPS)).clip(0)
        need = np.array(
            [
                depth[max(frame - 1, 0) * FLOOR_STEPS : (frame + 1) * FLOOR_STEPS + 1].max()
                for frame in range(len(world))
            ]
        )
        if loop:
            need[[0, -1]] = max(need[0], need[-1])
        lifted = world.copy()
        lifted[:, 1:, 2, 3] += _window(need, np.max, loop)[:, None]  # 0번은 제자리에 두는 뿌리
        return lifted

    def _native_footsteps(self, annotations, world, duration: float, loop: bool):
        """발소리 이벤트를 바닐라가 아니라 원본 동작의 착지 시점에 맞춘다."""
        steps = [a for a in annotations if a.text in self.feet]
        if not steps:
            return annotations
        result = [a for a in annotations if a.text not in self.feet]
        points = self.rig.skin(world)
        step = duration / (len(world) - 1)
        for text, feet in self.feet.items():
            landings = set()
            for foot in feet:
                height = points[:, foot, 2].min(1)
                if height.min() > AIRBORNE_HEIGHT:
                    continue
                down = height < height.min() + CONTACT_HEIGHT
                before = np.roll(down[:-1], 1) if loop else np.r_[True, down[:-2]]
                landings |= set((np.flatnonzero(down[:-1] & ~before) * step).tolist())
            last = -np.inf
            for time in sorted(landings):  # 두 발이 함께 닿으면 소리는 한 번만 낸다
                if time - last >= SAME_STEP_SECONDS:
                    result.append(replace(steps[0], time=time, text=text))
                    last = time
        return sorted(result, key=lambda a: a.time)

    def _animation(self, vanilla, world, duration: float, annotations):
        translations, rotations = self.rig.local_from_world(world)
        frames = len(world)
        track_type = type(vanilla.tracks[0])
        tracks = [
            track_type(
                translations[:, bone].tolist(), rotations[:, bone].tolist(), [[1.0] * 3] * frames
            )
            for bone in range(len(self.rig.bone_names))
        ]
        return replace(
            vanilla,
            duration=duration,
            num_frames=frames,
            frame_duration=duration / (frames - 1),
            tracks=tracks,
            annotations=annotations,
        )


def _rotation(axis: str, angles: np.ndarray) -> np.ndarray:
    """게임 축을 중심으로 프레임마다 angles만큼 도는 회전. x축은 앞뒤로 젖히고, y축은 옆으로 기울이고, z축은 몸을 돌린다."""
    c, s, zero, one = np.cos(angles), np.sin(angles), np.zeros_like(angles), np.ones_like(angles)
    rows = {
        "x": [one, zero, zero, zero, c, -s, zero, s, c],
        "y": [c, zero, s, zero, one, zero, -s, zero, c],
        "z": [c, -s, zero, s, c, zero, zero, zero, one],
    }
    return np.stack(rows[axis], -1).reshape(-1, 3, 3)


def _turn(world: np.ndarray, bones: list[int], pivots: np.ndarray, rotations: np.ndarray) -> None:
    """뼈들을 프레임마다 pivots를 중심으로 함께 돌린다."""
    offset = np.zeros((len(world), 1, 3, 4))
    offset[:, 0, :, 3] = pivots
    world[:, bones, :3] = rotations[:, None] @ (world[:, bones, :3] - offset) + offset


def _rotation_between(rest: np.ndarray, moved: np.ndarray) -> np.ndarray:
    """rest 방향을 프레임마다 moved 방향으로 돌리는 가장 짧은 회전."""
    a = np.broadcast_to(rest / np.linalg.norm(rest), moved.shape)
    b = moved / np.linalg.norm(moved, axis=-1, keepdims=True)
    q = np.concatenate([np.cross(a, b), 1 + (a * b).sum(-1, keepdims=True)], axis=-1)
    return quaternions_to_matrices(q)


def _limit_rotation(rotation: np.ndarray, limit: float) -> np.ndarray:
    """회전축은 두고 각도만 limit 아래로 줄인다."""
    q = matrices_to_quaternions(rotation)
    q = np.where(q[..., 3:] < 0, -q, q)
    sine = np.linalg.norm(q[..., :3], axis=-1, keepdims=True)
    half = np.minimum(np.arctan2(sine, q[..., 3:]), limit / 2)
    axis = q[..., :3] / np.maximum(sine, 1e-9)
    return quaternions_to_matrices(np.concatenate([axis * np.sin(half), np.cos(half)], axis=-1))


def _scale_rotation(rotation: np.ndarray, amount) -> np.ndarray:
    """항등 회전과 섞어 회전량을 줄인다."""
    q = matrices_to_quaternions(rotation)
    q = np.where(q[..., 3:] < 0, -q, q)
    return quaternions_to_matrices(q * amount + np.array([0, 0, 0, 1.0]) * (1 - amount))
