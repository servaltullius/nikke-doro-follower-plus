Scriptname DoroHealer extends Actor
{도로롱이 주기적으로 플레이어 HP를 체크하여 회복해줌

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

float LastNotifyTime = -9999.0
float LastHealTime = -9999.0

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
    {DoroFollowerController가 다음 HP 검사 시점을 잡을 때 사용한다.
     0이나 음수로 잘못 설정되어도 공용 타이머가 폭주하지 않도록 클램프한다.}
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

Function RepairSessionTimers(float now)
    {Utility.GetCurrentRealTime()은 게임을 다시 켜면 0부터 시작하므로,
     저장된 타임스탬프가 미래로 보이면 즉시 사용 가능하도록 되돌린다.}
    if LastHealTime > now
        LastHealTime = now - GetHealCooldown()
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

Function RunHealCheck()
    {DoroFollowerController의 틱에서 호출된다. 스스로 다음 실행을 예약하지 않는다.}
    if !IsActiveFollower()
        return
    endif

    Actor player = Game.GetPlayer()
    if player == None
        return
    endif

    float now = Utility.GetCurrentRealTime()
    RepairSessionTimers(now)

    if Self.GetDistance(player) > GetHealRange()
        return
    endif

    float hpPercent = player.GetActorValuePercentage("Health")
    if hpPercent > GetHealThreshold()
        return
    endif

    if (now - LastHealTime) < GetHealCooldown()
        return
    endif

    float healAmount = GetHealAmount(player, hpPercent)
    if healAmount <= 0.0
        return
    endif

    player.RestoreActorValue("Health", healAmount)
    LastHealTime = now

    if (now - LastNotifyTime) >= GetNotifyCooldown()
        Debug.Notification("도로롱이 당신을 치유합니다! (+" + healAmount as int + " HP)")
        LastNotifyTime = now
    endif
EndFunction
