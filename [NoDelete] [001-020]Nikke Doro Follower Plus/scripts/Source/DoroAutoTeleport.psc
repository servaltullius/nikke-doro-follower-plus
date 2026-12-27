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
{막힘으로 보고 순간이동하기 전 연속 무진전 검사 횟수}

Faction Property DoroActiveFaction Auto
{도로롱 전용 동행 상태 팩션}

Faction Property DoroWaitFaction Auto
{도로롱 전용 대기 상태 팩션}

float LastApproachDistance = -1.0
int StuckCheckCount = 0

; 지난 검사 때 따라오던 자리. 그동안 얼마나 움직였는지 구한다.
bool HasLastPosition = false
float LastX = 0.0
float LastY = 0.0
float LastPositionTime = 0.0 ; DoroCollision.GetGameSeconds()

; 멈춰 있는 것으로 보인다. 대기 동작을 막 끝내고 출발하던 참일 수 있어 잠시 뒤에 다시 보고 정한다.
; 길을 찾기 시작했을 때와 길을 가다 멈췄을 때도 켠다. 멈춘 자리를 벗어나는 것을 보면 끈다.
bool LooksStuck = false

; 자주 보는 동안 처음 멈춘 자리에서 가장 멀리 벗어난 거리와, 이번에 더 멀리 갔는지. 아주 천천히 나서는 도로롱을 알아본다.
float CreptDistance = 0.0
bool IsCreepingAway = false

; 곧장 오다 막혀서 길을 찾아오는 동안 살펴본 횟수. 0이면 평소처럼 곧장 따라온다.
; 그동안 같은 자리에 잇달아 멈춰 있던 횟수는 StuckCheckCount에, 지난번 거리는 LastApproachDistance에 적는다.
int DetourCount = 0

; 길을 찾기 시작할 때 플레이어가 서 있던 자리와, 그 자리로 이미 순간이동했는지, 바로 아래에서 올라갈 길을 이미 찾아봤는지
float GoalX = 0.0
float GoalY = 0.0
float GoalZ = 0.0
bool RescuedToGoal = false
bool StayedBelowGoal = false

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
    if LooksStuck || DetourCount > 0 || (RescuedToGoal && !HasLastPosition)
        ; 멈춘 것으로 보이거나, 길을 찾아오거나, 방금 순간이동했다. 정말 막혔는지, 가다가 또 걸렸는지, 곁에 섰는지 곧 다시 본다.
        return ClampFloat(CheckInterval * 0.3, 0.5, 30.0)
    elseif IsCombatActive()
        return ClampFloat(CombatCheckInterval, 0.5, 30.0)
    elseif HasLastPosition && StuckCheckCount == 0
        ; 곧장 따라오는 중이다. 막혔으면 오래 벽에 대고 뛰지 않도록 빨리 알아챈다.
        ; 순간이동할지 세는 동안에는 줄이지 않는다. 잠깐 멈춰도 순간이동하게 된다.
        return ClampFloat(CheckInterval * 0.5, 0.5, 30.0)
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

Function RequestFollow(Actor player)
    Self.KeepOffsetFromActor(player, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, GetFollowCatchUpRadius(), GetFollowRadius())
    if DetourCount > 0
        ; 따라가게 하는 사이에 HandleBlocked가 길 찾기를 시작했다. 그대로 두면 곧장 가라는 요청이 앞서 다시 막힌다.
        TakeDetour()
    endif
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
    RequestFollow(player)
EndFunction

Function PlaceAtPlayerLevel(Actor player)
    if player == None
        return
    endif

    float offsetY = GetTeleportOffsetY()
    float offsetZ = GetTeleportOffsetZ()
    bool isLoaded = Self.Is3DLoaded()

    if !IsActiveFollower()
        ; 순간이동하기로 정한 뒤에 대기나 해산 명령이 끼어들었다. 명령을 받은 자리에 둔다.
        return
    endif

    if isLoaded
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
    RequestFollow(player)
    Self.EvaluatePackage()
EndFunction

Function ForgetApproachProgress()
    LastApproachDistance = -1.0
    StuckCheckCount = 0
EndFunction

Function ResetApproachTracking()
    {막힘을 처음부터 다시 센다. 길을 찾아오던 중이면 그만둔다. 따라가기는 호출자가 다시 건다.}
    ForgetApproachProgress()
    HasLastPosition = false
    LooksStuck = false
    DetourCount = 0
    if Self.GetActorValue("Variable05") != 0.0
        Self.SetActorValue("Variable05", 0.0)
        Self.EvaluatePackage()
    endif
EndFunction

float Function GetFlatDistance(float pointX, float pointY, Actor player)
    float gapX = player.GetPositionX() - pointX
    float gapY = player.GetPositionY() - pointY
    return Math.sqrt(gapX * gapX + gapY * gapY)
EndFunction

bool Function IsTooSoonToJudge()
    {명령이나 전투 상태 변화는 검사를 곧바로 돌게 한다. 그렇게 앞당겨진 검사에서는 아직 출발하지 않은 도로롱도
     멈춰 있는 것으로 보이고, 셀 때마다 수가 빨리 찬다. 원래 간격만큼 지났을 때만 판정하게 한다.
     시간을 느리게 하는 외침이나 연출 도중에는 도로롱도 그만큼 천천히 걷는다. 게임에서 흐른 시간으로 센다.}
    float elapsed = DoroCollision.GetGameSeconds() - LastPositionTime
    return HasLastPosition && elapsed >= 0.0 && elapsed < GetCheckInterval() * 0.75
EndFunction

Function RememberPosition(float hereX, float hereY)
    LastX = hereX
    LastY = hereY
    LastPositionTime = DoroCollision.GetGameSeconds()
    HasLastPosition = true
    CreptDistance = 0.0
    IsCreepingAway = false
EndFunction

bool Function HasStoodStill()
    {지난 검사 뒤로 거의 움직이지 않았는지 확인하고 지금 자리를 적어 둔다.
     거리로는 알 수 없다. 달리는 플레이어를 잘 따라올 때도 거리는 일정하다.
     킁킁거리기처럼 동작이 몸을 움직이는 동안에는 막힌 것이 아니라 잠시 멈춘 것이다.
     다만 길이 없어 선 도로롱도 그 자리에서 같은 동작을 한다.}
    float hereX = Self.GetPositionX()
    float hereY = Self.GetPositionY()
    float moved = Math.sqrt((hereX - LastX) * (hereX - LastX) + (hereY - LastY) * (hereY - LastY))
    ; 바위에 걸린 도로롱도 몸을 대고 뛰느라 조금씩 꿈틀거린다. 막 출발한 도로롱은 1초면 이보다 멀리 간다.
    bool still = HasLastPosition && moved < GetApproachProgressDistance() * 2.0
    if still && LooksStuck
        ; 자주 보는 동안에는 처음 멈춘 자리와 견준다. 천천히 출발하는 것도 알아볼 수 있다.
        LastPositionTime = DoroCollision.GetGameSeconds()
        IsCreepingAway = moved >= CreptDistance + GetApproachProgressDistance() * 0.5
        if IsCreepingAway
            CreptDistance = moved
        endif
    else
        RememberPosition(hereX, hereY)
    endif
    if !still || !Self.GetAnimationVariableBool("bAnimationDriven")
        return still
    endif
    ; 길을 찾는 중에 이미 멈춘 것을 봤거나 나설 틈이 지났으면 동작을 하고 있어도 멈춰 있는 것이다.
    return DetourCount > 0 && (StuckCheckCount > 0 || DetourCount > GetStuckCheckLimit())
EndFunction

Function TakeDetour()
    {길을 찾아오는 패키지(DoroDetourPackage)로 바꾼다. 따라가기 요청은 길을 찾지 않고 곧장 가게 하며
     패키지보다 앞서므로 푼다. 다른 처리가 따라가기를 다시 걸었을 수 있어 검사 때마다 부른다.}
    Self.SetDontMove(false)
    Self.SetActorValue("Variable05", 1.0)
    Self.EvaluatePackage()
    Self.ClearKeepOffsetFromActor()
EndFunction

bool Function IsAtGoal(Actor player)
    {플레이어가 아직 그 자리에 있는지. 바위에서 바로 밑의 땅으로 내려온 것도 자리를 옮긴 것이다.}
    float gapZ = Math.abs(player.GetPositionZ() - GoalZ)
    return gapZ <= 48.0 && GetFlatDistance(GoalX, GoalY, player) <= GetApproachDistance()
EndFunction

Function ForgetGoal()
    {새로 동행을 시키면 DoroFollowerController가 부른다. 같은 자리에서도 처음부터 다시 돕는다.}
    RescuedToGoal = false
    StayedBelowGoal = false
EndFunction

Function AimAt(Actor player)
    {플레이어가 자리를 옮겼으면 새 자리를 적고, 옛 자리에서 해 본 것은 잊는다.}
    if !IsAtGoal(player)
        GoalX = player.GetPositionX()
        GoalY = player.GetPositionY()
        GoalZ = player.GetPositionZ()
        ForgetGoal()
    endif
EndFunction

Function StartDetour(Actor player)
    ; 출발했는지는 지금 자리와 견준다. 다른 검사가 끼어들어 옛 자리와 견주지 않게 먼저 적는다.
    RememberPosition(Self.GetPositionX(), Self.GetPositionY())
    ForgetApproachProgress()
    LooksStuck = true
    DetourCount = 1
    TakeDetour()
    AimAt(player)
EndFunction

bool Function HandleBlocked()
    {DoroCollision.dll이 도로롱이 걷는데도 나아가지 못한다고 알려 오면 DoroFollowerController가 부른다.
     DLL은 따라붙는 반경 밖에서 걸을 때 걸음마다 자리를 보므로 1초 안에 알려 온다. 검사는 몇 초마다 돌아 더 늦다.
     길을 찾기 시작했으면 true. 호출자는 다음 검사를 지금부터 다시 잰다.}
    Actor player = Game.GetPlayer()
    if player == None || DetourCount > 0 || IsHealingInPlace()
        return false
    elseif !Self.Is3DLoaded() || Self.GetDistance(player) <= GetApproachDistance()
        ; 알림이 오는 사이에 곁에 왔다.
        return false
    elseif StayedBelowGoal && IsAtGoal(player)
        ; 올라갈 길이 없는 것을 이미 확인했다.
        return false
    endif

    StartDetour(player)
    if DetourCount == 0
        ; 그 사이에 돈 검사가 도로롱이 도착했다고 보고 길 찾기를 끝냈다.
        ResetApproachTracking()
        ApproachPlayer(player)
        return false
    endif

    return true
EndFunction

Function ContinueDetour(Actor player, float dist, bool still, bool isBelow)
    {길을 찾아오게 두다가 같은 자리에 StuckCheckLimit번 잇달아 멈춰 있었거나, 너무 오래 헤맸거나, 먼 길로 너무
     멀어졌으면 순간이동한다. 가다가 다시 걸려도 대개 1~3초 만에 스스로 빠져나오므로 한두 번 멈춘 것은 기다린다.}
    bool gotAway = LooksStuck && !still
    float lastDistance = LastApproachDistance
    LooksStuck = still
    LastApproachDistance = dist
    DetourCount += 1
    if gotAway || IsCreepingAway
        ; 출발했거나, 걸린 자리에서 조금씩이라도 벗어나고 있다.
        StuckCheckCount = 0
    elseif still
        StuckCheckCount += 1
    endif

    if gotAway
        TakeDetour()
        return
    endif

    bool playerStayed = IsAtGoal(player)
    int patience = GetStuckCheckLimit()
    if still && !playerStayed
        ; 플레이어가 그 사이에 옮겨 갔다. 새 자리로는 길이 있을 수 있어 나설 틈을 한 번 더 준다.
        AimAt(player)
        patience += 1
    endif

    ; 다가오고 있으면 멀거나 오래 걸려도 기다린다.
    bool isNearing = playerStayed && dist <= lastDistance - GetApproachProgressDistance()
    bool gaveUp = StuckCheckCount >= patience || (DetourCount >= GetStuckCheckLimit() * 5 && !isNearing)
    ; 나서자마자는 멀어도 기다린다. 모퉁이를 돌고 나면 다가온다. 그 전에 곧장 따라가게 하면 같은 벽에 또 걸린다.
    bool hadTime = DetourCount > GetStuckCheckLimit()
    ; 울타리 끝까지 돌아가는 것처럼 먼 길이다. 끝까지 걷게 두는 것보다 순간이동이 빠르다. 모퉁이를 도는 참일 수 있어 두 번 본다.
    float farDistance = GetCombatTeleportDistance()
    bool wentFar = hadTime && !isNearing && dist > farDistance && lastDistance > farDistance
    bool chasing = !still && !playerStayed
    if chasing && (gaveUp || (hadTime && dist >= GetStuckTeleportDistance()))
        ; 막힌 곳은 벗어났고 플레이어가 달아나는 중이다. 더 빠른 평소 따라가기로 돌아간다.
        ResetApproachTracking()
        ApproachPlayer(player)
    elseif !gaveUp && !wentFar
        TakeDetour()
    elseif isBelow
        ; 올라갈 길은 없지만 바로 아래까지 왔다. 순간이동할 까닭은 아니다.
        AimAt(player)
        StayedBelowGoal = true
        ResetApproachTracking()
        ApproachPlayer(player)
    elseif playerStayed && RescuedToGoal
        ; 순간이동해도 플레이어 곁에 서지 못하는 자리다. 되풀이하지 않고 처음부터 다시 해 본다.
        ResetApproachTracking()
        ApproachPlayer(player)
    else
        RescueToPlayer(player)
    endif
EndFunction

Function RescueToPlayer(Actor player)
    {순간이동하고 그 자리를 적어 둔다. 곁에 서지 못하고 떨어지는 자리에서 되풀이하지 않는다.}
    TeleportNearPlayer(player)
    AimAt(player)
    RescuedToGoal = true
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

    bool wasDetouring = DetourCount > 0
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

    bool rescuedHere = RescuedToGoal && IsAtGoal(player)
    if dist > requiredDistance && !rescuedHere
        RescueToPlayer(player)
    elseif IsHealingInPlace()
        ; 치유하느라 서 있는 것이다. 걷게 하지 않고, 막힌 것으로 세지도 않는다.
        ResetApproachTracking()
    elseif dist > GetApproachDistance()
        ; 플레이어가 조금 높은 곳에 있고 그 아래까지 왔다. 바로 밑에 섰으면 도착한 것이다.
        ; 밑까지 가지 못하고 멈췄으면 벽이나 단의 옆면에 막힌 것일 수 있어 길을 한 번만 찾아본다.
        float flatDistance = GetFlatDistance(Self.GetPositionX(), Self.GetPositionY(), player)
        bool isBelow = !trackStuck && flatDistance <= GetApproachDistance()
        bool isUnderfoot = isBelow && DetourCount == 0 && flatDistance <= GetFollowRadius()
        if isUnderfoot || (isBelow && StayedBelowGoal && IsAtGoal(player))
            ResetApproachTracking()
            ApproachPlayer(player)
        elseif IsTooSoonToJudge()
            if DetourCount > 0
                TakeDetour()
            else
                ApproachPlayer(player)
            endif
        else
            bool still = HasStoodStill()
            if DetourCount > 0 && !wasDetouring
                ; 이 검사가 도는 사이에 HandleBlocked가 길 찾기를 시작했다. 다음 검사부터 센다.
                TakeDetour()
            elseif DetourCount > 0
                ContinueDetour(player, dist, still, isBelow)
            elseif still && !LooksStuck
                LooksStuck = true
                ApproachPlayer(player)
            elseif trackStuck && IsApproachStuck(dist) && !rescuedHere
                RescueToPlayer(player)
            elseif still
                StartDetour(player)
            else
                LooksStuck = false
                if !trackStuck
                    ForgetApproachProgress()
                endif
                ApproachPlayer(player)
            endif
        endif
    else
        bool cameByDetour = DetourCount > 0
        RescuedToGoal = false
        ResetApproachTracking()
        if cameByDetour
            ApproachPlayer(player)
        endif
    endif
EndFunction
