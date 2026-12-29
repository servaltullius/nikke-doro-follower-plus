Scriptname DoroHealer extends Actor
{도로롱이 멈춰 서서 허리에 손을 얹고 플레이어를 치유하고, 많이 치유하면 지쳐서 쉰다

치유할 때는 그 자리에 세운다. 달려서 따라오는 동안에는 세우지 않고, 네발로 움직이며 치유하지 않는다.

상태는 팩션으로만 나타낸다. OAR가 같은 팩션을 보고 자세를 바꾸므로 화면과 스크립트가 어긋나지 않는다.
  평소 -> DoroCheerFaction(서서 치유) -> DoroTiredFaction(엎드려 쉼) -> 평소

이 스크립트는 update 타이머를 소유하지 않는다. Papyrus의 update 등록은 Form 단위이므로
(Form.psc: "All scripts attached to this form will get the update events") 같은 액터에 붙은
여러 스크립트가 각자 등록/해제하면 서로의 타이머를 덮어쓴다. 따라서 등록 주체는
DoroFollowerController 하나뿐이며, 이 스크립트는 RunHealCheck()로 호출당한다.}

float Property HealThreshold = 0.75 Auto
{플레이어 HP가 이 비율 이하이면 힐}

float Property HealPercent = 0.15 Auto
{최대 체력 대비 회복 비율}

float Property MinHealAmount = 30.0 Auto
{퍼센트 계산 결과가 너무 낮을 때의 최소 회복량}

float Property MaxHealAmount = 60.0 Auto
{퍼센트 계산 결과가 너무 높을 때의 최대 회복량}

float Property HealCooldown = 3.0 Auto
{실제 힐 발동 최소 간격 (초)}

float Property CheckInterval = 2.0 Auto
{일반 상태 HP 체크 주기 (초)}

float Property CombatCheckInterval = 1.0 Auto
{전투 중 HP 체크 주기 (초)}

float Property HealRange = 1200.0 Auto
{힐 가능 범위 (유닛)}

float Property NotifyCooldown = 30.0 Auto
{알림 최소 간격 (초)}

Faction Property DoroActiveFaction Auto
{도로롱 전용 동행 상태 팩션}

Faction Property DoroWaitFaction Auto
{도로롱 전용 대기 상태 팩션}

Faction Property DoroCheerFaction Auto
{제자리에 서서 치유하는 동안 들어가는 팩션. OAR DoroCheer가 이 팩션을 본다}

Faction Property DoroTiredFaction Auto
{지쳐서 엎드려 쉬는 동안 들어가는 팩션. OAR DoroTired가 이 팩션을 본다}

Faction Property DoroTirelessFaction Auto
{쉬지 않고 치유하도록 대화로 바꾼 상태}

SoundDescriptor Property DrinkSound Auto
{마실 것의 사용 소리 (ITMPotionUse). 술과 물약은 음식 표시가 있어도 이 소리로 걸러 간식에서 뺀다}

float Property CheerLeadTime = 0.7 Auto
{포즈를 시작하고 첫 치유가 들어갈 때까지의 시간 (초)}

float Property StillSpeed = 8.0 Auto
{이보다 느리면 멈춰 있는 것으로 본다 (초당 유닛). 가장 느린 걸음이 18쯤이다}

float Property WalkSpeed = 60.0 Auto
{이보다 느리게 다가오는 중이면 그 자리에 세워 치유한다 (초당 유닛). 걸음은 18쯤, 속보는 170쯤이다}

float Property LeashDistance = 250.0 Auto
{서서 치유하는 동안 플레이어가 이만큼 더 멀어지면 풀어 주고 따라가게 한다 (유닛)}

float Property MoveCheckInterval = 0.5 Auto
{치유가 필요한 동안 움직임을 확인하는 주기 (초)}

float Property HealsUntilTired = 6.0 Auto
{쉬지 않고 이만큼 치유하면 지친다}

float Property RestSecondsPerHeal = 20.0 Auto
{치유 한 번의 피로가 풀리는 데 걸리는 실제 시간 (초)}

float Property RestHoursPerHeal = 0.15 Auto
{치유 한 번의 피로가 풀리는 데 걸리는 게임 시간. 잠자기나 기다리기 한 시간이면 모두 풀린다}

float LastNotifyTime = -9999.0
float HealReadyTime = 0.0

; 아직 쉬어서 풀지 못한 치유 횟수. 구 세이브에서 0으로 시작해도 기운이 가득한 상태가 된다.
float Fatigue = 0.0
float LastRestRealTime = 0.0
float LastRestGameTime = 0.0

; 지친 뒤 충분히 쉴 때까지 참이다. 대기나 해산으로 엎드린 자세를 풀어도 남은 휴식은 이어진다.
bool NeedsRest = false

; 지난 검사 때의 자리와 시각. 다음 검사에서 그동안의 속도를 구한다.
float LastX = 0.0
float LastY = 0.0
float LastMoveCheckTime = 0.0

; 치유해야 하는데 달려서 따라가는 중이라 느려지기를 기다린다.
bool WaitsToStand = false

; 물에 떠서 치유하는 중이다. 서지 않으므로 팩션으로는 알 수 없다.
bool HealsAfloat = false

; 서기 시작했을 때 플레이어까지의 거리
float StandDistance = 0.0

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

    return !IsWaiting()
EndFunction

bool Function IsWaiting()
    return DoroWaitFaction != None && Self.IsInFaction(DoroWaitFaction)
EndFunction

bool Function IsCombatActive()
    Actor player = Game.GetPlayer()
    return Self.IsInCombat() || (player != None && player.IsInCombat())
EndFunction

bool Function IsCheering()
    return DoroCheerFaction != None && Self.IsInFaction(DoroCheerFaction)
EndFunction

bool Function IsTired()
    return DoroTiredFaction != None && Self.IsInFaction(DoroTiredFaction)
EndFunction

bool Function IsTireless()
    return DoroTirelessFaction != None && Self.IsInFaction(DoroTirelessFaction)
EndFunction

Function SetMembership(Faction poseFaction, bool member)
    if poseFaction == None || Self.IsInFaction(poseFaction) == member
        return
    endif

    if member
        Self.AddToFaction(poseFaction)
    else
        Self.RemoveFromFaction(poseFaction)
    endif
EndFunction

Function SetTireless(bool tireless)
    {대화에서 호출된다. 지쳐 있었다면 다음 검사에서 바로 일어난다.}
    SetMembership(DoroTirelessFaction, tireless)
    if tireless
        Debug.Notification("도로롱이 쉬지 않고 치유합니다.")
    else
        Debug.Notification("도로롱이 지치면 쉬면서 치유합니다.")
    endif
EndFunction

float Function GetHoldRadius()
    {플레이어가 이 거리 안에 있는 동안에는 서 있는 자리를 지킨다.}
    return StandDistance + ClampFloat(LeashDistance, 100.0, 1000.0)
EndFunction

Function HoldPosition(Actor player)
    {따라붙기 시작하는 반경을 넓혀 그 자리에 멈추게 한다.
     SetDontMove로 묶으면 몸만 멈추고 걷거나 달리는 동작은 제자리에서 계속 나온다.}
    float radius = GetHoldRadius()
    Self.ClearKeepOffsetFromActor()
    Self.KeepOffsetFromActor(player, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, radius, radius)
EndFunction

Function StandUp(Actor player)
    {그 자리에 세운다. 이동 동작은 네발 그대로라 멈추는 순간 두 발로 일어선다.
     곁에 선 플레이어를 쳐다보면 목이 천장을 볼 만큼 꺾이므로 서 있는 동안에는 쳐다보지 않게 한다.
     팩션보다 먼저 꺼야 그 사이에 명령이 끼어들어도 StandDown이 되돌린다.}
    Self.SetHeadTracking(false)
    SetMembership(DoroCheerFaction, true)
    StandDistance = Self.GetDistance(player)
    HoldPosition(player)
EndFunction

bool Function LeaveStance()
    {선 자세만 끝낸다. 서 있었으면 true를 돌려준다.}
    if !IsCheering()
        return false
    endif

    SetMembership(DoroCheerFaction, false)
    Self.SetHeadTracking(true)
    return true
EndFunction

Function StandDown()
    {평소의 따라가기로 되돌린다.}
    if !LeaveStance()
        return
    endif

    Actor me = Self as Actor
    DoroAutoTeleport followModule = me as DoroAutoTeleport
    if followModule != None
        followModule.RefreshFollowMode()
    endif
EndFunction

Function EndPoses(bool resumesFollow)
    {대기나 해산처럼 치유 검사가 멈추는 상태로 갈 때 자세를 되돌린다. 피로와 남은 휴식은 그대로 두고 시간으로 푼다.
     resumesFollow가 false면 따라가기는 건드리지 않는다.}
    if resumesFollow
        StandDown()
    else
        LeaveStance()
    endif
    SetMembership(DoroTiredFaction, false)
    HealsAfloat = false
EndFunction

float Function GetCheckInterval()
    {DoroFollowerController가 다음 HP 검사 시점을 잡을 때 사용한다.
     0이나 음수로 잘못 설정되어도 공용 타이머가 폭주하지 않도록 클램프한다.}
    if WaitsToStand
        return GetMoveCheckInterval()
    elseif IsCheering() || HealsAfloat
        return ClampFloat(HealReadyTime - Utility.GetCurrentRealTime(), 0.1, GetMoveCheckInterval())
    elseif IsTired()
        return 3.0
    endif

    if IsCombatActive()
        return ClampFloat(CombatCheckInterval, 0.5, 30.0)
    endif

    return ClampFloat(CheckInterval, 0.5, 30.0)
EndFunction

float Function GetHealThreshold()
    if HealThreshold < 0.7 || HealThreshold > 0.95
        return 0.75
    endif

    return HealThreshold
EndFunction

float Function GetHealCooldown()
    if HealCooldown <= 0.0 || HealCooldown > 4.0
        return 3.0
    endif

    return HealCooldown
EndFunction

float Function GetHealRange()
    if HealRange < 1000.0 || HealRange > 4096.0
        return 1200.0
    endif

    return HealRange
EndFunction

float Function GetNotifyCooldown()
    return ClampFloat(NotifyCooldown, 1.0, 600.0)
EndFunction

float Function GetMoveCheckInterval()
    return ClampFloat(MoveCheckInterval, 0.25, 3.0)
EndFunction

float Function GetHealsUntilTired()
    return ClampFloat(HealsUntilTired, 1.0, 100.0)
EndFunction

Function RepairSessionTimers(float now)
    {Utility.GetCurrentRealTime()은 게임을 다시 켜면 0부터 시작하므로,
     저장된 타임스탬프가 미래로 보이면 즉시 사용 가능하도록 되돌린다.}
    if HealReadyTime > now + GetHealCooldown()
        HealReadyTime = now
    endif

    if LastRestRealTime > now
        LastRestRealTime = now
    endif

    if LastNotifyTime > now
        LastNotifyTime = now - GetNotifyCooldown()
    endif
EndFunction

float Function GetHealAmount(Actor player, float hpPercent)
    if player == None || hpPercent <= 0.0
        return 0.0
    endif

    float currentHealth = player.GetActorValue("Health")
    float estimatedMaxHealth = currentHealth / hpPercent
    float healAmount = estimatedMaxHealth * HealPercent

    if healAmount < MinHealAmount
        return MinHealAmount
    elseif healAmount > MaxHealAmount
        return MaxHealAmount
    endif

    return healAmount
EndFunction

Function RecoverFatigue(float now)
    {실제 시간과 게임 시간 중 더 많이 쉰 쪽으로 피로를 푼다. 치유하는 동안에는 쉬지 못한다.}
    float gameNow = Utility.GetCurrentGameTime()
    if !IsCheering() && !HealsAfloat
        float rested = (now - LastRestRealTime) / ClampFloat(RestSecondsPerHeal, 1.0, 3600.0)
        float restedInGame = (gameNow - LastRestGameTime) * 24.0 / ClampFloat(RestHoursPerHeal, 0.01, 24.0)
        if restedInGame > rested
            rested = restedInGame
        endif

        Fatigue = ClampFloat(Fatigue - rested, 0.0, GetHealsUntilTired())
    endif

    LastRestRealTime = now
    LastRestGameTime = gameNow
EndFunction

bool Function EatSnack()
    {도로롱 소지품에서 음식 하나를 꺼내 먹고 피로를 모두 푼다. 따로 맡긴 보관함은 건드리지 않는다.}
    int index = Self.GetNumItems()
    while index > 0
        index -= 1
        Potion snack = Self.GetNthForm(index) as Potion
        if snack != None && snack.IsFood() && snack.GetUseSound() != DrinkSound && Self.GetItemCount(snack) > 0
            Self.RemoveItem(snack, 1, true)
            Fatigue = 0.0
            Debug.Notification("도로롱이 간식을 먹고 기운을 차렸습니다! (" + snack.GetName() + ")")
            return true
        endif
    endwhile

    return false
EndFunction

bool Function IsRested()
    return IsTireless() || Fatigue <= GetHealsUntilTired() * 0.5 || EatSnack()
EndFunction

bool Function NeedsHealing(Actor player)
    if player == None || Self.GetDistance(player) > GetHealRange()
        return false
    endif

    float hpPercent = player.GetActorValuePercentage("Health")
    return hpPercent > 0.0 && hpPercent <= GetHealThreshold()
EndFunction

float Function MeasureSpeed(float now)
    {지난 검사부터 지금까지의 평균 속도 (초당 유닛). 비교할 자리가 없으면 달리는 중으로 본다.}
    float hereX = Self.GetPositionX()
    float hereY = Self.GetPositionY()
    float speed = 9999.0
    if LastMoveCheckTime > 0.0 && now > LastMoveCheckTime
        speed = Math.sqrt((hereX - LastX) * (hereX - LastX) + (hereY - LastY) * (hereY - LastY)) / (now - LastMoveCheckTime)
    endif

    LastX = hereX
    LastY = hereY
    LastMoveCheckTime = now
    return speed
EndFunction

Function PrepareHeal(float now)
    {포즈를 잡을 시간을 두고 치유한다. 앞선 치유의 간격이 더 남았으면 그대로 지킨다.}
    float poseReady = now + ClampFloat(CheerLeadTime, 0.1, GetHealCooldown())
    if HealReadyTime < poseReady
        HealReadyTime = poseReady
    endif
EndFunction

Function HealPlayer(Actor player, float now)
    float healAmount = GetHealAmount(player, player.GetActorValuePercentage("Health"))
    ; 치유량을 재는 동안 대기나 해산 명령이 끼어들었으면 치유하지 않는다.
    if healAmount <= 0.0 || !IsActiveFollower()
        return
    endif

    player.RestoreActorValue("Health", healAmount)
    HealReadyTime = now + GetHealCooldown()
    if !IsTireless()
        Fatigue += 1.0
    endif

    if (now - LastNotifyTime) >= GetNotifyCooldown()
        Debug.Notification("도로롱이 당신을 치유합니다! (+" + healAmount as int + " HP)")
        LastNotifyTime = now
    endif
EndFunction

Function UpdateHealing(float now)
    float speed = MeasureSpeed(now)
    if NeedsRest || IsTired()
        if !IsRested()
            SetMembership(DoroTiredFaction, true)
            return
        endif
        NeedsRest = false
        SetMembership(DoroTiredFaction, false)
    elseif !IsTireless() && Fatigue >= GetHealsUntilTired()
        NeedsRest = true
        StandDown()
        SetMembership(DoroTiredFaction, true)
        Debug.Notification("도로롱이 지쳐서 엎드려 쉽니다.")
        return
    endif

    Actor player = Game.GetPlayer()
    if !NeedsHealing(player)
        StandDown()
        return
    endif

    if Self.IsSwimming()
        ; 물에서는 설 수 없다. 물살이 가만히 있는 몸도 초당 70쯤 옮기므로 느려지기를 기다리면 치유하지 못한다.
        StandDown()
        HealsAfloat = true
        if now >= HealReadyTime
            HealPlayer(player, now)
        endif
        return
    endif

    if !IsCheering()
        if speed > ClampFloat(WalkSpeed, 20.0, 150.0)
            WaitsToStand = true
        else
            StandUp(player)
            PrepareHeal(now)
        endif
        return
    endif

    if Self.GetDistance(player) > GetHoldRadius()
        StandDown()
        WaitsToStand = true
        LastMoveCheckTime = 0.0 ; 서 있던 동안의 자리로 재면 느리게 나와 곧바로 다시 선다
        return
    endif

    if speed > ClampFloat(StillSpeed, 4.0, 15.0)
        ; 아직 멈추는 중이거나, 지역 이동 같은 다른 처리가 따라가기를 되돌렸다.
        HoldPosition(player)
        PrepareHeal(now)
        return
    endif

    if now >= HealReadyTime
        HealPlayer(player, now)
    endif
EndFunction

Function RunHealCheck()
    {DoroFollowerController의 틱에서 호출된다. 스스로 다음 실행을 예약하지 않는다.}
    float now = Utility.GetCurrentRealTime()
    RepairSessionTimers(now)
    RecoverFatigue(now)
    WaitsToStand = false
    HealsAfloat = false

    if IsActiveFollower()
        UpdateHealing(now)
    endif

    ; 검사 도중에 대기나 해산 명령이 끼어들 수 있다. 그 뒤로는 틱이 없으므로 여기서 자세를 정리한다.
    ; 명령이 끝낸 따라가기를 이 검사가 뒤늦게 다시 걸었을 수 있어 그것도 명령대로 맞춘다.
    if !IsActiveFollower()
        Actor me = Self as Actor
        DoroFollowerController controller = me as DoroFollowerController
        if controller != None
            controller.ApplyCurrentMode()
        endif
    endif
EndFunction
