"""기운 치유가 약속대로 움직이는지 확인한다.

DoroHealer.psc를 파이썬으로 옮겨 가상 시간으로 돌린다(papyrus_sim.py).
1. 그 자리에 멈춰 포즈를 잡은 뒤에만 치유하고, 필요가 없어지면 다시 따라간다.
   서 있는 동안에만 플레이어를 쳐다보지 않는다(곁에서 올려다보면 목이 꺾인다).
   달려서 따라오는 동안에는 세우지도 치유하지도 않고, 플레이어가 멀어지면 풀어 준다
2. 여섯 번 치유하면 엎드려 쉬고, 절반이 풀리면 다시 일어난다
3. 지쳤을 때 소지품의 음식 하나만 먹고 바로 회복한다. 술과 독약은 먹지 않는다
4. 쉬지 않기로 바꾸면 지치지 않고, 지쳐 있었다면 바로 일어난다
5. 대기나 해산으로 틱이 멈추면 어떤 순간에 명령이 와도 자세가 남거나 치유가 들어가지 않는다.
   지친 채 대기나 해산을 거쳐도 남은 휴식은 그대로다. 명령이 치유 검사 도중에 끼어들어도 명령대로 멈추거나 풀린다.
   함께하는 동안에는 제자리에 있는 패키지라, 대기하면 플레이어가 멀리 가도 걸어가려 하지 않는다(몸만 묶으면 제자리에서 뛴다)
   아직 원래 자리로 가는 패키지인데 싸움을 구경하던 중이라 바뀌지 않아도 그동안 달려가지 않는다
6. 1.3.0에서 대기시켜 몸이 묶인 채 저장된 도로롱은 불러와 제자리 패키지로 바뀔 때나 다음 명령 때 묶기가 풀린다
   동행하거나 기다리는 동안에는 겁내지 않아 적을 보고 달아나지 않고, 해산하면 원래 값으로 돌아간다
7. 게임을 다시 켜 실제 시간이 0으로 돌아가도 치유가 멈추지 않는다
8. 따라가기가 꺼진 채 불러온 세이브도 다음 거리 검사에서 다시 따라온다.
   그 순간에 대기나 해산 명령이 끼어들면 명령대로 한다
9. 물에 떠 있으면 물살에 흐르더라도 서지 않은 채 치유하고, 뭍에 오르면 다시 서서 치유한다.
   물에 뜬 채 대기하면 물살에 떠내려가지 않고, 다시 동행하거나 해산하면 묶기가 풀린다
그리고 상태 팩션이 ESP, 대화 조건, OAR 설정에서 같은 레코드를 가리키는지 대조한다.
"""

from __future__ import annotations

from itertools import product
import json
from math import sqrt
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
MOD_DIR = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus"
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT), str(ROOT / "tools")]
import package_doro_release as package  # noqa: E402
import rebuild_doro_esp as rebuild  # noqa: E402
from check_doro_tick_robustness import function_body, read_source, strip_comments  # noqa: E402
from papyrus_sim import load_script  # noqa: E402

ACTIVE, WAIT, CHEER, TIRED, TIRELESS = "동행", "대기", "서기", "지침", "쉬지 않기"
KEEP, FREE, HELD, LOOK = "따라가기 걸기", "따라가기 풀기", "묶기", "쳐다보기"
STAY_PACKAGE = "제자리 패키지"
FOLLOW_RADIUS = 48  # 평소 이만큼 가까워지면 멈춘다
OTHERS_RADIUS = 777  # 다른 팔로워 시스템이 건 반경
TIME_SCALE = 20
COWARDLY, FOOLHARDY = 0.0, 4.0  # Confidence. 0은 적을 보면 늘 달아나고 4는 달아나지 않는다


class Item:
    def __init__(self, name: str, food: bool = False, sound: str | None = None):
        self.name, self.food, self.sound = name, food, sound

    def IsFood(self) -> bool:
        return self.food

    def GetUseSound(self) -> str | None:
        return self.sound

    def GetName(self) -> str:
        return self.name


class World:
    """도로롱, 플레이어, 시계를 한데 둔 대역."""

    def __init__(self, health: float = 0.4):
        self.real, self.game, self.health = 100.0, 1.0, health
        self.factions, self.items, self.heals = {ACTIVE}, [], []
        self.distance, self.notices, self.on_join = 100.0, [], lambda faction, joined: None
        self.x, self.speed = 0.0, 0.0
        self.swimming, self.current = False, 0.0  # 물에 떠 있는지, 가만히 있어도 옮기는 물살
        self.follow, self.locked, self.staying, self.looking = FOLLOW_RADIUS, False, False, True
        self.on_measure, self.confidence = lambda: None, FOOLHARDY
        self.package_ready, self.package_events = 0.0, []  # 이때까지는 골라 달라고 해도 패키지가 바뀌지 않는다
        names = {name: self for name in ("Self", "Utility", "Game", "Debug", "Math", "DoroCollision")}
        self.teleport = load_script("DoroAutoTeleport.psc", names)
        self.teleport.update(DoroActiveFaction=ACTIVE, DoroWaitFaction=WAIT)
        self.script = load_script("DoroHealer.psc", names)
        self.script.update(
            DoroActiveFaction=ACTIVE, DoroWaitFaction=WAIT, DoroCheerFaction=CHEER,
            DoroTiredFaction=TIRED, DoroTirelessFaction=TIRELESS, DrinkSound="마시는 소리",
        )
        nothing = lambda *args: None
        self.controller = load_script(
            "DoroFollowerController.psc", {**names, "UnregisterForUpdate": nothing, "RegisterForSingleUpdate": nothing}
        )
        self.controller.update(DoroActiveFaction=ACTIVE, DoroWaitFaction=WAIT)
        for name in ("SetGhost", "SetPlayerTeammate"):
            setattr(self, name, nothing)
        self.health = 1.0  # 다치기 전의 평소 검사 한 번
        self.script["RunHealCheck"]()
        self.pass_time(1)
        self.health = health

    # 시계와 화면
    def GetCurrentRealTime(self): return self.real
    def GetCurrentGameTime(self): return self.game
    def Notification(self, text): self.notices.append(text)
    def GetPlayer(self): return self

    # 도로롱
    def IsInFaction(self, faction): return faction in self.factions
    def RemoveFromFaction(self, faction): self.factions.discard(faction)
    def GetDistance(self, other): return self.distance
    def GetPositionX(self): return self.x
    def GetPositionY(self): return 0.0
    def GetPositionZ(self): return 0.0
    def abs(self, value): return abs(value)
    def sqrt(self, value): return sqrt(value)
    def IsCheering(self): return CHEER in self.factions
    def RefreshFollowMode(self): self.teleport["RefreshFollowMode"]()
    def EndPoses(self, *resume): self.script["EndPoses"](*resume)
    def ResetApproachTracking(self): self.teleport["ResetApproachTracking"]()
    def ForgetGoal(self): self.teleport["ForgetGoal"]()
    def RunTeleportCheck(self): self.teleport["RunTeleportCheck"]()
    def RunHealCheck(self): self.script["RunHealCheck"]()
    def GetCheckInterval(self): return 4.0
    def ApplyCurrentMode(self): self.controller["ApplyCurrentMode"]()
    def SetCharacterCollisionDisabled(self, actor, disabled): return True
    def LiftFootIkHeightLimit(self, actor): return True
    def GetGameSeconds(self): return self.real
    def Is3DLoaded(self): return True
    def IsSwimming(self): return self.swimming
    def GetCombatState(self): return 0

    def SetActorValue(self, name, value):
        if name == "Confidence":
            self.confidence = value

    def GetFormFromFile(self, formid, plugin):
        return STAY_PACKAGE if (formid | 0x01000000, plugin) == (rebuild.DORO_STAY_PACKAGE_FORMID, package.ESP_PATH.name) else None

    def GetCurrentPackage(self): return STAY_PACKAGE if self.staying else "기본 패키지"

    def EvaluatePackage(self):
        """요청만 한다. 전투 직후면 나중에 바뀐다."""
        if self.real >= self.package_ready and self.staying != (ACTIVE in self.factions):
            self.staying = not self.staying
            self.package_events.append(self.GetCurrentPackage())

    def ClearKeepOffsetFromActor(self):
        assert WAIT not in self.factions or self.staying, "제자리 패키지로 바뀌기 전에 풀어서 원래 자리로 달려갑니다"
        self.on_join(FREE, False)
        self.follow = None
        self.on_join(FREE, True)

    @property
    def wants_to_walk(self) -> bool:
        """따라붙기 반경 안이면 멈춘다. 따라가기를 풀면 패키지를 따른다. 제자리 패키지가 아니면 원래 자리로 달려간다."""
        return not self.staying if self.follow is None else self.distance > self.follow

    @property
    def held(self) -> bool:
        return self.locked or not self.wants_to_walk

    def KeepOffsetFromActor(self, target, x, y, z, angle_x, angle_y, angle_z, catch_up, follow):
        self.on_join(KEEP, False)
        self.follow = follow
        self.on_join(KEEP, True)

    def SetDontMove(self, locked):
        self.on_join(HELD, False)
        self.locked = locked
        self.on_join(HELD, True)

    def SetHeadTracking(self, looking):
        self.on_join(LOOK, False)
        self.looking = looking
        self.on_join(LOOK, True)

    def IsInCombat(self): return False
    def GetNumItems(self): return len(self.items)
    def GetNthForm(self, index): return self.items[index]
    def RemoveItem(self, item, count, silent): self.items.remove(item)

    def AddToFaction(self, faction):
        self.on_join(faction, False)
        self.factions.add(faction)
        self.on_join(faction, True)

    def GetItemCount(self, item): return self.items.count(item)

    # 플레이어
    def GetActorValuePercentage(self, name): return self.health

    def GetActorValue(self, name):
        if name != "Health":
            return 0.0
        self.on_measure()
        return self.health * 300

    def RestoreActorValue(self, name, amount):
        assert self.swimming != (CHEER in self.factions), "뭍에서 서 있지 않거나 물에서 선 채 치유했습니다"
        assert ACTIVE in self.factions and WAIT not in self.factions, "명령 뒤에 치유했습니다"
        assert self.swimming or self.held or not self.speed, "움직이는데 치유했습니다"
        assert self.swimming or not self.looking, "치유 포즈에서 플레이어를 올려다봅니다"
        self.heals.append(round(self.real, 2))

    def stop(self, state: str | None) -> None:
        """대기(WAIT)나 해산(None) 명령."""
        self.controller["WaitHere" if state else "DismissFollower"]()

    def obeys(self, state: str | None) -> bool:
        """대기하면 제자리 패키지로 그 자리에 있고, 해산하면 기본 패키지대로 돌아다닌다. 물에 뜬 채 기다릴 때만 묶는다.
        기다리는 동안에만 적을 보고도 달아나지 않는다."""
        calm = self.confidence == (FOOLHARDY if state else COWARDLY)
        anchored = bool(state) and self.swimming
        return self.follow is None and self.locked == anchored and self.staying == bool(state) and self.looking and calm

    def pass_time(self, seconds: float) -> None:
        assert self.looking != self.IsCheering(), "서 있을 때만 쳐다보지 않아야 합니다"
        assert not (self.locked and self.wants_to_walk), "몸만 묶여서 제자리에서 뜁니다"
        assert WAIT not in self.factions or not self.wants_to_walk, "기다리지 않고 원래 자리로 달려갑니다"
        self.real += seconds
        self.x += seconds * (self.speed * (not self.held) + self.current * (not self.locked))
        self.game += seconds * TIME_SCALE / 86400
        if self.package_ready and self.real >= self.package_ready:  # 엔진이 밀린 패키지를 스스로 다시 고른다
            self.package_ready = 0.0
            self.EvaluatePackage()
        while self.package_events:
            self.controller["OnPackageStart"](self.package_events.pop(0))

    def run(self, seconds: float, until=lambda world: False) -> float:
        """컨트롤러의 틱처럼 돌린다. 걸린 시간을 돌려준다."""
        start = self.real
        while self.real - start < seconds and not until(self):
            self.script["RunHealCheck"]()
            interval = self.script["GetCheckInterval"]()
            assert 0.1 <= interval <= 30, f"틱 간격이 범위를 벗어났습니다: {interval}"
            self.pass_time(interval)
        return self.real - start


def pose_comes_first() -> None:
    world = World()
    began = world.real
    world.run(1, until=lambda w: w.heals)
    assert world.heals and 0.6 <= world.heals[0] - began <= 1.0, f"첫 치유 시점 {world.heals}"
    world.run(7)
    gaps = [b - a for a, b in zip(world.heals, world.heals[1:])]
    assert gaps and all(2.9 <= gap <= 3.2 for gap in gaps), f"치유 간격 {gaps}"
    world.health = 1.0
    world.run(4)
    assert CHEER not in world.factions, "치유할 필요가 없는데 서 있습니다"

    for health, distance in ((0.76, 100), (0.0, 100), (0.4, 1300)):
        world = World(health)
        world.distance = distance
        world.run(10)
        assert not world.heals and CHEER not in world.factions, f"치유하면 안 됩니다 {health, distance}"


def stands_in_place() -> None:
    world = World()
    world.speed, began = 18, world.real  # 게임에서 잰 걸음. 이대로 두면 플레이어 곁에 올 때까지 한참 걷는다
    world.run(5, until=lambda w: w.heals)
    assert world.held and world.heals[0] - began <= 1.6, f"걸어오던 도로롱의 첫 치유 {world.heals}"
    world.run(3.5)
    world.follow, count = FOLLOW_RADIUS, len(world.heals)  # 지역 이동 같은 다른 처리가 따라가기를 되돌렸다
    world.run(5, until=lambda w: w.held)
    assert world.held and CHEER in world.factions, "풀린 뒤 다시 세우지 않습니다"
    world.run(5)
    assert len(world.heals) > count, "다시 세운 뒤 치유하지 않습니다"
    world.health = 1.0
    world.run(4, until=lambda w: CHEER not in w.factions)
    assert world.follow == FOLLOW_RADIUS and CHEER not in world.factions, "다 나았는데 세워 두었습니다"


def follows_runner() -> None:
    for speed in (170, 370):  # 속보와 전력 달리기
        world = World()
        world.speed = speed
        world.pass_time(1)
        world.run(20, until=lambda w: w.held or CHEER in w.factions)
        assert not world.held and CHEER not in world.factions, f"달려오는데 세웠습니다 {speed}"
        world.speed, stopped = 0, world.real
        world.run(5, until=lambda w: CHEER in w.factions)
        assert world.real - stopped <= 1.1, f"멈춘 뒤 서기까지 {world.real - stopped:.1f}초"
        world.run(5, until=lambda w: w.heals)
        assert world.heals[0] - stopped <= 1.9, f"멈춘 뒤 첫 치유 {world.heals[0] - stopped:.1f}초"

        world.distance += 200  # 곁에서 움직이는 정도로는 풀지 않는다
        world.run(4, until=lambda w: not w.held)
        assert world.held and CHEER in world.factions, "가까이 있는데 풀었습니다"
        world.distance += 200
        left = world.real
        world.run(5, until=lambda w: CHEER not in w.factions)
        assert world.real - left <= 0.6 and world.follow == FOLLOW_RADIUS, "멀어졌는데 풀어 주지 않습니다"
        world.speed, count = speed, len(world.heals)
        world.run(5)
        assert len(world.heals) == count and not world.held, "쫓아가는데 다시 세웠습니다"
        world.speed, world.distance = 18, 100
        world.run(4)
        assert len(world.heals) > count, "따라잡은 뒤 치유하지 않습니다"


def teleport_leaves_healer_alone() -> None:
    for cheering, distance in product((True, False), (300, 700)):
        world = World()
        world.distance, calls = distance, []
        if cheering:
            world.run(3)
        record = {
            name: (lambda *args, name=name: calls.append(name))
            for name in ("SetDontMove", "SetActorValue", "EvaluatePackage", "MoveTo", "ClearKeepOffsetFromActor",
                         "KeepOffsetFromActor")
        }
        doro = type("Doro", (), {
            **{name: staticmethod(call) for name, call in record.items()},
            **{name: staticmethod(getattr(world, name)) for name in (
                "IsInFaction", "GetDistance", "GetPositionX", "GetPositionY", "IsInCombat", "IsCheering", "GetActorValue")},
            "GetPositionZ": staticmethod(lambda: 0.0), "Is3DLoaded": staticmethod(lambda: True),
            "GetAnimationVariableBool": staticmethod(lambda name: False),
        })()
        world.GetPositionZ = lambda: 0.0
        module = load_script("DoroAutoTeleport.psc", {
            "Self": doro, "Game": world, "Utility": world, "Math": type("Math", (), {"abs": staticmethod(abs), "sqrt": staticmethod(sqrt)}),
            "DoroCollision": type("Native", (), {
                "SetCharacterCollisionDisabled": staticmethod(lambda *_: True), "GetGameSeconds": world.GetCurrentRealTime}),
        })
        module.update(DoroActiveFaction=ACTIVE, DoroWaitFaction=WAIT)
        for _ in range(10):
            world.real += 4.0
            module["RunTeleportCheck"]()
        assert bool(calls) != cheering, f"치유 중 {cheering}, 거리 {distance}: 순간이동 모듈의 호출 {calls[:4]}"


def follows_after_load() -> None:
    for distance in (150, 300, 700):
        world = World(1.0)
        world.distance, world.follow = distance, None  # 몸을 움직이는 대기 동작 중에 저장했다가 불러온 상태
        world.controller["OnUpdate"]()
        assert world.wants_to_walk and not world.held, f"불러온 뒤 따라오지 않습니다. 거리 {distance}"

    for change, stop, moment in product((HELD, KEEP), (WAIT, None), (False, True)):
        world = World(1.0)
        world.distance = 300
        world.controller["HealDueTime"] = world.real + 2  # 치유 검사가 함께 돌면 그쪽이 명령대로 되돌려 준다

        def command(event, done, world=world, change=change, stop=stop, moment=moment) -> None:
            """거리 검사가 따라가기를 다시 거는 순간에 명령이 끼어든다."""
            if (event, done) == (change, moment):
                world.on_join = lambda event, done: None
                world.stop(stop)

        world.on_join = command
        world.controller["OnUpdate"]()
        assert not world.script["IsActiveFollower"](), "명령이 끼어들지 않았습니다"
        assert world.obeys(stop), f"따라가기를 다시 거는 순간의 명령 {change, stop, moment}"


def heals_afloat() -> None:
    for current in (0, 70, 200):
        world = World()
        world.swimming, world.current, began = True, current, world.real
        world.run(14)
        gaps = [b - a for a, b in zip(world.heals, world.heals[1:])]
        assert world.heals and world.heals[0] - began <= 2.1, f"물살 {current}: 떠 있는 도로롱의 첫 치유 {world.heals}"
        assert gaps and all(2.9 <= gap <= 3.2 for gap in gaps), f"물살 {current}: 떠 있는 동안의 치유 간격 {gaps}"
        assert CHEER not in world.factions and world.follow == FOLLOW_RADIUS, "물에서 섰습니다"

        world.swimming, world.current, count = False, 0, len(world.heals)
        world.run(5, until=lambda w: len(w.heals) > count)
        assert CHEER in world.factions and len(world.heals) > count, "뭍에 올랐는데 서서 치유하지 않습니다"
        world.swimming, world.current = True, current  # 서 있던 자리가 물에 잠겼다
        world.run(4)
        assert CHEER not in world.factions and world.follow == FOLLOW_RADIUS, "물에 떴는데 선 채로 묶어 두었습니다"

    world = World()
    world.swimming, world.current = True, 70
    world.run(60, until=lambda w: TIRED in w.factions)
    assert len(world.heals) == 6, f"물에서 지치기까지 치유 {len(world.heals)}번"

    world = World()
    world.swimming, world.current = True, 70
    world.run(60, until=lambda w: len(w.heals) == 5)
    world.controller["WaitHere"]()  # 물에서 치유하다 기다린 시간도 쉰 것으로 친다
    world.pass_time(200)
    world.controller["StartFollowing"]()
    count = len(world.heals)
    world.run(60, until=lambda w: TIRED in w.factions)
    assert len(world.heals) - count == 6, f"푹 쉰 뒤 지치기까지 치유 {len(world.heals) - count}번"


def waits_afloat() -> None:
    for delay, stop in product((0, 2), (WAIT, None)):
        world = World(health=1.0)
        world.staying, world.package_ready = delay == 0, world.real + delay  # 갓 영입해 패키지가 늦게 바뀌는 때도 본다
        world.swimming, world.current = True, 70
        world.stop(stop)
        place = world.x
        for _ in range(100):
            world.pass_time(0.1)
        assert world.obeys(stop), f"물에서 내린 명령대로 하지 않습니다 {delay, stop}"
        assert (world.x == place) == bool(stop), f"물살에 떠내려갑니다 {delay, stop}"
        world.controller["StartFollowing"]()
        assert world.follow == FOLLOW_RADIUS and not world.locked, f"물에서 기다린 뒤 다시 따라오지 않습니다 {delay, stop}"

    world = World(health=1.0)
    world.swimming, world.current = True, 70
    world.stop(WAIT)
    world.stop(None)
    assert not world.locked, "물에서 기다리다 해산했는데 묶여 있습니다"


def gets_tired_and_rests() -> None:
    world = World()
    world.run(60, until=lambda w: TIRED in w.factions)
    assert len(world.heals) == 6 and CHEER not in world.factions, f"지치기 전 치유 {world.heals}"
    rest = world.run(200, until=lambda w: TIRED not in w.factions)
    assert 55 <= rest <= 66, f"쉰 시간 {rest}"
    world.run(60, until=lambda w: TIRED in w.factions)
    assert len(world.heals) in (9, 10), f"반만 쉬고 난 뒤의 치유 {len(world.heals) - 6}번"
    world.game += 1 / 24  # 한 시간 기다리기
    world.run(60, until=lambda w: len(w.heals) > 15)
    before = len(world.heals)
    assert before >= 15, f"한 시간 쉬었는데 기운이 다 차지 않았습니다 {before}"


def eats_one_snack() -> None:
    world = World()
    apple = Item("사과", food=True, sound="먹는 소리")
    others = [Item("벌꿀술", food=True, sound="마시는 소리"), Item("독약", sound="바르는 소리")]
    world.items = [apple, apple, *others]
    world.run(60, until=lambda w: TIRED in w.factions)
    assert world.items.count(apple) == 2, "지치기 전에 먹었습니다"
    rest = world.run(60, until=lambda w: TIRED not in w.factions)
    assert rest <= 3 and world.items == [apple, *others], f"간식 {rest} {len(world.items)}"
    assert any("사과" in notice for notice in world.notices), world.notices
    world.run(60, until=lambda w: TIRED in w.factions)
    assert len(world.heals) == 12, f"간식을 먹고 기운이 다 차지 않았습니다 {len(world.heals)}"


def tireless_never_rests() -> None:
    world = World()
    world.run(60, until=lambda w: len(w.heals) == 6)
    world.script["SetTireless"](True)
    world.run(10, until=lambda w: TIRED in w.factions)
    assert TIRED not in world.factions, "쉬지 않기로 바꿨는데 지쳤습니다"

    world = World()
    world.run(60, until=lambda w: TIRED in w.factions)
    world.script["SetTireless"](True)
    world.run(60)
    assert TIRED not in world.factions and len(world.heals) >= 24, f"쉬지 않기 {len(world.heals)}"
    world.script["SetTireless"](False)
    world.run(60, until=lambda w: TIRED in w.factions)
    assert TIRED in world.factions, "되돌린 뒤에 지치지 않습니다"


def stops_cleanly() -> None:
    for state, stop, moment in product((LOOK, CHEER, KEEP, TIRED), (WAIT, None), (False, True)):
        world = World()

        def command(faction, joined, world=world, state=state, stop=stop, moment=moment) -> None:
            """검사가 따라가기를 바꾸거나 자세 팩션을 넣기 직전이나 직후에 대기나 해산 명령이 끼어든다."""
            if (faction, joined) == (state, moment):
                world.on_join = lambda faction, joined: None
                world.stop(stop)

        world.on_join = command
        world.run(60, until=lambda w: not w.script["IsActiveFollower"]())
        assert not world.script["IsActiveFollower"](), "명령이 끼어들지 않았습니다"
        assert not world.factions & {CHEER, TIRED}, f"명령 뒤에 자세가 남았습니다 {state, stop, moment}"
        assert world.obeys(stop), f"명령대로 멈추거나 풀리지 않습니다 {state, stop, moment}"

    for change, stop, moment in product((LOOK, HELD, KEEP), (WAIT, None), (False, True)):
        world = World()
        world.run(5, until=lambda w: w.heals)
        world.health = 1.0

        def command(event, done, world=world, change=change, stop=stop, moment=moment) -> None:
            """다 나아서 풀어 주는 순간에 명령이 끼어든다."""
            if (event, done) == (change, moment):
                world.on_join = lambda event, done: None
                world.stop(stop)

        world.on_join = command
        world.run(5, until=lambda w: not w.script["IsActiveFollower"]())
        assert not world.script["IsActiveFollower"](), "명령이 끼어들지 않았습니다"
        assert world.obeys(stop), f"풀어 주는 순간의 명령 {change, stop, moment}"

    for stop in (WAIT, None):
        world = World()
        world.on_measure = lambda world=world, stop=stop: world.stop(stop)
        world.run(60, until=lambda w: not w.script["IsActiveFollower"]())
        assert not world.heals and CHEER not in world.factions, f"치유량을 재는 동안 온 명령 {stop}"


def waiting_does_not_skip_rest() -> None:
    for stop, (pause, low, high) in product((WAIT, None), ((5, 55, 66), (180, 180, 182))):
        world = World()
        world.run(60, until=lambda w: TIRED in w.factions)
        tired_at = world.real
        world.stop(stop)
        assert TIRED not in world.factions, "명령 뒤에 엎드린 자세가 남았습니다"
        assert world.obeys(stop), f"명령대로 멈추거나 풀리지 않습니다 {stop}"
        world.pass_time(pause)
        world.controller["StartFollowing"]()
        assert world.follow == FOLLOW_RADIUS and not world.locked, "다시 동행했는데 따라가지 않습니다"
        assert world.confidence == FOOLHARDY, "동행 중에 적을 보면 달아납니다"
        world.run(1)
        assert (TIRED in world.factions) == (pause < low), f"{stop} {pause}초 뒤 다시 동행했을 때의 자세"
        world.run(120, until=lambda w: len(w.heals) > 6)
        rest = world.heals[6] - tired_at
        assert low <= rest <= high, f"{stop} {pause}초 뒤 다시 치유 {rest:.1f}초"


def waits_without_package_change() -> None:
    for start in ("StartFollowing", "ApplyCurrentMode"):  # 다시 동행했을 때와 불러왔을 때
        world = World(health=1.0)
        world.controller[start]()
        world.pass_time(1)
        assert world.staying and world.follow == FOLLOW_RADIUS, f"동행 중인데 원래 자리로 가려 합니다 {start}"
        world.package_ready = float("inf")  # 싸움이 이어져 패키지를 바꿀 수 없다
        world.stop(WAIT)
        assert world.obeys(WAIT), f"패키지가 바뀌어야만 기다립니다 {start}"
        world.controller["StartFollowing"]()
        assert world.follow == FOLLOW_RADIUS and world.staying, "다시 따라오지 않습니다"


def waits_through_late_package() -> None:
    for delay, distance in product((0, 0.5, 2, 10), (50, 800)):
        world = World(health=1.0)
        world.distance, world.speed, world.package_ready = distance, 240, world.real + delay
        world.stop(WAIT)
        start = world.x
        for _ in range(round(delay * 10) + 5):
            world.pass_time(0.1)
        assert world.x == start and world.obeys(WAIT), f"패키지가 {delay}초 늦게 바뀔 때의 대기 {distance}"

    for resume_after in (0.5, 2.5):  # 바뀌기 전과 뒤에 다시 동행한다
        world = World(health=1.0)
        world.package_ready = world.real + 2
        world.stop(WAIT)
        world.pass_time(resume_after)
        world.controller["StartFollowing"]()
        world.pass_time(3)
        assert world.follow == FOLLOW_RADIUS, "늦게 바뀐 패키지 때문에 다시 동행해도 따라가지 않습니다"

    for event, moment in product((HELD, FREE), (False, True)):
        world = World(health=1.0)
        world.package_ready = world.real + 2
        world.stop(WAIT)

        def command(happened, done, world=world, event=event, moment=moment) -> None:
            """패키지가 바뀌어 마무리하는 도중에 동행 명령이 끼어든다."""
            if (happened, done) == (event, moment):
                world.on_join = lambda happened, done: None
                world.controller["StartFollowing"]()

        world.on_join = command
        world.pass_time(3)
        assert WAIT not in world.factions, "명령이 끼어들지 않았습니다"
        assert world.follow == FOLLOW_RADIUS, f"마무리 도중의 동행 명령 {event, moment}"


def frees_locked_saves() -> None:
    commands = (("OnPackageStart", WAIT), ("ApplyCurrentMode", WAIT), ("StartFollowing", ACTIVE), ("DismissFollower", None))
    for command, state in commands:
        world = World(health=1.0)
        world.factions.add(WAIT)
        world.follow, world.locked, world.confidence = None, True, COWARDLY  # 1.3.0의 대기
        world.EvaluatePackage()  # 불러오면 엔진이 제자리 패키지를 고르고 OnPackageStart를 보낸다
        world.controller[command](*[STAY_PACKAGE] * (command == "OnPackageStart"))
        if state == ACTIVE:
            assert world.follow == FOLLOW_RADIUS and not world.locked, "옛 대기를 풀어도 묶여 있습니다"
        else:
            assert world.obeys(state), f"옛 대기가 묶이거나 달아나는 채로 남습니다 {command}"


def survives_new_session() -> None:
    world = World()
    world.real = 50000.0
    world.run(60, until=lambda w: TIRED in w.factions)
    world.real = 5.0  # 게임을 다시 켬
    rest = world.run(200, until=lambda w: TIRED not in w.factions)
    assert rest <= 66, f"다시 켠 뒤 쉰 시간 {rest}"
    world.run(10, until=lambda w: len(w.heals) > 6)
    assert len(world.heals) > 6, "다시 켠 뒤 치유가 멈췄습니다"


def controller_ends_poses() -> None:
    for pose, end in product((CHEER, TIRED), ("ApplyCurrentMode", "StopTicking")):
        for state in (WAIT, None):
            world = World()
            world.run(60, until=lambda w: pose in w.factions)
            world.factions = world.factions | {WAIT} if state else world.factions - {ACTIVE}
            world.controller[end]()
            assert not world.factions & {CHEER, TIRED}, f"{end}가 자세를 끝내지 않습니다 {pose, state}"

    world = World()  # 구 상태를 이전하지 못하면 동행 중에도 틱을 멈춘다
    world.run(60, until=lambda w: CHEER in w.factions)
    world.controller["StopTicking"]()
    assert CHEER not in world.factions and world.follow == FOLLOW_RADIUS, "틱을 멈추면서 세워 둔 도로롱을 풀어 주지 않습니다"


def leaves_others_follow() -> None:
    """다른 팔로워 시스템이 데려가면 자세와 우리가 걸어 둔 따라가기를 한 번 거둔다. 그 뒤에 그 시스템이 건 것은 그대로 둔다."""
    for pose, locked, event in product((None, CHEER, TIRED), (False, True), ("OnUpdate", "OnLoad", "OnCellAttach")):
        world = World()
        world.run(60, until=lambda w: pose is None or pose in w.factions)
        world.controller["ScheduleTick"](1.0)
        assert world.follow, "따라가던 도로롱이어야 합니다"
        world.controller["HasManagedHumanFollowerState"] = lambda: True
        world.locked = locked
        world.controller[event]()
        assert not world.factions & {CHEER, TIRED} and world.looking, f"데려간 뒤에도 자세가 남았습니다 {pose, event}"
        assert world.follow is None, f"데려간 뒤에도 우리가 건 따라가기가 남았습니다 {pose, event}"
        world.follow = OTHERS_RADIUS
        for later in ("OnUpdate", "OnLoad", "OnCellAttach", "OnDoroBlocked", "OnDoroGameLoaded"):
            world.controller[later]()
        assert (world.follow, world.locked) == (OTHERS_RADIUS, locked), f"다른 시스템의 따라가기를 바꿨습니다 {pose, locked, event}"


def limbs_raised_before_healing() -> None:
    body = function_body(
        strip_comments(read_source("DoroFollowerController.psc")), "Event OnUpdate()"
    )
    steps = [body.index(call) for call in ("RunTeleportCheck()", "EnsureRaisedLimbs()", "RunHealCheck()")]
    assert steps == sorted(steps), "순간이동 뒤, 치유 전에 손발 높이 한계를 풀지 않습니다"


def factions_line_up() -> None:
    entries = rebuild.scan_plugin((MOD_DIR / "AE_StellarBlade_Doro.esp").read_bytes())["record_entries"]
    names = {
        formid & 0xFFF: dict(rebuild.parse_subrecords_strict(payload))[b"EDID"].rstrip(b"\0").decode()
        for signature, formid, payload, _ in entries
        if signature == b"FACT"
    }
    layers = {"Doro": None, "DoroStartle": None, "DoroTired": "DoroTiredFaction", "DoroCheer": "DoroCheerFaction"}
    priorities = []
    for submod, faction in layers.items():
        path = MOD_DIR / package.OAR_MOD_DIR / submod / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        used = [names.get(int(c["Faction"]["formID"], 16)) for c in config["conditions"] if "Faction" in c]
        assert used == ([faction] if faction else []), f"{submod}의 OAR 팩션 {used}"
        assert config.get("interruptible"), f"{submod}가 재생 중에 자세를 바꾸지 못합니다"
        priorities.append(config["priority"])
    assert priorities == sorted(set(priorities)), f"우선순위 {dict(zip(layers, priorities))}"

    choices = {}
    for signature, formid, payload, _ in entries:
        if formid in (rebuild.DORO_TIRELESS_INFO_FORMID, rebuild.DORO_REST_INFO_FORMID):
            fields = rebuild.parse_subrecords_strict(payload)
            assert any(sig == b"VMAD" and b"DoroCommandToggleRest" in data for sig, data in fields)
            for data in (data for sig, data in fields if sig == b"CTDA"):
                value, _, faction = struct.unpack_from("<fII", data, 4)
                if faction == rebuild.DORO_TIRELESS_FACTION_FORMID:
                    choices[formid] = value
    assert choices == {
        rebuild.DORO_TIRELESS_INFO_FORMID: 0.0, rebuild.DORO_REST_INFO_FORMID: 1.0
    }, f"쉬지 않기 대화 조건 {choices}"


CHECKS = (
    pose_comes_first, stands_in_place, follows_runner, teleport_leaves_healer_alone, heals_afloat, waits_afloat,
    gets_tired_and_rests, eats_one_snack, tireless_never_rests,
    follows_after_load, stops_cleanly, waiting_does_not_skip_rest, waits_without_package_change, waits_through_late_package, frees_locked_saves, survives_new_session, controller_ends_poses,
    leaves_others_follow, limbs_raised_before_healing, factions_line_up,
)


def main() -> int:
    failures = []
    for check in CHECKS:
        try:
            check()
        except AssertionError as error:
            failures.append(f"{check.__name__}: {error}")
    if failures:
        print("FAIL: 기운 치유\n" + "\n".join(f"- {failure}" for failure in failures))
        return 1
    print(f"PASS: 기운 치유 확인 {len(CHECKS)}가지")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
