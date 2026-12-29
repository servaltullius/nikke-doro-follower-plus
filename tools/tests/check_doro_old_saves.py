"""옛 판으로 저장한 세이브를 불러온 뒤에도 도로롱이 명령대로 움직이는지 확인한다.

1.1.2는 도로롱이 언로드되면 스크립트의 타이머를 껐고, 도로롱을 플레이어의 팀원으로 두었다. 게임은 세이브를 불러왔다고
도로롱의 스크립트에 알려 주지 않으므로 DoroCollision.dll이 OnDoroGameLoaded를 보낸다. DoroFollowerController.psc를
가상 세계(check_doro_stuck_recovery.py)에서 돌려 그 뒤를 본다.
1. 멀리 두고 저장한 동행 중인 도로롱은 플레이어 곁으로 와서 다시 따라다닌다
2. 곁에 두고 저장한 도로롱은 순간이동하지 않고 이어서 따라다닌다. 막히지 않은 지금 판의 세이브도 같다
3. 곁에서 기다리던 도로롱은 그 자리에 있다가 동행시키면 온다
4. 멀리서 기다리던 도로롱은 건드리지 않는다. 플레이어가 돌아오면 그때 옛 상태를 정리하고, 동행시키면 온다
5. 해산한 도로롱과 다른 팔로워 시스템이 데려간 도로롱은 건드리지 않는다
6. 새 판에서 생긴 변수가 모두 0이나 빈 값인 채로 불러와도 같다
그리고 DLL이 찾는 도로롱의 번호와 사건 이름이 ESP, 스크립트와 맞는지 대조한다.
"""

from __future__ import annotations

from itertools import product
from math import inf
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT)]
import rebuild_doro_esp as rebuild  # noqa: E402
from check_doro_stuck_recovery import ACTIVE, WAIT, Player, World  # noqa: E402

MOD = ROOT / "[NoDelete] [001-020]Nikke Doro Follower Plus"
LOAD_TIME = 1.0  # 플레이어 곁으로 옮긴 도로롱의 모습이 다시 나타나기까지


class LoadedWorld(World):
    """1.1.2나 지금 판으로 저장한 상태에서 시작한다. 벽은 없다."""

    def __init__(self, x: float, loaded: bool, waiting: bool = False, old: bool = True, blank: bool = False):
        self.loaded, self.teammate, self.bound, self.appears = True, False, False, inf
        super().__init__(Player(0.0), x=x, wall=-1.0)
        if waiting:
            self.command("WaitHere")
        self.loaded, self.reach, self.calls = loaded, inf, []
        if old:
            self.teammate, self.bound = True, waiting
            self.due = self.due if loaded else inf  # 1.1.2의 OnUnload가 껐다
        if blank:
            for name, value in vars_of(self.controller).items():
                self.controller[name] = type(value)()
        self.on_call = self.calls.append

    def Is3DLoaded(self): return self.loaded
    def IsPlayerTeammate(self): return self.teammate
    def SetPlayerTeammate(self, teammate, favors): self.teammate = teammate
    def SetDontMove(self, bound): self.bound = bound
    def SetCharacterCollisionDisabled(self, *args): return self.touched("SetCharacterCollisionDisabled")
    def LiftFootIkHeightLimit(self, *args): return self.touched("LiftFootIkHeightLimit")
    def EndPoses(self, *args): return self.touched("EndPoses")
    def HasManagedHumanFollowerState(self): return False

    def touched(self, name: str) -> bool:
        self.on_call(name)
        return True

    def MoveToIfUnloaded(self, target, x, y, z):
        if not self.loaded:
            self.teleports.append(self.now)
            self.x, self.y, self.z = target.x + x, target.y + y, target.z
            self.appears = min(self.appears, self.now + LOAD_TIME)

    def walk(self) -> None:
        if self.now >= self.appears:
            self.loaded, self.appears = True, inf
            self.controller["OnLoad"]()
        if self.loaded and not self.bound:
            super().walk()

    def tell(self) -> "LoadedWorld":
        self.controller["OnDoroGameLoaded"]()
        return self


def vars_of(script: dict[str, object]) -> dict[str, object]:
    """스크립트의 숫자와 참거짓 변수. 팩션처럼 폼을 담는 속성은 ESP가 채우므로 뺀다."""
    return {name: value for name, value in script.items() if type(value) in (bool, int, float) and name not in ("true", "false")}


def follows(world: LoadedWorld, case: str) -> None:
    assert not world.teammate and not world.bound, f"{case}: 옛 판의 상태가 남았습니다"
    assert world.follow and world.gap <= 130, f"{case}: 곁에 없습니다. 거리 {world.gap:.0f}"
    world.player.x += 600
    world.run(5)
    assert world.gap <= 130 and world.due < inf, f"{case}: 다시 따라오지 않습니다. 거리 {world.gap:.0f}"


def comes_back_from_afar() -> None:
    for x, old, blank in product((-1500.0, -90000.0), (True, False), (False, True)):
        world = LoadedWorld(x, loaded=False, old=old, blank=blank).tell()
        world.run(5)
        case = f"{-x:.0f} 떨어져 언로드된 {'1.1.2' if old else '지금 판'} 세이브, 빈 변수 {blank}"
        assert len(world.teleports) == 1, f"{case}: {len(world.teleports)}번 옮겼습니다"
        follows(world, case)


def keeps_following_nearby() -> None:
    for x, old, blank in product((-60.0, -500.0), (True, False), (False, True)):
        world = LoadedWorld(x, loaded=True, old=old, blank=blank).tell()
        world.run(6)
        case = f"{-x:.0f} 떨어진 {'1.1.2' if old else '지금 판'} 세이브, 빈 변수 {blank}"
        assert not world.teleports, f"{case}: 걸어올 수 있는데 옮겼습니다"
        follows(world, case)


def keeps_waiting() -> None:
    for x, old, blank in product((-300.0, -900.0), (True, False), (False, True)):
        world = LoadedWorld(x, loaded=True, waiting=True, old=old, blank=blank).tell()
        world.run(20)
        released(world, x, f"{-x:.0f} 떨어져 곁에서 기다리는 {'1.1.2' if old else '지금 판'} 세이브, 빈 변수 {blank}")


def waits_far_away() -> None:
    for x, old, blank, event in product((-300.0, -90000.0), (True, False), (False, True), ("OnCellAttach", "OnLoad")):
        case = f"{-x:.0f} 떨어져 언로드된 채 기다리는 {'1.1.2' if old else '지금 판'} 세이브, 빈 변수 {blank}"
        world = LoadedWorld(x, loaded=False, waiting=True, old=old, blank=blank)
        before = world.package, world.follow, world.value, world.bound, world.teammate
        world.calls.clear()
        world.tell().run(60)
        assert (world.package, world.follow, world.value, world.bound, world.teammate) == before and not world.calls and world.x == x, \
            f"{case}: 멀리서 기다리는 도로롱을 건드렸습니다"
        world.player.x, world.loaded = x + 200, True
        world.controller[event]()
        world.run(20)
        released(world, x, f"{case}, 돌아온 뒤 {event}")


def released(world: LoadedWorld, x: float, case: str) -> None:
    assert world.x == x and not world.teleports, f"{case}: 자리를 떠났습니다"
    assert not world.teammate and not world.bound, f"{case}: 옛 판의 상태가 남았습니다"
    world.command("StartFollowing")
    world.run(8)
    follows(world, f"{case}, 다시 동행")


def leaves_others_alone() -> None:
    for case in ("해산", "다른 팔로워 시스템"):
        world = LoadedWorld(-400.0, loaded=True)
        if case == "해산":
            world.factions -= {ACTIVE, WAIT}
        else:
            world.controller["HasManagedHumanFollowerState"] = lambda: True
        world.calls.clear()
        before = world.follow, world.package, world.value, world.teammate
        world.tell()
        assert (world.follow, world.package, world.value, world.teammate) == before and not world.calls, f"{case}한 도로롱을 건드렸습니다"


def matches_the_plugin() -> None:
    native = (ROOT / "skse/DoroCollision/src/main.cpp").read_text(encoding="utf-8")
    placed = int(re.search(r"kPlacedDoroLocalFormID = (0x[0-9A-Fa-f]+)", native)[1], 16)
    assert placed_references() == [placed], f"ESP에 배치된 도로롱이 {placed:06X}가 아닙니다"
    sent = re.search(r"kPostLoadGame\) \{(.*?)\n\t\t\}\n", native, re.S)[1]
    assert re.search(r"if \(a_message->data\) \{\s*TellScriptsGameLoaded\(\);", sent), \
        "세이브를 불러오지 못했을 때도 OnDoroGameLoaded를 보냅니다. SKSE는 성공 여부를 data에 담아 보냅니다"
    assert '"OnDoroGameLoaded"' in native.split("kPostLoadGame", 1)[0] and "TellScriptsGameLoaded();" in native.split("kPostLoadGame", 1)[1], \
        "DLL이 세이브를 불러온 뒤 OnDoroGameLoaded를 보내지 않습니다"


def placed_references() -> list[int]:
    entries = rebuild.scan_plugin((MOD / "AE_StellarBlade_Doro.esp").read_bytes())["record_entries"]
    return [formid & 0xFFFFFF for signature, formid, _, _ in entries if signature == b"ACHR"]


def main() -> int:
    failures = []
    for check in (comes_back_from_afar, keeps_following_nearby, keeps_waiting, waits_far_away, leaves_others_alone, matches_the_plugin):
        try:
            check()
        except AssertionError as exc:
            failures.append(f"{check.__name__}: {exc}")
    if failures:
        raise AssertionError("\n".join(failures))
    print("Doro old save checks passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
