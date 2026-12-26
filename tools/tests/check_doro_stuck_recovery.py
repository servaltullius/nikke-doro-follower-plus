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
그리고 스크립트가 쓰는 액터 값과 거리가 ESP의 길 찾기 패키지와 맞는지 대조한다.
"""

from __future__ import annotations

from itertools import product
from math import dist, hypot, inf, sin, sqrt
from pathlib import Path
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

    def __init__(self, player: Player, x: float = -1.0, wall: float = WALL, way: float | None = WALL + 60):
        self.player, self.x, self.y, self.z = player, x, 0.0, 0.0
        self.wall, self.way = wall, way  # way는 벽을 돌아가는 모퉁이의 y. None이면 돌아갈 길이 없다
        self.now, self.due, self.factions = 100.0, inf, {ACTIVE}
        self.follow, self.package, self.value, self.moving = None, STAY, 0.0, False
        self.frozen, self.cheering, self.drop = 0.0, False, None
        self.ready = 0.0  # 이때까지는 명령을 받고도 아직 출발하지 않는다
        self.pace = 0.0  # 지금 속도
        self.wiggle = 0.0  # 벽에 몸을 대고 뛰는 동안 앞뒤로 꿈틀거리는 거리
        self.ledge = 0.0  # 플레이어가 속이 찬 단 위에 있으면, 도로롱은 옆면에 막혀 이보다 가까이 가지 못한다
        self.detour_pace = RUN  # 길이 구불구불하면 이보다 천천히 나아간다
        self.wander = 0.0  # 돌아갈 길이 없을 때 벽을 따라 헤매는 속도
        self.teleports, self.detours, self.reach = [], 0, inf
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

    def run(self, seconds: float, each=lambda: None) -> "World":
        end = self.now + seconds
        while self.now < end:
            self.now += STEP
            each()
            self.walk()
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
        limit = 8 if fighting else 17
        case = f"플레이어 {away} 앞, 전투 {fighting}"
        assert len(world.teleports) == 1 and world.gap <= 120, f"{case}: 순간이동 {len(world.teleports)}번"
        assert world.teleports[0] - 100 <= limit, f"{case}: {world.teleports[0] - 100:.1f}초 만에 순간이동했습니다"

    world = World(Player(300.0, z=100.0), wall=400.0, way=None)  # 올라설 자리가 없는 바위 위
    world.drop = -310.0
    for count, y in enumerate((0, 150, 0, 150), 1):
        world.player.y = y
        world.run(75)
        assert len(world.teleports) == count, f"{count}번째 자리까지 순간이동 {len(world.teleports)}번"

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

    world = World(Player(300.0), way=None)  # 곁에서 서성이는 플레이어
    world.run(40, lambda: setattr(world.player, "y", 80 * (int(world.now) % 6 - 3)))
    assert world.teleports and world.gap <= 700, "서성이는 플레이어에게 돌아오지 못했습니다"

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

    world = World(Player(300.0, z=130.0), x=10.0)  # 올라갈 길을 찾는 사이에 옆의 단으로 옮겨 갔다
    world.ledge = 70.0
    world.run_until(lambda: world.value == 1)
    world.player.x = 450.0
    world.run(60)
    assert world.detours == 1 and not world.teleports, f"옮겨 간 단 아래에서 길을 {world.detours - 1}번 더 찾았습니다"

    world = World(Player(100.0, z=130.0), x=-200.0)  # 다리 위로 올라가는 길이 플레이어 바로 밑을 지난다
    world.run_until(lambda: world.value == 1)
    world.x = 100.0
    world.run(5)
    assert world.value == 1, "올라가는 길을 가다가 바로 밑에서 그만두었습니다"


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
                if "MoveTo" in calls or world.gap < 1800 and world.teleport["DetourCount"] < 12:
                    return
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


def returns_to_the_fast_follow() -> None:
    world = World(Player(300.0))
    world.run(5)
    assert world.value == 1, "막혔는데 길을 찾지 않습니다"
    world.run(20, lambda: setattr(world.player, "x", world.player.x + (370 * STEP if world.x > 0 else 0)))
    assert world.follow and world.gap <= 480 and not world.teleports, f"달아나는 플레이어에게서 {world.gap:.0f} 뒤처졌습니다"


def matches_the_plugin() -> None:
    assert rebuild.DETOUR_ACTOR_VALUE == 72, "72가 Variable05다"
    source = load_script("DoroAutoTeleport.psc", {})
    assert NEAR < FAR < source["GetApproachDistance"](), "길을 찾아온 도로롱이 도착으로 보는 거리 밖에 멈춥니다"


def main() -> int:
    for check in (walks_around_a_wall, teleports_without_a_way, keeps_following_a_runner, tolerates_standing_still,
                  obeys_commands_midway, returns_to_the_fast_follow, judges_by_time_not_by_checks,
                  recognizes_a_late_start, checks_on_time,
                  matches_the_plugin):
        check()
    print("Doro stuck recovery checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
