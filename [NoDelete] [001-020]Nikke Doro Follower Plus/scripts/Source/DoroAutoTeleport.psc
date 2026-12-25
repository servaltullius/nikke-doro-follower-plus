Scriptname DoroAutoTeleport extends Actor
{도로롱이 플레이어에서 멀어지면 자동으로 근처에 텔레포트

이 스크립트는 update 타이머를 소유하지 않는다. Papyrus의 update 등록은 Form 단위이므로
(Form.psc: "All scripts attached to this form will get the update events") 같은 액터에 붙은
여러 스크립트가 각자 등록/해제하면 서로의 타이머를 덮어쓴다. 따라서 등록 주체는
DoroFollowerController 하나뿐이며, 이 스크립트는 RunTeleportCheck()로 호출당한다.}

float Property TeleportDistance = 1800.0 Auto
{일반 상태 텔레포트 발동 거리}

float Property CheckInterval = 4.0 Auto
{일반 상태 거리 체크 주기 (초)}

float Property CombatTeleportDistance = 900.0 Auto
{전투 중에는 더 가까운 거리에서 즉시 붙게 함}

float Property CombatCheckInterval = 1.5 Auto
{전투 중 거리 체크 주기 (초)}

float Property TeleportOffsetY = 120.0 Auto
{텔레포트 직후 플레이어와 액터 충돌 캡슐이 겹치지 않도록 충분히 띄워서 배치}

float Property TeleportOffsetZ = 24.0 Auto
{작은 동물형 액터가 바닥에 박히지 않도록 약간 위로 띄워서 배치}

float Property ApproachDistance = 120.0 Auto
{텔레포트 대신 플레이어 쪽으로 걸어서 따라오기 시작하는 거리}

float Property FollowCatchUpRadius = 120.0 Auto
{플레이어와 너무 멀어지면 다시 따라붙는 반경}

float Property FollowRadius = 48.0 Auto
{플레이어 근처에서 유지하려는 반경}

float Property VerticalTeleportDistance = 160.0 Auto
{수직 차이가 커서 접근 실패 추적을 시작하는 거리. 이것만으로 즉시 이동하지 않는다.}

float Property StuckTeleportDistance = 600.0 Auto
{이 거리 이상에서 추종 진전이 없을 때 막힘 복구를 허용}

float Property ApproachProgressDistance = 24.0 Auto
{기준점에서 누적하여 이만큼 가까워지면 추종 진전으로 인정하는 거리}

int Property StuckCheckLimit = 3 Auto
{막힘으로 판정하기 전 연속 무진전 검사 횟수}

Faction Property DoroActiveFaction Auto
{도로롱 전용 동행 상태 팩션}

Faction Property DoroWaitFaction Auto
{도로롱 전용 대기 상태 팩션}

float LastApproachDistance = -1.0
int StuckCheckCount = 0

float Function ClampFloat(float value, float low, float high)
    if value < low
        return low
    elseif value > high
        return high
    endif

    return value
EndFunction

bool Function IsActiveFollower()
    if DoroActiveFaction == None
        return false
    endif

    if !Self.IsInFaction(DoroActiveFaction)
        return false
    endif

    if DoroWaitFaction != None && Self.IsInFaction(DoroWaitFaction)
        return false
    endif

    return true
EndFunction

bool Function IsCombatActive()
    Actor player = Game.GetPlayer()
    return Self.IsInCombat() || (player != None && player.IsInCombat())
EndFunction

float Function GetCheckInterval()
    {DoroFollowerController가 다음 거리 검사 시점을 잡을 때 사용한다.
     0이나 음수로 잘못 설정되어도 공용 타이머가 폭주하지 않도록 클램프한다.}
    if IsCombatActive()
        return ClampFloat(CombatCheckInterval, 0.5, 30.0)
    endif

    return ClampFloat(CheckInterval, 0.5, 30.0)
EndFunction

float Function GetApproachDistance()
    if ApproachDistance <= 0.0 || ApproachDistance > 180.0
        return 120.0
    endif

    return ApproachDistance
EndFunction

float Function GetTeleportDistance()
    if TeleportDistance < 1500.0 || TeleportDistance > 4000.0
        return 1800.0
    endif

    return TeleportDistance
EndFunction

float Function GetCombatTeleportDistance()
    if CombatTeleportDistance < 800.0 || CombatTeleportDistance > 1400.0
        return 900.0
    endif

    return CombatTeleportDistance
EndFunction

float Function GetVerticalTeleportDistance()
    if VerticalTeleportDistance < 120.0 || VerticalTeleportDistance > 320.0
        return 160.0
    endif

    return VerticalTeleportDistance
EndFunction

float Function GetStuckTeleportDistance()
    if StuckTeleportDistance < 400.0 || StuckTeleportDistance > 1200.0
        return 600.0
    endif

    return StuckTeleportDistance
EndFunction

float Function GetApproachProgressDistance()
    if ApproachProgressDistance <= 0.0 || ApproachProgressDistance > 64.0
        return 24.0
    endif

    return ApproachProgressDistance
EndFunction

int Function GetStuckCheckLimit()
    if StuckCheckLimit < 2 || StuckCheckLimit > 6
        return 3
    endif

    return StuckCheckLimit
EndFunction

float Function GetTeleportOffsetY()
    ; 구 세이브에는 48.0이 저장돼 있으므로 새 기본값만 바꾸면 충돌 회피가 적용되지 않는다.
    if TeleportOffsetY < 96.0 || TeleportOffsetY > 160.0
        return 120.0
    endif

    return TeleportOffsetY
EndFunction

float Function GetTeleportOffsetZ()
    if TeleportOffsetZ <= 0.0 || TeleportOffsetZ > 48.0
        return 24.0
    endif

    return TeleportOffsetZ
EndFunction

float Function GetFollowCatchUpRadius()
    if FollowCatchUpRadius <= 0.0 || FollowCatchUpRadius > 140.0
        return 120.0
    endif

    return FollowCatchUpRadius
EndFunction

float Function GetFollowRadius()
    if FollowRadius <= 0.0 || FollowRadius > 64.0
        return 48.0
    endif

    return FollowRadius
EndFunction

Function RefreshFollowMode()
    {텔레포트 직후나 치유를 마쳤을 때 추종 오프셋만 다시 건다. ghost/actor value 등 passive 설정은
     DoroFollowerController.ApplyPassiveMode()가 단독으로 담당한다.}
    Actor player = Game.GetPlayer()
    if player == None || !IsActiveFollower()
        return
    endif

    Self.SetDontMove(false)
    Self.ClearKeepOffsetFromActor()
    Self.KeepOffsetFromActor(player, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, GetFollowCatchUpRadius(), GetFollowRadius())
EndFunction

Function PlaceAtPlayerLevel(Actor player)
    if player == None
        return
    endif

    float offsetY = GetTeleportOffsetY()
    float offsetZ = GetTeleportOffsetZ()

    if Self.Is3DLoaded()
        Self.MoveTo(player, 0.0, offsetY, offsetZ, false)
    else
        Self.MoveToIfUnloaded(player, 0.0, offsetY, offsetZ)
    endif
EndFunction

Function TeleportNearPlayer(Actor player)
    PlaceAtPlayerLevel(player)
    DoroCollision.SetCharacterCollisionDisabled(Self, true)
    ResetApproachTracking()
    RefreshFollowMode()
EndFunction

Function ApproachPlayer(Actor player)
    {걸어서 따라오게 한다. 따라가기 요청도 다시 건다. 몸을 움직이는 대기 동작이 나오는 동안 저장한 세이브를
     불러오면 따라가기가 꺼져 있다. 이미 걸려 있으면 같은 값을 다시 넣을 뿐이라 걸음이 끊기지 않는다.}
    if player == None
        return
    endif

    Self.SetDontMove(false)
    Self.KeepOffsetFromActor(player, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, GetFollowCatchUpRadius(), GetFollowRadius())
    Self.EvaluatePackage()
EndFunction

Function ResetApproachTracking()
    LastApproachDistance = -1.0
    StuckCheckCount = 0
EndFunction

bool Function IsApproachStuck(float dist)
    {호출자가 원거리 또는 수직 차이로 추적이 필요한 상황인지 먼저 판정한다.
     기준 거리는 누적 진전이 확인될 때만 갱신하여 느린 계단 접근을 막힘으로 오인하지 않는다.}
    if LastApproachDistance <= 0.0
        LastApproachDistance = dist
        StuckCheckCount = 0
        return false
    endif

    if dist <= (LastApproachDistance - GetApproachProgressDistance())
        LastApproachDistance = dist
        StuckCheckCount = 0
        return false
    endif

    StuckCheckCount += 1
    return StuckCheckCount >= GetStuckCheckLimit()
EndFunction

bool Function IsHealingInPlace()
    Actor me = Self as Actor
    DoroHealer healerModule = me as DoroHealer
    return healerModule != None && healerModule.IsCheering()
EndFunction

Function RunTeleportCheck()
    {DoroFollowerController의 틱에서 호출된다. 스스로 다음 실행을 예약하지 않는다.}
    if !IsActiveFollower()
        ResetApproachTracking()
        return
    endif

    Actor player = Game.GetPlayer()
    if player == None
        return
    endif

    if !Self.Is3DLoaded()
        ; 3D가 없으면 GetDistance의 전제(두 참조가 같은 interior/worldspace)가 깨진다.
        ; 언로드 상태 복귀는 DoroFollowerController가 전담한다.
        return
    endif

    float dist = Self.GetDistance(player)
    float requiredDistance = GetTeleportDistance()

    if IsCombatActive()
        requiredDistance = GetCombatTeleportDistance()
    endif

    float verticalGap = Math.abs(Self.GetPositionZ() - player.GetPositionZ())
    bool trackStuck = dist >= GetStuckTeleportDistance()
    if verticalGap > GetVerticalTeleportDistance()
        ; 수직 차이는 즉시 이동 사유가 아니다. 접근 진전이 없을 때만 복구한다.
        trackStuck = true
    endif

    if dist > requiredDistance
        TeleportNearPlayer(player)
    elseif IsHealingInPlace()
        ; 치유하느라 서 있는 것이다. 걷게 하지 않고, 막힌 것으로 세지도 않는다.
        ResetApproachTracking()
    elseif dist > GetApproachDistance()
        if trackStuck && IsApproachStuck(dist)
            TeleportNearPlayer(player)
        else
            if !trackStuck
                ResetApproachTracking()
            endif
            ApproachPlayer(player)
        endif
    else
        ResetApproachTracking()
    endif
EndFunction
