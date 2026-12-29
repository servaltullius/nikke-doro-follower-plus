"""막힌 도로롱이 플레이어 곁으로 돌아오는지 확인한다.

DoroFollowerController.psc와 DoroAutoTeleport.psc를 파이썬으로 옮겨(papyrus_sim.py) 벽이 있는 가상 세계에서
컨트롤러의 틱째로 돌린다. 따라가기 요청은 플레이어에게 곧장 가다 벽에 막히고, 길을 찾는 패키지는 벽을 돌아간다.
1. 벽에 막히면 플레이어가 얼마나 떨어져 서 있든 벽을 돌아 걸어온다. 순간이동하지 않는다
2. 돌아갈 길이 없으면 멈춰 있든 헤매고 있든 순간이동한다. 순간이동해도 곁에 서지 못하는 자리면 한 번만 하고, 플레이어가 옮겨 가면 다시 한다
3. 잘 따라오는 도로롱은 플레이어와의 거리가 일정해도 막힌 것으로 보지 않는다
4. 잠깐 멈춰 서는 대기 동작, 치유 자세, 조금 높은 곳에 있는 플레이어는 순간이동할 까닭이 아니다
5. 길을 찾아오거나 순간이동하는 도중 언제 대기나 해산을 시켜도 그 자리에서 명령대로 하고, 다시 동행하면 처음부터 따라온다
6. 막힌 곳을 벗어났는데 플레이어가 계속 달아나면 빠른 평소 따라가기로 돌아간다
7. 게임이 느려 검사 한 번에 오래 걸려도 검사 간격은 밀리지 않고, 곁에 있으면 드물게 검사한다
8. 전투 상태가 바뀔 때처럼 검사가 잇달아 돌아도 막힘을 잘못 세지 않는다
9. 대기 동작을 마치고 막 출발한 도로롱은 막힌 것으로 보지 않는다
10. DLL이 알려 오면 1초 안에 길을 찾기 시작한다. 검사 도중 언제 알려 와도 돌아온다
11. 시간을 느리게 하는 외침이나 연출 도중에는 그만큼 천천히 판정한다. 검사 사이에 빠르기가 바뀌어도 같다
12. 다른 팔로워 시스템이 데려간 도로롱은 우리가 건 따라가기만 거두고 건드리지 않는다
13. 길을 찾아 나섰다가 다시 걸려도 오래 서 있지 않는다. 걸렸다가 스스로 빠져나오거나 다가오고 있으면 끝까지 걸어온다
DLL의 알림이 있을 때와 없을 때(DLL이 모르는 게임 버전)를 모두 돌린다. 알리는 규칙은 StallWatch.h의 값으로 흉내 낸다.
그리고 스크립트가 쓰는 액터 값과 거리가 ESP의 길 찾기 패키지와 맞는지 대조한다.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from math import dist, hypot, inf, sin, sqrt
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT)]
import rebuild_doro_esp as rebuild  # noqa: E402
from papyrus_sim import load_script  # noqa: E402

ACTIVE, WAIT = "동행", "대기"
DETOUR, STAY, HOME = "길 찾기 패키지", "제자리 패키지", "기본 패키지"
RUN, CATCH_UP = 240.0, 630.0  # 평소 달리기와 1.3.3의 빨리 따라오기 (초당 유닛)
SPEED_UP = 240.0  # 서 있다가 출발하면 1초쯤 걸려 평소 속도가 된다 (게임에서 잰 값)
SET_OFF = 0.3  # 대기 동작이 끝나고 발을 떼기까지 (게임에서 잰 값)
STEP = 0.05
WALL = 100.0  # x가 0인 곳에 y가 -WALL부터 WALL까지 막혀 있다
NEAR, FAR = rebuild.DETOUR_PACKAGE_RADII
STALL_WATCH = (ROOT / "skse/DoroCollision/src/StallWatch.h").read_text(encoding="utf-8")
PROGRESS, PATIENCE, REMINDER = (
    float(re.search(rf"{name} = ([\d.]+)", STALL_WATCH)[1]) for name in ("kProgress", "kPatience", "kReminder"))


class Player:
    def __init__(self, x: float, y: float = 0.0, z: float = 0.0):
        self.x, self.y, self.z, self.fighting = x, y, z, False

    def GetPositionX(self): return self.x
    def GetPositionY(self): return self.y
    def GetPositionZ(self): return self.z
    def IsInCombat(self): return self.fighting


class Spy:
    """게임 함수를 부를 때마다 world.on_native에 알린다. 게임에서는 부를 때마다 한 프레임씩 기다려 그 사이에 명령이 끼어든다."""

    def __init__(self, world: "World", target: object):
        self.world, self.target = world, target

    def __getattr__(self, name):
        value = getattr(self.target, name)
        if not callable(value):
            return value

        def call(*args):
            self.world.on_native(name)
            result = value(*args)
            return Spy(self.world, result) if isinstance(result, Player) else result
        return call


class World:
    """도로롱과 게임을 한데 둔 대역. 벽 왼쪽에 있는 도로롱을 오른쪽의 플레이어에게 가게 한다."""

    reported = False  # DLL이 막힌 것을 알려 주는지

    def __init__(self, player: Player, x: float = -1.0, wall: float = WALL, way: float | None = WALL + 60):
        self.player, self.x, self.y, self.z = player, x, 0.0, 0.0
        self.wall, self.way = wall, way  # way는 벽을 돌아가는 모퉁이의 y. None이면 돌아갈 길이 없다
        self.now, self.due, self.factions = 100.0, inf, {ACTIVE}
        self.scale, self.played, self.owed = 1.0, 0.0, 0.0  # 게임이 흐르는 빠르기, 게임에서 흐른 시간, 아직 흐르지 않은 몫
        self.follow, self.package, self.value, self.moving = None, STAY, 0.0, False
        self.frozen, self.cheering, self.drop = 0.0, False, None
        self.ready = 0.0  # 이때까지는 명령을 받고도 아직 출발하지 않는다
        self.pace = 0.0  # 지금 속도
        self.wiggle = 0.0  # 벽에 몸을 대고 뛰는 동안 앞뒤로 꿈틀거리는 거리
        self.ledge = 0.0  # 플레이어가 속이 찬 단 위에 있으면, 도로롱은 옆면에 막혀 이보다 가까이 가지 못한다
        self.detour_pace = RUN  # 길이 구불구불하면 이보다 천천히 나아간다
        self.wander = 0.0  # 돌아갈 길이 없을 때 벽을 따라 헤매는 속도
        self.snags = []  # 길을 찾아가다 걸리는 곳의 y와 걸려 있는 시간
        self.caught = None  # 걸린 때
        self.teleports, self.detours, self.reach = [], 0, inf
        self.stall = None  # DLL이 다음에 알릴 때와 지켜보기 시작한 자리
        self.lag, self.spent, self.checks = 0.0, 0.0, []  # 틱 하나를 처리하는 데 걸리는 시간, 이번 틱에 쓴 시간, 검사한 때
        self.on_call = self.on_native = lambda name: None
        names = {name: self for name in ("Self", "Utility", "Game", "Debug", "Math", "DoroCollision")}
        self.teleport = load_script("DoroAutoTeleport.psc", {name: Spy(self, self) for name in names})
        self.teleport.update(DoroActiveFaction=ACTIVE, DoroWaitFaction=WAIT)
        self.controller = load_script("DoroFollowerController.psc", {
            **names, "UnregisterForUpdate": self.stop_timer, "RegisterForSingleUpdate": self.start_timer})
        self.controller.update(DoroActiveFaction=ACTIVE, DoroWaitFaction=WAIT)
        self.command("StartFollowing")

    def __getattr__(self, name):
        if name in ("SetGhost", "SetPlayerTeammate", "SetDontMove", "EndPoses", "RunHealCheck", "Notification",
                    "SetCharacterCollisionDisabled", "LiftFootIkHeightLimit"):
            return lambda *args: True
        raise AttributeError(name)

    # 시계
    def stop_timer(self): self.due = inf
    def start_timer(self, seconds): self.due = self.now + self.spent + seconds
    def GetCurrentRealTime(self): return self.now + self.spent
    def GetGameSeconds(self): return 50.0 + self.played + self.spent * self.scale
    def abs(self, value): return abs(value)
    def sqrt(self, value): return sqrt(value)

    # 도로롱
    def GetPlayer(self): return self.player
    def IsInFaction(self, faction): return faction in self.factions
    def AddToFaction(self, faction): self.factions.add(faction)
    def RemoveFromFaction(self, faction): self.factions.discard(faction)
    def IsInCombat(self): return False
    def IsSwimming(self): return False
    def GetCombatState(self): return 0
    def Is3DLoaded(self): return True
    def IsCheering(self): return self.cheering
    def GetPositionX(self): return self.x
    def GetPositionY(self): return self.y
    def GetPositionZ(self): return self.z
    def GetDistance(self, other): return dist((self.x, self.y, self.z), (other.x, other.y, other.z))
    def GetCheckInterval(self): return self.teleport["GetCheckInterval"]()

    def RunTeleportCheck(self):
        self.checks.append(self.now)
        self.teleport["RunTeleportCheck"]()
        self.spent = self.lag

    def HandleBlocked(self): return self.teleport["HandleBlocked"]()
    def ResetApproachTracking(self): self.teleport["ResetApproachTracking"]()
    def ForgetGoal(self): self.teleport["ForgetGoal"]()
    def GetCurrentPackage(self): return self.package

    def GetFormFromFile(self, formid, plugin):
        return STAY if formid | 0x01000000 == rebuild.DORO_STAY_PACKAGE_FORMID else None

    def GetActorValue(self, name): return self.value if name == "Variable05" else 0.0
    def GetAnimationVariableBool(self, name): return name == "bAnimationDriven" and self.now < self.frozen

    def SetActorValue(self, name, value):
        if name == "Variable05":
            self.on_call(name)
            self.detours += value > self.value
            self.value = value

    def EvaluatePackage(self):
        self.on_call("EvaluatePackage")
        following = ACTIVE in self.factions and WAIT not in self.factions
        self.package = DETOUR if following and self.value == 1.0 else STAY if ACTIVE in self.factions else HOME

    def KeepOffsetFromActor(self, target, x, y, z, angle_x, angle_y, angle_z, catch_up, follow):
        self.on_call("KeepOffsetFromActor")
        self.follow = (catch_up, follow)

    def ClearKeepOffsetFromActor(self):
        self.on_call("ClearKeepOffsetFromActor")
        self.follow = None

    def MoveTo(self, target, x, y, z, match):
        self.teleports.append(self.now)
        self.x, self.y, self.z = target.x + x, target.y + y, target.z
        if self.drop:  # 플레이어가 선 바위에 설 자리가 없어 옆으로 떨어진다
            self.x, self.y, self.z = target.x + self.drop, target.y, 0.0

    # 게임
    @property
    def gap(self) -> float:
        return hypot(self.x - self.player.x, self.y - self.player.y)

    def walk(self) -> None:
        # 게임에서 재 보니 따라가기는 높이까지 넣은 거리로, 패키지는 수평 거리로 멈출 때를 정한다
        if self.follow:
            (far, near), away = self.follow, self.GetDistance(self.player)
        elif self.package == DETOUR:
            near, far, away = NEAR, FAR, self.gap
        else:
            self.moving, self.pace = False, 0.0
            return
        if away > far or away <= near:
            self.moving = away > far
        if not self.moving or self.now < max(self.frozen + SET_OFF, self.ready):
            self.pace = 0.0
            return
        goal, speed = (self.player.x, self.player.y), RUN
        crossing = (self.x < 0) != (self.player.x < 0)
        if self.follow:
            speed = min(CATCH_UP, max(RUN, RUN * self.gap / 180))
        else:
            speed = self.detour_pace
        if crossing and not self.follow:
            if self.way is None:
                self.y += self.wander * STEP
                return
            if self.y < self.way:
                goal = (self.x, self.way)
            if self.snags and self.y >= self.snags[0][0]:
                self.caught = self.caught or self.now
                if self.now - self.caught < self.snags[0][1]:
                    self.pace = 0.0
                    return
                self.snags, self.caught = self.snags[1:], None
        self.pace = speed = min(speed, self.pace + SPEED_UP * STEP)
        length = max(dist(goal, (self.x, self.y)), 1e-6)
        x = self.x + (goal[0] - self.x) * min(1, speed * STEP / length)
        y = self.y + (goal[1] - self.y) * min(1, speed * STEP / length)
        if (x < 0) != (self.x < 0) and abs(y) <= self.wall:
            self.pace = 0.0  # 벽에 몸을 대고 제자리에서 뛴다
            self.x = -1.0 - self.wiggle * abs(sin(self.now * 1.9))
            return
        if dist((x, y), (self.player.x, self.player.y)) < min(self.ledge, self.gap):
            self.pace = 0.0
            return
        self.x, self.y = x, y

    def watch(self) -> None:
        """따라붙는 반경 밖에서 걷는데도 PATIENCE초 동안 PROGRESS만큼 나아가지 못하면 알리고, 그대로면 REMINDER초마다 다시 알린다. main.cpp의 ShouldAdvance와 StallWatch"""
        advances = (self.follow and self.moving and self.now >= max(self.frozen + SET_OFF, self.ready)
                    and self.GetDistance(self.player) > self.follow[0] and self.gap > self.follow[1])
        if not advances:
            self.stall = None
        elif self.stall is None or dist(self.stall[1], (self.x, self.y)) > PROGRESS:
            self.stall = (self.played + PATIENCE, (self.x, self.y))
        elif self.played >= self.stall[0]:
            self.stall = (self.played + REMINDER, self.stall[1])
            self.controller["OnDoroBlocked"]()

    def run(self, seconds: float, each=lambda: None) -> "World":
        end = self.now + seconds
        while self.now < end:
            self.now += STEP
            each()
            self.owed += self.scale
            if self.owed >= 1 - 1e-9:  # 느리면 여러 번에 한 번만 움직인다. 타이머와 시계는 그대로 간다
                self.owed -= 1
                self.played += STEP
                self.walk()
                if self.reported:
                    self.watch()
            if self.now >= self.due:
                self.due = inf
                self.controller["OnUpdate"]()
                self.spent = 0.0
            if self.gap <= 120 and self.reach == inf:
                self.reach = self.now - 100
        return self

    def run_until(self, done) -> None:
        end = self.now + 60
        while not done():
            assert self.now < end, f"60초가 지나도 시험할 상황이 되지 않았습니다. 순간이동 {len(self.teleports)}번, 길 찾기 {self.detours}번"
            self.run(STEP)

    def command(self, name: str) -> None:
        self.controller[name]()


def walks_around_a_wall() -> None:
    # 막힌 것을 알아채는 데 길면 5.2초(남은 간격 2초, 멈춘 간격 2초, 한 번 더 보는 1.2초) 걸리고,
    # 가까운 모퉁이는 5초, 먼 모퉁이는 7초쯤 걸어야 한다.
    # 전투 중에는 900 넘게 벌어지면 막히지 않아도 순간이동하므로 그 안에서 본다
    near = product([(WALL + 60, 11)], (130, 200, 440, 590, 700))
    far = product([(750.0, 14)], (130, 200, 440))
    # 게임에서 걸린 도로롱이 2초 사이에 움직인 거리는 100번 중 99번 39 안이었다
    for ((way, limit), away), start, fighting, wiggle in product(
            [*near, *far], (0.3, 1.1, 1.9, 2.7, 3.5, 4.3), (False, True), (0.0, 40.0)):
        world = World(Player(-60.0), way=way)  # 곁에 있던 플레이어가 틱 사이의 아무 때나 벽 너머로 간다
        world.player.fighting, world.wiggle = fighting, wiggle
        world.run(start)
        world.player.x, world.reach, left = float(away), inf, world.now - 100
        if World.reported:  # DLL은 0.6초 만에 알아챈다. 40씩 꿈틀거리면 한 번 꿈틀거리는 1.7초까지 걸린다
            limit -= 3 if wiggle else 4
        world.run(20)
        case = f"모퉁이 {way:.0f}, 플레이어 {away} 앞, 전투 {fighting}, 꿈틀 {wiggle:.0f}"
        assert not world.teleports, f"{case}: 돌아올 수 있는데 순간이동했습니다"
        assert world.gap <= 120, f"{case}: 벽을 돌아오지 못했습니다. 거리 {world.gap:.0f}"
        assert world.reach - left <= limit, f"{case}: 돌아오는 데 {world.reach - left:.1f}초 걸렸습니다"
        world.run(5)
        assert world.follow and world.value == 0, f"{case}: 도착한 뒤 평소 따라가기로 돌아가지 않았습니다"

    # 플레이어가 탁자 높이의 단 위에 있고, 단 앞에 벽이 있다. 수평으로는 가까워도 곁에 온 것이 아니다
    for away, height, fighting in product((100, 119), (100, 130, 155), (False, True)):
        world = World(Player(float(away), z=float(height)), x=-200.0)
        world.player.fighting = fighting
        world.run(25)
        case = f"벽 너머 {away} 앞, 높이 {height}, 전투 {fighting}"
        assert world.x > 0 and not world.teleports, f"{case}: 벽을 돌아오지 못했습니다. 순간이동 {len(world.teleports)}번"
        world.run(40)
        assert world.x > 0 and not world.teleports and world.detours == 1, f"{case}: 바로 아래에서 길을 {world.detours}번 찾았습니다"

    world = World(Player(400.0, z=130.0), x=290.0)  # 다른 단 위에 있던 플레이어가 벽 앞의 단으로 옮겨 갔다
    world.ledge = 70.0
    world.run(40)
    assert world.detours == 1, "단의 옆면에 막혔는데 올라갈 길을 찾지 않았습니다"
    world.player.x, world.x, world.ledge = 119.0, -200.0, 0.0
    world.run(25)
    assert world.x > 0 and not world.teleports, "옮겨 간 자리에서는 바로 아래의 벽을 돌아오지 못했습니다"


def teleports_without_a_way() -> None:
    for away, fighting in product((130, 200, 440, 590, 700), (False, True)):
        world = World(Player(float(away)), way=None)
        world.player.fighting = fighting
        world.run(40)
        # 알아채는 데 DLL이 알리면 1.5초, 아니면 5.2초(walks_around_a_wall). 길이 없는 것은 1.2초씩 세 번 보고 안다
        limit = (1.5 if world.reported else 5.2) + 3 * 1.2 + 1.0
        case = f"플레이어 {away} 앞, 전투 {fighting}"
        assert len(world.teleports) == 1 and world.gap <= 120, f"{case}: 순간이동 {len(world.teleports)}번"
        assert world.teleports[0] - 100 <= limit, f"{case}: {world.teleports[0] - 100:.1f}초 만에 순간이동했습니다"

    world = World(Player(300.0, z=100.0), wall=400.0, way=None)  # 올라설 자리가 없는 바위 위
    world.drop = -310.0
    for count, y in enumerate((0, 150, 0, 150), 1):
        world.player.y = y
        world.run(75)
        assert len(world.teleports) == count, f"{count}번째 자리까지 순간이동 {len(world.teleports)}번"

    # 높은 절벽 위라, 순간이동하면 곧바로 순간이동하는 거리보다 더 아래로 떨어진다
    for height, fighting in ((950.0, True), (1900.0, False), (1900.0, True)):
        world = World(Player(300.0, z=height), wall=400.0, way=None)
        world.player.fighting, world.drop = fighting, -310.0
        for count, y in enumerate((0, 150, 0), 1):
            world.player.y = y
            world.run(40)
            assert len(world.teleports) == count, f"높이 {height:.0f}, {count}번째 자리까지 순간이동 {len(world.teleports)}번"

    for later, command in product((1.4, 3, 8), (False, True)):  # 한 번 구해 준 뒤 같은 자리에서 다시 막혔다
        world = World(Player(300.0), way=None)
        world.run_until(lambda: world.teleports)
        world.run(0.2 if command else later)
        if command:  # 곁에 온 것을 스크립트가 보기 전이라도 새 명령을 받으면 처음부터 한다
            world.command("WaitHere")
            world.run(later)
        world.x, world.y = -1.0, 0.0
        if command:
            world.command("StartFollowing")
        world.run(20)
        assert len(world.teleports) == 2, f"{later}초 뒤 다시 막혔는데 순간이동 {len(world.teleports)}번, 명령 {command}"

    world = World(Player(300.0, z=100.0), wall=400.0, way=None)  # 올라설 수 없는 바위에서 바로 밑의 땅으로 내려왔다
    world.drop = -310.0
    world.run(75)
    world.player.z, world.drop = 0.0, None
    world.run(40)
    assert len(world.teleports) == 2 and world.gap <= 120, f"내려온 플레이어에게 순간이동 {len(world.teleports)}번"

    world = World(Player(300.0, z=100.0), wall=400.0, way=None)  # 바위 위에서 구하지 못한 뒤, 길을 찾는 사이에 낮은 단으로 옮겨 갔다
    world.drop = -310.0
    world.run_until(lambda: world.teleports and world.value == 1)
    world.player.y, world.x, world.y, world.drop = 300.0, 290.0, 300.0, None
    world.run(40)
    assert len(world.teleports) == 1, "바로 아래까지 온 도로롱을 순간이동했습니다"
    world.x, world.y = -1.0, 0.0
    world.run(40)
    assert len(world.teleports) == 2, "옮겨 간 자리에서는 순간이동한 적이 없는데 돕지 않았습니다"

    # 울타리를 끝까지 돌아야 하는 자리. 게임에서는 96 떨어진 플레이어에게 오려고 1,400 넘게 멀어졌다
    for away, height, fighting in product((100, 130, 440), (0, 130), (False, True)):
        world, farthest = World(Player(float(away), z=float(height)), x=-20.0, wall=4000.0, way=4060.0), []
        world.player.fighting, world.detour_pace = fighting, 150.0
        world.run(30, lambda world=world: farthest.append(world.gap))
        case = f"먼 길, 플레이어 {away} 앞, 높이 {height}, 전투 {fighting}"
        if hypot(away + 20, height) <= 120:
            continue  # 이미 곁이다
        assert len(world.teleports) == 1 and world.teleports[0] < 114, f"{case}: 순간이동 {[round(when - 100, 1) for when in world.teleports]}"
        assert max(farthest) < 1300, f"{case}: {max(farthest):.0f}까지 멀어졌습니다"

    # 따라오다 언제 막히든 길이 없으면 오래 서 있지 않는다. 1.3.4는 게임에서 12초쯤 서 있었다
    for phase, away in product([count * 0.25 for count in range(16)], (200.0, 440.0)):
        world = World(Player(-60.0), x=-200.0, way=None)
        world.run(5 + phase)
        world.player.x = away
        world.run_until(lambda: world.x > -60 and world.pace == 0)
        blocked = world.now
        world.run_until(lambda: world.teleports)
        limit = PATIENCE + 3 * 1.2 + 0.3 if world.reported else 5.2 + 3 * 1.2 + 1.5
        assert world.now - blocked <= limit, f"길이 없는데 {world.now - blocked:.1f}초 서 있었습니다. 플레이어 {away} 앞, {phase}초 뒤"

    # 좁은 곳에서는 천천히 출발한다. 게임에서 가장 느린 것은 2초에 46, 4초에 82를 갔다. 그 뒤로는 끝까지 걸어올 틈을 준다
    for pace, way in product((14.0, 20.0), (300.0, 500.0, 750.0)):
        world = World(Player(300.0), wall=way - 60, way=way)
        world.run_until(lambda: world.value == 1)
        world.detour_pace = pace
        world.run(4.5)
        world.detour_pace = RUN
        world.run(20)
        assert not world.teleports and world.gap <= 120, f"처음에 초당 {pace}로 나서는 도로롱을 순간이동했습니다. 모퉁이 {way}"

    # 길을 찾기 시작하고도 늦게 출발할 때가 있다. 게임에서는 늦으면 2.1초였다. 메뉴를 닫은 직후처럼 검사가 먼저 돌 때도 그만큼은 기다린다
    for late, away in product((1.0, 2.1), (200, 440)):
        world = World(Player(float(away)))
        world.run_until(lambda: world.value == 1)
        world.ready = world.now + late
        world.run(20)
        assert not world.teleports and world.gap <= 120, f"{late}초 늦게 출발하는 도로롱을 순간이동했습니다. 플레이어 {away} 앞"

    # 늦게 출발하면서 천천히 나서기도 한다. 게임의 여관에서는 1.2초마다 6, 6, 35, 70을 벗어났다
    for late, pace, way in product((1.0, 2.1), (20.0, 30.0, 60.0), (300.0, 750.0)):
        world = World(Player(300.0), wall=way - 60, way=way)
        world.run_until(lambda: world.value == 1)
        world.ready, world.detour_pace = world.now + late, pace
        world.run(late + 4.5)
        world.detour_pace = RUN
        world.run(20)
        assert not world.teleports and world.gap <= 120, f"{late}초 늦게 초당 {pace}로 나서는 도로롱을 순간이동했습니다. 모퉁이 {way}"

    world = World(Player(300.0), way=None)  # 곁에서 서성이는 플레이어
    world.run(40, lambda: setattr(world.player, "y", 80 * (int(world.now) % 6 - 3)))
    assert world.teleports and world.gap <= 700, "서성이는 플레이어에게 돌아오지 못했습니다"

    # 플레이어가 자리를 옮기면 새 자리로 길을 찾게 두지만, 끝없이 봐주지는 않는다
    for stay, wander, fighting in product((1, 2, 4, 7), (0.0, 30.0), (False, True)):
        world = World(Player(300.0), way=None)
        world.player.fighting, world.wander = fighting, wander
        world.run(30, lambda: setattr(world.player, "y", 200.0 * (int(world.now / stay) % 4 - 1.5)))
        assert world.teleports, f"{stay}초마다 옮기는 플레이어, 헤매는 속도 {wander:.0f}, 전투 {fighting}: 30초 동안 돕지 않았습니다"

    for away, fighting in product((200, 440), (False, True)):
        world = World(Player(float(away)), way=None)
        world.player.fighting, world.wander = fighting, 30.0
        world.run(30)
        case = f"헤매는 도로롱, 플레이어 {away} 앞, 전투 {fighting}"
        assert len(world.teleports) == 1, f"{case}: 순간이동 {len(world.teleports)}번"
        assert world.teleports[0] - 100 <= 24, f"{case}: {world.teleports[0] - 100:.1f}초 만에 순간이동했습니다"


def keeps_following_a_runner() -> None:
    for speed, fighting in product((80, 170, 370, 550), (False, True)):
        world = World(Player(100.0), x=10.0)
        world.player.fighting = fighting
        world.run(60, lambda speed=speed: setattr(world.player, "x", world.player.x + speed * STEP))
        case = f"초당 {speed}, 전투 {fighting}"
        assert not world.teleports and not world.detours, f"{case}: 잘 따라오는데 막힌 것으로 보았습니다"
        assert world.gap <= 480, f"{case}: 뒤처졌습니다 {world.gap:.0f}"


def tolerates_standing_still() -> None:
    for away, start, pause, fighting in product((130, 440, 700), (0, 1.1, 2.9), (3, 5), (False, True)):
        if fighting and away > 600:
            continue  # 전투 중에 이만큼 떨어져 멈추면 곧바로 순간이동하는 것이 원래 규칙이다
        world = World(Player(10.0 + away), x=10.0)
        world.player.fighting, world.frozen = fighting, 100 + start + pause
        world.run(20)
        case = f"{away} 떨어져 {start}초부터 대기 동작 {pause}초, 전투 {fighting}"
        assert not world.teleports and world.gap <= 120, f"{case}: 순간이동 {len(world.teleports)}번"

    for away in (300, 700):
        world = World(Player(float(away)))
        world.run(9)
        world.cheering, world.follow = True, (900.0, 900.0)  # 치유하려고 넓은 반경으로 세워 두었다
        world.run(30)
        assert world.follow == (900.0, 900.0) and not world.teleports, "치유 자세를 흐트러뜨렸습니다"
        assert world.value == 0 and world.package == STAY, "치유하는 동안 길 찾기를 끝내지 않았습니다"

    for height, ledge, fighting in product((90, 110, 150), (0, 70), (False, True)):  # 탁자나 단 위에 선 플레이어의 바로 아래
        world = World(Player(300.0, z=float(height)), x=10.0)
        world.ledge, world.player.fighting = float(ledge), fighting
        world.run(60)
        case = f"높이 {height}, 단 {ledge}, 전투 {fighting}"
        # 바로 밑에 섰으면 막힌 것이 아니다. 단의 옆면에 막혔으면 올라갈 길을 한 번 찾아본다
        assert not world.teleports and world.detours <= (ledge > 0), f"{case}: 순간이동 {len(world.teleports)}번, 길 찾기 {world.detours}번"
        assert world.follow and world.value == 0, f"{case}: 올라갈 길이 없는데 길 찾기를 그만두지 않았습니다"
        world.run(60, lambda world=world: setattr(world.player, "x", 300 + 250 * (int(world.now / 9) % 2)))
        assert not world.teleports and world.gap <= 300, f"{case}: 탁자 위에서 옮겨 다니는데 순간이동했습니다"

    # 검사 사이의 아무 때나 두 단을 오간다. 단 아래에 멈춰 섰던 것을 세어 두면 옮겨 가자마자 순간이동한다
    for start, stay in product((30.0, 31.4, 32.8, 34.2, 35.6, 37.0), (5, 7, 9, 12)):
        world = World(Player(300.0, z=110.0), x=10.0)
        world.ledge = 60.0
        world.run(start)
        world.run(45, lambda: setattr(world.player, "x", 300 + 250 * (int(world.now / stay) % 2)))
        assert not world.teleports, f"두 단에 {stay}초씩 서는 플레이어에게 순간이동했습니다. 시작 {start}초"

    world = World(Player(300.0, z=130.0), x=10.0)  # 올라갈 길을 찾는 사이에 옆의 단으로 옮겨 갔다
    world.ledge = 70.0
    world.run_until(lambda: world.value == 1)
    world.player.x = 450.0
    world.run(60)
    assert world.detours == 1 and not world.teleports, f"옮겨 간 단 아래에서 길을 {world.detours - 1}번 더 찾았습니다"

    # 다리 위로 올라가는 길이 플레이어 바로 밑을 지난다
    for pace, before in product((60.0, 120.0, 240.0), (150, 300, 450, 600)):
        world = World(Player(100.0, z=130.0), x=-200.0)
        world.run_until(lambda: world.value == 1)
        world.x, world.detour_pace = 100.0 - before, 0.0
        while world.x < 300:
            world.run(STEP, lambda: setattr(world, "x", world.x + pace * STEP))
            assert world.value == 1, f"올라가는 길을 가다가 바로 밑에서 그만두었습니다. 초당 {pace}, {before} 앞에서부터"


def obeys_commands_midway() -> None:
    names = ("Variable05", "EvaluatePackage", "KeepOffsetFromActor", "ClearKeepOffsetFromActor")
    for command, name, nth in product(("WaitHere", "DismissFollower"), names, range(1, 9)):
        world, calls = World(Player(440.0)), []

        def interrupt(called, world=world, calls=calls, command=command, name=name, nth=nth) -> None:
            calls.append(called)
            if calls.count(name) == nth and called == name:
                world.on_call = lambda _: None
                world.command(command)

        world.on_call = interrupt
        world.run(20)
        if calls.count(name) < nth:
            world.on_call = lambda _: None
            world.command(command)
        place = (world.x, world.y)
        world.run(20)
        case = f"{name} {nth}번째 도중 {command}"
        assert world.value == 0 and world.follow is None, f"{case}: 따라가기나 길 찾기가 남았습니다"
        assert world.package == (STAY if command == "WaitHere" else HOME), f"{case}: {world.package}"
        assert (world.x, world.y) == place, f"{case}: 명령 뒤에 움직였습니다"

        world.x, world.y, world.teleports = -1.0, 0.0, []
        world.command("StartFollowing")
        world.run(20)
        assert world.gap <= 120 and not world.teleports, f"{case}: 다시 동행한 뒤 돌아오지 못했습니다"

    # 순간이동하기로 정한 뒤 실제로 옮기기 전까지 게임 함수를 부르는 사이사이에 명령이 끼어든다.
    # 옮기기 직전의 마지막 확인과 옮기기 사이의 한 번은 스크립트가 알 수 없다
    for command, away in product(("WaitHere", "DismissFollower"), (130.0, 440.0, 2000.0)):
        def teleport(nth: int):
            world, calls, place = World(Player(away), way=None), [], []

            def interrupt(called) -> None:
                if "MoveTo" in calls or world.gap < 1800 and world.teleport["StuckCheckCount"] < 2:
                    return  # 순간이동하기로 정하는 마지막 검사의 앞부분부터 끼어든다
                calls.append(called)
                if len(calls) == nth:
                    place.append((world.x, world.y))
                    world.command(command)

            world.on_native = interrupt
            world.run(30)
            return world, calls, place

        _, order, _ = teleport(0)
        assert order[-1] == "MoveTo" and len(order) > 5, f"플레이어 {away} 앞: 순간이동하지 않아 확인하지 못했습니다"
        for nth in range(1, len(order) - 1):
            world, _, place = teleport(nth)
            assert [(world.x, world.y)] == place, f"플레이어 {away} 앞, {nth}번째 {order[nth - 1]} 도중 {command}: 명령 뒤에 순간이동했습니다"


def judges_by_time_not_by_checks() -> None:
    def alarm(world: World, every: float):
        """전투가 붙었다 풀렸다 하며 검사를 곧바로 돌게 한다"""
        def each() -> None:
            if int(world.now / every) != int((world.now - STEP) / every):
                world.controller["OnCombatStateChanged"](world.player, 0)
        return each

    for every, start, fighting in product((0.2, 0.5, 0.9), (0.3, 1.1, 1.9), (False, True)):
        case = f"{every}초마다 검사, 출발 {start}초, 전투 {fighting}"
        world = World(Player(-700.0), x=-1.0)  # 벽 없이 곧장 오는 길
        world.player.fighting, world.ready = fighting, 100.0 + min(start, 1.1)
        world.run(6, alarm(world, every))
        assert world.gap <= 120 and not world.detours and not world.teleports, f"{case}: 막힌 것으로 보았습니다"

        world = World(Player(440.0), way=750.0)
        world.player.fighting = fighting
        world.run(16, alarm(world, every))
        assert world.gap <= 120 and not world.teleports, f"{case}: 돌아오는 도중에 순간이동했습니다"
        assert world.reach <= 14, f"{case}: 돌아오는 데 {world.reach:.1f}초 걸렸습니다"

        world = World(Player(440.0), way=None)
        world.player.fighting = fighting
        world.run(20, alarm(world, every))
        assert len(world.teleports) == 1, f"{case}: 길이 없는데 순간이동 {len(world.teleports)}번"


def recognizes_a_late_start() -> None:
    for tenths, away, fighting in product(range(5, 65), (185, 440, 700), (False, True)):
        world = World(Player(10.0 + away), x=10.0)  # 벽 없이 곧장 가는 길
        world.player.fighting, world.frozen = fighting, 100 + tenths / 10
        if fighting and away > 600:
            continue  # 전투 중에 이만큼 떨어져 멈추면 곧바로 순간이동하는 것이 원래 규칙이다
        world.run(20)
        case = f"{away} 떨어져 대기 동작을 {tenths / 10}초에 마침, 전투 {fighting}"
        assert not world.detours, f"{case}: 막 출발한 도로롱을 막힌 것으로 보았습니다"
        assert world.gap <= 120, f"{case}: 오지 못했습니다. 거리 {world.gap:.0f}"

    # 한 번 멈춘 것으로 보였던 도로롱이 달리다가 다시 멈춰 선 것도, 새 명령을 받은 것도 처음부터 본다
    for tenths, pause, command in product(range(12, 34), range(12, 34, 3), (False, True)):
        world = World(Player(710.0), x=10.0)
        world.frozen = 100 + tenths / 10
        world.run(tenths / 10 + 0.9)
        if command:
            world.command("WaitHere")
            world.run(0.5)
            world.command("StartFollowing")
        world.frozen = world.now + pause / 10
        world.run(20)
        case = f"대기 동작을 {tenths / 10}초에 마치고 다시 {pause / 10}초, 명령 {command}"
        assert not world.detours, f"{case}: 막 출발한 도로롱을 막힌 것으로 보았습니다"
        assert world.gap <= 120, f"{case}: 오지 못했습니다. 거리 {world.gap:.0f}"


def judges_by_the_pace_of_the_game() -> None:
    # 시간을 느리게 하는 동안에도 검사는 실제 시간으로 돈다. 그 사이에 도로롱이 걸을 수 있는 거리는 그만큼 짧다
    for scale, start, lasts, away, fighting in product((0.1, 0.2, 0.3), (0.3, 1.1, 1.9, 5.0), (8, 16), (200, 440), (False, True)):
        def slow(world: World) -> World:
            world.player.fighting = fighting
            world.run(start)
            world.scale = scale
            world.run(lasts)
            world.scale = 1.0
            return world

        case = f"{start}초 뒤부터 {lasts}초 동안 {scale}배, 플레이어 {away} 앞, 전투 {fighting}"
        world = slow(World(Player(float(away))))
        world.run(20)
        assert not world.teleports and world.gap <= 120, f"{case}: 벽을 돌아올 수 있는데 순간이동 {len(world.teleports)}번, 거리 {world.gap:.0f}"

        world = slow(World(Player(10.0 + away), x=10.0))  # 벽 없이 곧장 가는 길
        world.run(20)
        assert not world.detours and world.gap <= 120, f"{case}: 따라오는 도로롱을 막힌 것으로 보았습니다"

        world = slow(World(Player(float(away)), way=None))
        world.run(10)
        assert len(world.teleports) == 1 and world.gap <= 120, f"{case}: 길이 없는데 순간이동 {len(world.teleports)}번"


    # 잠깐씩 느려진다. 연출은 1~3초에 끝나 검사 사이에 시작하고 끝나기도 한다
    for scale, lasts, start, pace in product((0.1, 0.3), (0.5, 1.0, 2.0), (0.0, 0.3, 0.6, 1.3), (14.0, 20.0, RUN)):
        world = World(Player(300.0), wall=240.0, way=300.0)
        world.run_until(lambda: world.value == 1)
        world.detour_pace = pace
        world.run(start)
        world.scale = scale
        world.run(lasts)
        world.scale = 1.0
        world.run(4.5)
        world.detour_pace = RUN
        world.run(20)
        case = f"길을 찾기 시작하고 {start}초 뒤 {lasts}초 동안 {scale}배, 초당 {pace:.0f}"
        assert not world.teleports and world.gap <= 120, f"{case}: 걸어오는 도로롱을 순간이동했습니다"


def checks_on_time() -> None:
    for lag, (fighting, interval) in product((0.0, 0.6, 1.2), ((False, 2.0), (True, 1.5))):
        world = World(Player(0.0), wall=-1.0)  # 벽이 없다
        world.player.fighting, world.lag = fighting, lag
        world.run(30, lambda: setattr(world.player, "x", world.player.x + 370 * STEP))  # 달리는 플레이어를 따라간다
        gaps = [b - a for a, b in zip(world.checks[2:], world.checks[3:])]
        assert max(gaps) <= interval + 0.2, f"처리 {lag}초, 전투 {fighting}: 검사 간격이 {max(gaps):.1f}초입니다"

    world = World(Player(440.0), x=10.0)
    world.frozen = 101.7  # 두 번째 검사에서 멈춘 것으로 보인다
    world.run(2.5)
    world.x = 400.0  # 다음 검사 전에 곁에 왔다
    world.run(30)
    gaps = [b - a for a, b in zip(world.checks[3:], world.checks[4:])]
    assert min(gaps) >= 3.8, f"곁에 있는데 {min(gaps):.1f}초마다 검사합니다"


def gets_caught_again_on_the_way() -> None:
    # 게임에서는 벗어났다가 다시 걸려 9초쯤 서 있기도 했다. 1.2초마다 보면 세 번 멈춘 것은 늦어도 다섯 번째에 안다
    # 플레이어가 계속 걸어 다니면 새 자리로 나설 틈을 한 번 더 준다
    for y, away, fighting, phase, pace in product((60.0, 130.0, 260.0, 500.0), (200.0, 440.0), (False, True), (0.0, 0.4, 0.8), (0, 110)):
        world = World(Player(away), wall=690.0, way=750.0)
        world.player.fighting, world.snags = fighting, [(y, inf)]
        world.run(phase)
        world.x, world.y = -1.0, 0.0
        world.run_until(lambda: world.caught)
        since = world.caught
        world.run(8, lambda: None if world.teleports else setattr(world.player, "y", world.player.y + pace * STEP))
        case = f"나선 뒤 {y:.0f}에서 다시 걸림, 플레이어 {away:.0f} 앞에서 초당 {pace}, 전투 {fighting}"
        assert world.teleports, f"{case}: 8초 넘게 서 있었습니다"
        assert world.teleports[0] - since <= (6.4 if pace else 5.2), f"{case}: {world.teleports[0] - since:.1f}초 서 있었습니다"

    # 게임에서 걸어온 130번 가운데 나선 뒤 다시 걸린 것은 대개 1~3초 만에 스스로 빠져나왔다. 조금 가다 또 걸리기도 한다
    pauses = ((1.0, 1.0), (2.0, 2.0), (3.0, 3.0), (1.0, 2.0))
    for y, away, fighting, (first, second), apart in product((60.0, 130.0, 200.0, 260.0), (200.0, 440.0), (False, True), pauses, (20, 30, 200)):
        world = World(Player(away), wall=690.0, way=750.0)
        world.player.fighting, world.snags = fighting, [(y, first), (y + apart, second)]
        world.run(30)
        case = f"{y:.0f}에서 {first}초, {y + apart:.0f}에서 {second}초 걸림, 플레이어 {away:.0f} 앞, 전투 {fighting}"
        assert not world.teleports and world.gap <= 120, f"{case}: 순간이동 {len(world.teleports)}번, 거리 {world.gap:.0f}"


def notices_one_who_idles_in_place() -> None:
    # 게임에서는 바위 위로 옮겨진 도로롱이 9초 넘게 서 있기도 했다. 대기 동작(3초쯤)을 할 때마다 멈춘 횟수를 다시 세면 그렇게 된다
    def idle(world: World, first: float, lasts: float, every: float = inf) -> Callable[[], None]:
        def step() -> None:
            since = world.now - first
            if since >= 0 and since % every < lasts:
                world.frozen = max(world.frozen, world.now + STEP * 1.5)
        return step

    for y, fighting, wait, lasts, every, pace in product(
            (60.0, 200.0), (False, True), (0.6, 1.2, 1.8, 2.4, 3.0), (1.0, 2.0, 3.1, 4.5), (6.0, inf), (0, 110)):
        world = World(Player(440.0), wall=690.0, way=750.0)
        world.player.fighting, world.snags = fighting, [(y, inf)]
        world.run_until(lambda: world.caught)
        since = world.caught
        pause = idle(world, since + wait, lasts, every)

        def step() -> None:
            pause()
            world.player.y += 0 if world.teleports else pace * STEP

        world.run(12, step)
        case = f"{y:.0f}에서 걸리고 {wait}초 뒤부터 {every}초마다 대기 동작 {lasts}초, 전투 {fighting}, 플레이어 초당 {pace}"
        limit = 5.6 + 1.25 * ((lasts > 1.2) + (pace > 0))  # 멈추자마자 동작을 하면 검사 한 번, 플레이어가 걸어 다니면 한 번 더 본다
        assert world.teleports, f"{case}: 순간이동하지 않았습니다"
        assert world.teleports[0] - since <= limit, f"{case}: {world.teleports[0] - since:.1f}초 동안 서 있었습니다"

    # 걸어올 수 있으면 길을 나서기 전이나 가는 도중에 대기 동작을 해도 기다린다
    for fighting, wait, lasts in product((False, True), (0.0, 0.4, 0.8, 1.6, 2.4, 4.0), (1.0, 2.0, 3.1)):
        world = World(Player(440.0), wall=690.0, way=750.0)
        world.player.fighting = fighting
        world.run_until(lambda: world.value == 1)
        world.run(25, idle(world, world.now + wait, lasts))
        case = f"길을 찾기 시작하고 {wait}초 뒤에 대기 동작 {lasts}초, 전투 {fighting}"
        assert not world.teleports and world.gap <= 120, f"{case}: 걸어오는 도로롱을 순간이동했습니다"

    # 걸리자마자 동작을 하고 스스로 빠져나와 가까운 곳에 또 걸려도 기다린다
    for wait, lasts, held in product((0.8, 1.2, 1.6), (1.0, 2.0, 3.1), (1.0, 2.0)):
        world = World(Player(440.0), wall=690.0, way=750.0)
        world.snags = [(60.0, wait + lasts), (100.0, held)]
        world.run_until(lambda: world.caught)
        world.run(25, idle(world, world.caught + wait, lasts))
        case = f"걸리고 {wait}초 뒤에 대기 동작 {lasts}초, 빠져나와 다시 {held}초"
        assert not world.teleports and world.gap <= 120, f"{case}: 걸어오는 도로롱을 순간이동했습니다"


def waits_for_one_who_comes_closer() -> None:
    # 게임에서는 플레이어와 960 떨어져 나서서 2초쯤 옆으로 돈 뒤 다가왔고, 8.8초에 도착했다
    for phase in (0.0, 0.3, 0.6, 0.9):
        world = World(Player(560.0), wall=330.0, way=350.0)
        world.run_until(lambda: world.value == 1)
        world.run(phase)
        world.x, world.y = -400.0, 0.0
        world.run(20)
        assert not world.teleports and world.gap <= 120, f"멀리서 돌아 나온 도로롱, {phase}초: 순간이동 {[round(when - 100, 1) for when in world.teleports]}, 거리 {world.gap:.0f}"

    # 모퉁이를 도는 동안 잠깐 순간이동 거리를 넘거나, 천천히 오느라 오래 걸린다
    for (away, distance), late, pace in product(((440.0, 900.0), (440.0, 800.0), (620.0, 900.0)), (0.0, 1.0, 2.1), (96.0, RUN)):
        world = World(Player(away), wall=690.0, way=750.0)
        world.teleport["CombatTeleportDistance"] = distance
        world.run_until(lambda: world.value == 1)
        if late and pace < RUN and hypot(away, 750.0) > distance:
            continue  # 순간이동 거리 밖에 오래 있으면 순간이동하는 것이 규칙이다
        world.ready, world.detour_pace = world.now + late, pace
        world.run(30)
        case = f"플레이어 {away:.0f} 앞, 순간이동 거리 {distance:.0f}, {late}초 늦게 초당 {pace:.0f}"
        assert not world.teleports and world.gap <= 120, f"{case}: 다가오는데 순간이동 {len(world.teleports)}번, 거리 {world.gap:.0f}"


def returns_to_the_fast_follow() -> None:
    world = World(Player(300.0))
    world.run_until(lambda: world.value == 1)
    world.run(20, lambda: setattr(world.player, "x", world.player.x + (370 * STEP if world.x > 0 else 0)))
    assert world.follow and world.gap <= 480 and not world.teleports, f"달아나는 플레이어에게서 {world.gap:.0f} 뒤처졌습니다"

    # 벽을 채 돌기 전에 평소 따라가기로 돌아가면 같은 벽에 또 걸린다
    for speed, lasts, late, fighting in product((170, 370, 550), (2, 6), (0.0, 1.5), (False, True)):
        world = World(Player(440.0), wall=690.0, way=750.0)
        world.player.fighting = fighting
        world.run_until(lambda: world.value == 1)
        world.run(late)
        world.run(lasts, lambda: setattr(world.player, "x", world.player.x + speed * STEP))
        world.run(20)
        assert world.detours == 1 and world.gap <= 120, f"초당 {speed}로 {lasts}초 달아나는 플레이어, 전투 {fighting}: 길 찾기 {world.detours}번, 거리 {world.gap:.0f}"


def answers_a_report_at_once() -> None:
    for away, fighting, start in product((130, 440, 700), (False, True), (0.0, 0.7, 1.4)):
        world = World(Player(-60.0))
        world.player.fighting = fighting
        world.run(start)
        world.player.x, left = float(away), world.now
        world.run_until(lambda: world.value == 1)
        assert world.now - left <= PATIENCE + 0.4, f"플레이어 {away} 앞, 전투 {fighting}: 길 찾기까지 {world.now - left:.1f}초 걸렸습니다"

    # 검사가 게임 함수를 부르는 사이사이에 알림이 끼어든다
    for (away, way), fighting, checks in product(((130.0, 160.0), (440.0, 750.0), (700.0, 160.0)), (False, True), (1, 2, 3)):
        def report(nth: int):
            world, calls = World(Player(away), way=way), []
            world.reported = False

            def interrupt(called) -> None:
                if len(world.checks) != checks:
                    return
                calls.append(called)
                if len(calls) == nth:
                    world.reported, world.reach = True, inf  # 이때부터는 DLL이 계속 지켜본다
                    world.controller["OnDoroBlocked"]()

            world.player.fighting, world.on_native = fighting, interrupt
            world.run_until(lambda: len(world.checks) == checks)
            assert not (world.follow and world.value), f"{checks}번째 검사의 {nth}번째 호출 도중 알림: 길 찾기와 곧장 가라는 요청이 함께 남았습니다"
            world.on_native, left, counted = lambda name: None, world.now - 100, world.teleport["DetourCount"]
            world.run(20)
            return world, len(calls), world.reach - left, counted

        for nth in range(1, report(0)[1] + 1):
            world, _, took, counted = report(nth)
            case = f"플레이어 {away:.0f} 앞, 전투 {fighting}, {checks}번째 검사의 {nth}번째 호출 도중 알림"
            assert world.gap <= 120 and not world.teleports, f"{case}: 거리 {world.gap:.0f}, 순간이동 {len(world.teleports)}번"
            assert took <= (7 if way < 200 else 10), f"{case}: 돌아오는 데 {took:.1f}초 걸렸습니다"
            assert counted <= checks, f"{case}: 막 시작한 길 찾기를 {counted}까지 세었습니다"
            assert world.follow and world.value == 0, f"{case}: 도착한 뒤 평소 따라가기로 돌아가지 않았습니다"

    # 알림을 처리하는 사이사이에 검사가 돈다. 그 순간 플레이어가 곁으로 돌아왔거나 그대로 있다
    for came_back, fighting in product((False, True), (False, True)):
        def check(nth: int):
            world, calls = World(Player(440.0)), []
            world.reported, world.player.fighting = False, fighting
            world.run(1.0)

            def interrupt(called) -> None:
                calls.append(called)
                if len(calls) == nth:
                    world.player.x = 60.0 if came_back else 440.0
                    world.controller["OnCombatStateChanged"](world.player, 0)
                    world.controller["OnUpdate"]()

            world.on_native = interrupt
            world.controller["OnDoroBlocked"]()
            world.on_native = lambda name: None
            return world, len(calls)

        for nth in range(1, check(0)[1] + 1):
            world, _ = check(nth)
            count, case = world.teleport["DetourCount"], f"알림의 {nth}번째 호출 도중 검사, 플레이어 돌아옴 {came_back}, 전투 {fighting}"
            assert count in (0, 1), f"{case}: 막 시작한 길 찾기를 {count}까지 세었습니다"
            assert (world.value == 1) == (world.follow is None) == (count > 0), f"{case}: 길 찾기와 따라가기가 섞였습니다"

    # 길을 찾기 시작하자마자 전투가 붙어 검사가 곧바로 돈다. 막혀 있던 자리와 견주어 또 멈췄다고 세면 안 된다
    world = World(Player(440.0))
    world.run_until(lambda: world.value == 1)
    world.run(0.1)
    world.player.fighting = True
    world.controller["OnCombatStateChanged"](world.player, 1)
    world.run(0.3)
    assert world.teleport["DetourCount"] == 1, "막 시작한 길 찾기를 멈춘 것으로 세었습니다"

    # 치유하려고 섰거나 기다리라고 했거나 곁에 온 뒤에 늦게 도착한 알림. 다른 팔로워 시스템이 데려간 뒤에도 따르지 않는다
    for late in ("치유", "대기", "도착", "다른 팔로워"):
        world = World(Player(440.0))
        if late == "치유":
            world.cheering, world.follow = True, (900.0, 900.0)
        elif late == "도착":
            world.player.x = 50.0
        elif late == "다른 팔로워":
            world.controller["HasManagedHumanFollowerState"] = lambda: True
        else:
            world.command("WaitHere")
        kept = (None if late == "다른 팔로워" else world.follow, world.package)  # 데려간 도로롱에게서는 우리가 건 따라가기를 거둔다
        world.controller["OnDoroBlocked"]()
        assert (world.follow, world.package) == kept and not world.detours, f"{late} 중에 늦게 도착한 알림을 따랐습니다"


def matches_the_plugin() -> None:
    assert rebuild.DETOUR_ACTOR_VALUE == 72, "72가 Variable05다"
    source = load_script("DoroAutoTeleport.psc", {})
    assert NEAR < FAR < source["GetApproachDistance"](), "길을 찾아온 도로롱이 도착으로 보는 거리 밖에 멈춥니다"


def run_check(check, reported: bool) -> str | None:
    World.reported = reported
    try:
        check()
    except AssertionError as exc:
        return f"DLL의 알림 {'있음' if reported else '없음'}: {exc}"
    return None


def main() -> int:
    both = (walks_around_a_wall, teleports_without_a_way, keeps_following_a_runner, tolerates_standing_still,
            obeys_commands_midway, returns_to_the_fast_follow, gets_caught_again_on_the_way, notices_one_who_idles_in_place,
            waits_for_one_who_comes_closer, judges_by_time_not_by_checks, recognizes_a_late_start, judges_by_the_pace_of_the_game, checks_on_time)
    cases = [*product(both, (False, True)), (answers_a_report_at_once, True), (matches_the_plugin, True)]
    with ProcessPoolExecutor(max_workers=4) as pool:
        failures = [failure for failure in pool.map(run_check, *zip(*cases)) if failure]
    if failures:
        raise AssertionError("\n".join(failures))
    print("Doro stuck recovery checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
