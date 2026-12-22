"""기운 치유가 약속대로 움직이는지 확인한다.

DoroHealer.psc를 파이썬으로 옮겨 가상 시간으로 돌린다(papyrus_sim.py).
1. 두 발로 선 뒤에만 치유하고, 필요가 없어지면 내려온다
2. 여섯 번 치유하면 엎드려 쉬고, 절반이 풀리면 다시 일어난다
3. 지쳤을 때 소지품의 음식 하나만 먹고 바로 회복한다. 술과 독약은 먹지 않는다
4. 쉬지 않기로 바꾸면 지치지 않고, 지쳐 있었다면 바로 일어난다
5. 대기나 해산으로 틱이 멈추면 어떤 순간에 명령이 와도 자세가 남거나 치유가 들어가지 않는다.
   지친 채 대기나 해산을 거쳐도 남은 휴식은 그대로다
6. 게임을 다시 켜 실제 시간이 0으로 돌아가도 치유가 멈추지 않는다
그리고 상태 팩션이 ESP, 대화 조건, OAR 설정에서 같은 레코드를 가리키는지 대조한다.
"""

from __future__ import annotations

from itertools import product
import json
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
TIME_SCALE = 20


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
        self.on_measure = lambda: None
        self.script = load_script(
            "DoroHealer.psc",
            {"Self": self, "Utility": self, "Game": self, "Debug": self},
        )
        self.script.update(
            DoroActiveFaction=ACTIVE, DoroWaitFaction=WAIT, DoroCheerFaction=CHEER,
            DoroTiredFaction=TIRED, DoroTirelessFaction=TIRELESS, DrinkSound="마시는 소리",
        )

    # 시계와 화면
    def GetCurrentRealTime(self): return self.real
    def GetCurrentGameTime(self): return self.game
    def Notification(self, text): self.notices.append(text)
    def GetPlayer(self): return self

    # 도로롱
    def IsInFaction(self, faction): return faction in self.factions
    def RemoveFromFaction(self, faction): self.factions.discard(faction)
    def GetDistance(self, other): return self.distance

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
        self.on_measure()
        return self.health * 300

    def RestoreActorValue(self, name, amount):
        assert CHEER in self.factions, "서 있지 않은데 치유했습니다"
        assert ACTIVE in self.factions and WAIT not in self.factions, "명령 뒤에 치유했습니다"
        self.heals.append(round(self.real, 2))

    def stop(self, state: str | None) -> None:
        """대기(WAIT)나 해산(None) 명령."""
        self.factions = self.factions | {state} if state else self.factions - {ACTIVE}
        self.script["EndPoses"]()

    def pass_time(self, seconds: float) -> None:
        self.real += seconds
        self.game += seconds * TIME_SCALE / 86400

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
    for state, stop, moment in product((CHEER, TIRED), (WAIT, None), (False, True)):
        world = World()

        def command(faction, joined, world=world, state=state, stop=stop, moment=moment) -> None:
            """검사가 자세 팩션을 넣기 직전이나 직후에 대기나 해산 명령이 끼어든다."""
            if (faction, joined) == (state, moment):
                world.stop(stop)

        world.on_join = command
        world.run(60, until=lambda w: not w.script["IsActiveFollower"]())
        assert not world.script["IsActiveFollower"](), "명령이 끼어들지 않았습니다"
        assert not world.factions & {CHEER, TIRED}, f"명령 뒤에 자세가 남았습니다 {state, stop, moment}"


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
        world.pass_time(pause)
        world.factions = (world.factions | {ACTIVE}) - {WAIT}
        world.run(1)
        assert (TIRED in world.factions) == (pause < low), f"{stop} {pause}초 뒤 다시 동행했을 때의 자세"
        world.run(120, until=lambda w: len(w.heals) > 6)
        rest = world.heals[6] - tired_at
        assert low <= rest <= high, f"{stop} {pause}초 뒤 다시 치유 {rest:.1f}초"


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
    body = function_body(
        strip_comments(read_source("DoroFollowerController.psc")), "Function ApplyCurrentMode()"
    )
    following = body.split("if IsActiveFollower()")[2].split("endif\n\n    EndHealerPoses()")
    assert body.split("if IsWaiting()")[1].lstrip().startswith("EndHealerPoses()"), "대기에서 자세를 끝내지 않습니다"
    assert len(following) == 2, "해산에서 자세를 끝내지 않습니다"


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
    priority = {}
    for submod, faction in (("Doro", None), ("DoroTired", "DoroTiredFaction"), ("DoroCheer", "DoroCheerFaction")):
        path = MOD_DIR / package.OAR_MOD_DIR / submod / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        used = [names.get(int(c["Faction"]["formID"], 16)) for c in config["conditions"] if "Faction" in c]
        assert used == ([faction] if faction else []), f"{submod}의 OAR 팩션 {used}"
        assert config.get("interruptible"), f"{submod}가 재생 중에 자세를 바꾸지 못합니다"
        priority[submod] = config["priority"]
    assert priority["Doro"] < priority["DoroTired"] < priority["DoroCheer"], f"우선순위 {priority}"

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
    pose_comes_first, gets_tired_and_rests, eats_one_snack, tireless_never_rests,
    stops_cleanly, waiting_does_not_skip_rest, survives_new_session, controller_ends_poses,
    limbs_raised_before_healing, factions_line_up,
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
