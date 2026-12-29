Scriptname DoroFollowerController extends Actor
{도로롱 전용 팔로우/대기/해산 상태 제어

이 스크립트가 도로롱 액터의 update 타이머를 단독으로 소유한다.
Papyrus의 update 등록은 Form 단위이므로(Form.psc: "All scripts attached to this form will
get the update events" / "Unregister for OnUpdate events, all attached scripts will stop
getting update events") 같은 액터에 붙은 여러 스크립트가 각자 등록하면 서로의 타이머를
덮어쓰고, 하나가 해제하면 전부 멈춘다.

따라서 RegisterForSingleUpdate / UnregisterForUpdate 호출은 ScheduleTick() 안에만 존재한다.
DoroAutoTeleport와 DoroHealer는 각자의 due time에 맞춰 여기서 호출된다.}

Faction Property DoroActiveFaction Auto
{도로롱과 함께 여행 중일 때 추가되는 전용 팩션}

Faction Property DoroWaitFaction Auto
{도로롱이 기다리는 중일 때 추가되는 전용 팩션}

Faction Property CurrentFollowerFaction Auto
{기존 세이브 마이그레이션용 바닐라 팔로워 팩션}

DialogueFollowerScript Property DialogueFollower Auto
{기존 세이브의 바닐라 동물 팔로워 alias/슬롯을 안전하게 해제할 때 사용하는 퀘스트}

; 루프 효과음은 스크립트가 재생하지 않는다. 도로롱 NPC가 CSCR로 상속하는 오디오 템플릿
; (AudioTemplateDORO, CSDT 7 → SNDR DORO_SkeeverBreatheLP)을 엔진이 로드/언로드에 맞춰 재생한다.
; 스크립트에서도 Play하면 같은 루프가 두 겹으로 들린다. 볼륨은 SNDR 정적 감쇠로 조절한다.

float Property FollowCatchUpRadius = 120.0 Auto
{플레이어와 너무 멀어지면 다시 따라붙는 반경}

float Property FollowRadius = 48.0 Auto
{플레이어 근처에서 유지하려는 반경}

float Property LoadRecoveryDelay = 0.75 Auto
{로딩 직후 셀/지형이 안정된 뒤 위치 복구를 시도할 때까지의 대기 시간}

float Property LoadRecoveryDistance = 1800.0 Auto
{로딩 복구 시에만 강제 위치 복구를 허용하는 최소 거리}

float Property LoadRecoveryVerticalDistance = 160.0 Auto
{구 세이브의 스크립트 상태 호환성을 위해 유지한다.
 근접한 수직 차이는 즉시 이동하지 않고 DoroAutoTeleport의 접근 진전 추적으로 판정한다.}

float Property LoadRecoveryOffsetY = 120.0 Auto
{로딩 복구 시 플레이어와 액터 충돌 캡슐이 겹치지 않도록 옆으로 띄우는 거리}

float Property LoadRecoveryOffsetZ = 24.0 Auto
{작은 동물형 액터가 바닥에 박히지 않도록 약간 위로 띄우는 높이}

float Property UnloadedTickInterval = 5.0 Auto
{3D가 언로드된 동안 사용하는 느린 틱 주기. 언로드 중에도 틱을 유지해야
 MoveToIfUnloaded 기반 원거리 복귀가 동작한다.}

float TeleportDueTime = 0.0
float HealDueTime = 0.0
float LoadRecoveryDueTime = 0.0
float PassiveRefreshDueTime = 0.0
bool Ticking = false

float Function ClampFloat(float value, float low, float high)
    if value < low
        return low
    elseif value > high
        return high
    endif

    return value
EndFunction

DoroAutoTeleport Function GetTeleportModule()
    {같은 액터에 붙은 형제 스크립트를 얻는다. 형제 타입끼리는 직접 캐스팅할 수 없으므로
     공통 상위 타입인 Actor를 거친다.}
    Actor me = Self as Actor
    return me as DoroAutoTeleport
EndFunction

DoroHealer Function GetHealerModule()
    Actor me = Self as Actor
    return me as DoroHealer
EndFunction

Function ScheduleTick(float delay)
    {이 모드에서 update 타이머를 만지는 유일한 지점.}
    if !ResolveLegacyState(false)
        StopTicking()
        return
    endif

    UnregisterForUpdate()
    RegisterForSingleUpdate(ClampFloat(delay, 0.1, 60.0))
    Ticking = true
EndFunction

Function StopTicking()
    {틱이 없으면 세워 둔 도로롱을 풀어 줄 곳도 없으므로 자세를 함께 끝낸다.}
    UnregisterForUpdate()
    EndHealerPoses()
    if Ticking && HasManagedHumanFollowerState()
        ; 다른 팔로워 시스템이 방금 데려갔다. 우리가 걸어 둔 따라가기는 패키지보다 앞서므로 남겨 두면
        ; 그 시스템의 대기 명령이 듣지 않는다. 틱이 돌던 때 한 번만 거두어, 뒤에 그 시스템이 건 것은 지우지 않는다.
        Self.ClearKeepOffsetFromActor()
    endif
    Ticking = false
EndFunction

Function ScheduleNextTick(float now)
    if !IsFollowing()
        ; 대기/해산 상태에서는 폴링을 완전히 멈춘다.
        ; 대화 프래그먼트가 StartFollowing()에서 WakeUp()으로 다시 깨운다.
        StopTicking()
        return
    endif

    if !Self.Is3DLoaded()
        ScheduleTick(ClampFloat(UnloadedTickInterval, 1.0, 30.0))
        return
    endif

    float due = TeleportDueTime
    if HealDueTime < due
        due = HealDueTime
    endif

    if LoadRecoveryDueTime > 0.0 && LoadRecoveryDueTime < due
        due = LoadRecoveryDueTime
    endif

    ScheduleTick(due - now)
EndFunction

Function WakeUp()
    {상태가 바뀌어 즉시 재평가가 필요할 때 사용한다.}
    float now = Utility.GetCurrentRealTime()
    TeleportDueTime = now
    HealDueTime = now
    ScheduleNextTick(now)
EndFunction

float Function GetMaxCheckHorizon()
    {teleport/heal의 due time이 정상적으로 놓일 수 있는 최대 거리.
     DoroAutoTeleport/DoroHealer의 GetCheckInterval()이 30.0으로 클램프되므로 그 값과 같아야 한다.}
    return 30.0
EndFunction

float Function GetMaxLoadRecoveryHorizon()
    {로드 복구 due time의 최대 거리. QueueLoadRecovery()의
     ClampFloat(LoadRecoveryDelay, 0.1, 10.0) 상한과 같아야 한다.}
    return 10.0
EndFunction

float Function GetPassiveRefreshInterval()
    {틱에서 passive 설정을 다시 거는 안전망 주기. 상태 전환(OnLoad/OnCellAttach/명령)과
     전투 시작(OnCombatStateChanged)은 즉시 적용하므로, 틱마다 반복할 필요가 없다.}
    return 30.0
EndFunction

float Function GetFallbackInterval()
    {형제 스크립트를 얻지 못했을 때 due time을 밀어줄 간격.
     이 값이 없으면 due가 영원히 과거에 머물러 ScheduleTick의 하한 0.1초가
     그대로 주기가 되고, 초당 10회 틱이 영구화된다.}
    return 5.0
EndFunction

Function RepairDueTimes(float now)
    {Utility.GetCurrentRealTime()은 게임을 다시 켜면 0부터 다시 흐른다. 그래서 이전 세션에서
     저장된 due time이 새 세션의 시계로는 '미래'로 보이고, 그 차이만큼 폴링이 통째로 멈춘다.

     문턱은 넉넉히 잡으면 안 된다. 유효한 due 지평은 위 두 게터가 정의하는 30초/10초뿐이고,
     그보다 먼 due는 반드시 이전 세션의 잔재이므로 즉시 실행 가능하도록 되돌린다.}
    if TeleportDueTime > now + GetMaxCheckHorizon()
        TeleportDueTime = now
    endif

    if HealDueTime > now + GetMaxCheckHorizon()
        HealDueTime = now
    endif

    if LoadRecoveryDueTime > now + GetMaxLoadRecoveryHorizon()
        LoadRecoveryDueTime = now
    endif

    if PassiveRefreshDueTime > now + GetPassiveRefreshInterval()
        PassiveRefreshDueTime = now
    endif
EndFunction

Function ApplyPassiveMode()
    {passive 설정의 유일한 주체. 헬퍼 스크립트는 이 값들을 건드리지 않는다.
     충돌 해제는 호출자(ApplyCurrentMode, OnUpdate)가 먼저 적용한다.
     Confidence가 0이면 적을 보기만 해도 패키지와 상관없이 달아나 기다리는 자리를 떠난다.
     4면 달아나지 않는다. Aggression이 0이라 먼저 싸우지도 않는다.}
    Self.SetGhost(true)
    Self.SetPlayerTeammate(false, false)
    Self.SetActorValue("Aggression", 0.0)
    Self.SetActorValue("Assistance", 0.0)
    Self.SetActorValue("Confidence", 4.0)

    if Self.GetCombatState() != 0
        Self.StopCombat()
        Self.StopCombatAlarm()
    endif
EndFunction

bool Function EnsureCharacterCollisionDisabled()
    {셀 전환이나 텔레포트로 캐릭터 컨트롤러가 다시 만들어져도 재적용한다.
     false는 아직 3D/컨트롤러가 준비되지 않았다는 뜻이며 다음 이벤트나 틱에서 다시 시도한다.}
    return DoroCollision.SetCharacterCollisionDisabled(Self, true)
EndFunction

bool Function EnsureRaisedLimbs()
    {치유 포즈나 달리기에서 손발이 원본 동작만큼 올라가게 한다. 3D가 다시 만들어지면 풀리므로
     충돌 해제와 함께 재적용한다. false면 발 맞춤이 아직 준비되지 않은 것이며 다음 틱에서 다시 시도한다.}
    return DoroCollision.LiftFootIkHeightLimit(Self)
EndFunction

Function ClearPassiveMode()
    {해산하면 맞을 수 있으므로 Confidence를 NPC 레코드의 값으로 되돌려 달아나게 한다.}
    Self.SetGhost(false)
    Self.SetPlayerTeammate(false, false)
    Self.SetActorValue("Confidence", 0.0)

    if Self.GetCombatState() != 0
        Self.StopCombat()
        Self.StopCombatAlarm()
    endif
EndFunction

bool Function IsActiveFollower()
    return DoroActiveFaction != None && Self.IsInFaction(DoroActiveFaction)
EndFunction

bool Function IsWaiting()
    return DoroWaitFaction != None && Self.IsInFaction(DoroWaitFaction)
EndFunction

bool Function IsFollowing()
    return IsActiveFollower() && !IsWaiting()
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

float Function GetLoadRecoveryDistance()
    if LoadRecoveryDistance < 1500.0 || LoadRecoveryDistance > 4000.0
        return 1800.0
    endif

    return LoadRecoveryDistance
EndFunction

float Function GetLoadRecoveryVerticalDistance()
    if LoadRecoveryVerticalDistance < 120.0 || LoadRecoveryVerticalDistance > 320.0
        return 160.0
    endif

    return LoadRecoveryVerticalDistance
EndFunction

float Function GetLoadRecoveryOffsetY()
    ; 구 세이브의 48.0도 안전한 배치 간격으로 올린다.
    if LoadRecoveryOffsetY < 96.0 || LoadRecoveryOffsetY > 160.0
        return 120.0
    endif

    return LoadRecoveryOffsetY
EndFunction

float Function GetLoadRecoveryOffsetZ()
    if LoadRecoveryOffsetZ <= 0.0 || LoadRecoveryOffsetZ > 48.0
        return 24.0
    endif

    return LoadRecoveryOffsetZ
EndFunction

bool Function NeedsLoadRecovery()
    Actor player = Game.GetPlayer()
    if player == None || !IsFollowing()
        return false
    endif

    if !Self.Is3DLoaded()
        return true
    endif

    return Self.GetDistance(player) > GetLoadRecoveryDistance()
EndFunction

Function RemoveLegacyFollowerFaction()
    if CurrentFollowerFaction != None && Self.IsInFaction(CurrentFollowerFaction)
        Self.RemoveFromFaction(CurrentFollowerFaction)
    endif
EndFunction

DialogueFollowerScript Function GetDialogueFollowerQuest()
    {새 프로퍼티가 기존 세이브에 아직 채워지지 않은 경우에도 Skyrim.esm의 원본 퀘스트를 찾는다.}
    if DialogueFollower != None
        return DialogueFollower
    endif

    Quest followerQuest = Game.GetFormFromFile(0x000750BA, "Skyrim.esm") as Quest
    if followerQuest == None
        return None
    endif

    return followerQuest as DialogueFollowerScript
EndFunction

bool Function HasLegacyFollowerState()
    if CurrentFollowerFaction != None && Self.IsInFaction(CurrentFollowerFaction)
        return true
    endif

    DialogueFollowerScript followerQuest = GetDialogueFollowerQuest()
    if followerQuest == None || followerQuest.pAnimalAlias == None
        return false
    endif

    return followerQuest.pAnimalAlias.GetReference() == Self
EndFunction

bool Function HasManagedHumanFollowerState()
    {다른 팔로워 시스템이 바닐라 일반 팔로워 alias로 도로롱을 관리하는지 확인한다.
     이 alias와 PlayerFollowerCount는 이 모드가 소유하지 않으므로 절대 임의로 해제하지 않는다.}
    DialogueFollowerScript followerQuest = GetDialogueFollowerQuest()
    if followerQuest == None || followerQuest.pFollowerAlias == None
        return false
    endif

    return followerQuest.pFollowerAlias.GetReference() == Self
EndFunction

Function RollbackLegacyMigration(bool addedActiveFaction, bool addedWaitFaction)
    {실패한 이번 시도에서 새로 추가한 팩션만 되돌린다. 기존 partial 상태는 보존한다.}
    if addedWaitFaction && DoroWaitFaction != None && Self.IsInFaction(DoroWaitFaction)
        Self.RemoveFromFaction(DoroWaitFaction)
    endif

    if addedActiveFaction && DoroActiveFaction != None && Self.IsInFaction(DoroActiveFaction)
        Self.RemoveFromFaction(DoroActiveFaction)
    endif
EndFunction

bool Function MigrateLegacyFollower()
    {구 1.1은 SetAnimal()로 바닐라 동물 alias/슬롯을 잡은 뒤 CurrentFollowerFaction을
     추가했다. 새 팩션 상태를 먼저 확정한 다음에만 구 상태를 제거한다.}
    DialogueFollowerScript followerQuest = GetDialogueFollowerQuest()

    ; 하나라도 바인딩되지 않았으면 구 상태를 그대로 둔다. ApplyCurrentMode의 비활성 분기도
    ; CurrentFollowerFaction을 임의로 제거하지 않으므로 다음 로드에서 다시 시도할 수 있다.
    if CurrentFollowerFaction == None || DoroActiveFaction == None || DoroWaitFaction == None
        return false
    endif

    if followerQuest == None
        return false
    endif

    ReferenceAlias managedFollowerAlias = followerQuest.pFollowerAlias
    ReferenceAlias legacyAnimalAlias = followerQuest.pAnimalAlias
    GlobalVariable playerAnimalCount = followerQuest.pPlayerAnimalCount
    if managedFollowerAlias == None || legacyAnimalAlias == None || playerAnimalCount == None
        return false
    endif

    ; CurrentFollowerFaction만으로는 구 동물 상태와 일반 팔로워 상태를 구분할 수 없다.
    ; 일반 alias가 실제로 도로롱을 소유하면 해당 시스템의 상태를 보존하고 이전을 중단한다.
    if managedFollowerAlias.GetReference() == Self
        return false
    endif

    bool hasLegacyFaction = Self.IsInFaction(CurrentFollowerFaction)
    bool legacyAliasIsDoro = legacyAnimalAlias.GetReference() == Self
    if !hasLegacyFaction && !legacyAliasIsDoro
        return false
    endif

    bool wasWaiting = Self.GetActorValue("WaitingForPlayer") > 0.0
    bool addedActiveFaction = false
    bool addedWaitFaction = false

    if !Self.IsInFaction(DoroActiveFaction)
        Self.AddToFaction(DoroActiveFaction)
        if Self.IsInFaction(DoroActiveFaction)
            addedActiveFaction = true
        endif
    endif
    if !Self.IsInFaction(DoroActiveFaction)
        return false
    endif

    if wasWaiting && !Self.IsInFaction(DoroWaitFaction)
        Self.AddToFaction(DoroWaitFaction)
        if Self.IsInFaction(DoroWaitFaction)
            addedWaitFaction = true
        endif
    endif
    if wasWaiting && !Self.IsInFaction(DoroWaitFaction)
        RollbackLegacyMigration(addedActiveFaction, addedWaitFaction)
        return false
    endif

    if legacyAliasIsDoro
        ; DismissAnimal()은 사용자에게 바닐라 해산 메시지를 표시한다. 같은 정리만 조용히 한다.
        legacyAnimalAlias.UnregisterForUpdateGameTime()
        legacyAnimalAlias.Clear()
        if legacyAnimalAlias.GetReference() == Self
            if wasWaiting
                legacyAnimalAlias.RegisterForUpdateGameTime(72.0)
            endif
            RollbackLegacyMigration(addedActiveFaction, addedWaitFaction)
            return false
        endif

        playerAnimalCount.SetValue(0.0)
        Self.SetActorValue("Variable04", 0.0)
    endif

    Self.SetActorValue("WaitingForPlayer", 0.0)
    Self.SetPlayerTeammate(false, false)
    if hasLegacyFaction
        RemoveLegacyFollowerFaction()
    endif
    return true
EndFunction

bool Function ResolveLegacyState(bool showFailureNotification)
    {커스텀 상태를 실행하기 전에 외부 일반 팔로워 소유권과 구 동물 상태를 정리한다.
     실패하면 어떤 커스텀 틱이나 actor/package 변경도 진행하지 않는다.}
    if HasManagedHumanFollowerState()
        if showFailureNotification
            Debug.Notification("도로롱이 다른 팔로워 시스템에서 관리되고 있습니다.")
        endif
        return false
    endif

    if !HasLegacyFollowerState()
        return true
    endif

    if MigrateLegacyFollower()
        return true
    endif

    if showFailureNotification
        Debug.Notification("도로롱의 이전 추종 상태를 안전하게 이전하지 못했습니다.")
    endif
    return false
EndFunction

bool Function PrepareLegacyStateForCommand()
    {명시적인 새 추종 명령 전에 구 상태를 안전하게 정리한다. 실패하면 상태를 섞지 않는다.}
    return ResolveLegacyState(true)
EndFunction

Function StayHere()
    {기다리는 자리에 세운다. 함께하는 동안에는 제자리에 있는 패키지(DoroStayPackage)가 원래 자리로
     달려가려는 기본 패키지보다 먼저 골라지므로, 보통은 따라가기만 풀면 그 자리에 선다.
     갓 영입했거나 옛 세이브를 불러온 직후에는 아직 기본 패키지일 수 있다. 특히 해산한 채 싸움을 구경하던
     중(엔진의 Spectator 행동)에 영입하면 게임이 EvaluatePackage 요청을 받지 않는다. 그동안은 따라붙는
     반경을 아주 넓게 걸어 그 자리에 멈춰 두고, 패키지가 정말 바뀐 뒤에 푼다.}
    AnchorInWater()
    Actor player = Game.GetPlayer()
    if player != None
        float radius = GetStayHoldRadius()
        Self.KeepOffsetFromActor(player, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, radius, radius)
    endif
    Self.EvaluatePackage()
    ReleaseWhenStaying()
EndFunction

Function AnchorInWater()
    {물에 뜬 채 기다리면 물살에 떠내려가므로 그때만 SetDontMove로 묶는다.
     뭍에서는 묶지 않는다. 몸만 묶여서 걷거나 도는 동작이 제자리에서 끝나지 않는다.}
    Self.SetDontMove(Self.IsSwimming())
EndFunction

float Function GetStayHoldRadius()
    {같은 지역 어디에 있어도 따라붙지 않는 반경.}
    return 100000.0
EndFunction

Function ReleaseWhenStaying()
    {제자리 패키지로 바뀌었으면 따라가기를 푼다. 아직이면 바뀔 때 OnPackageStart가 다시 부른다.}
    Package stayPackage = Game.GetFormFromFile(0x00000DA8, "AE_StellarBlade_Doro.esp") as Package
    if stayPackage != None && Self.GetCurrentPackage() == stayPackage
        Self.ClearKeepOffsetFromActor()
    endif

    if IsFollowing()
        ; 푸는 사이에 동행 명령이 끼어들었다. 따라가기를 다시 건다.
        ApplyCurrentMode()
    endif
EndFunction

Function ApplyCurrentMode()
    Actor player = Game.GetPlayer()

    EnsureCharacterCollisionDisabled()
    EnsureRaisedLimbs()
    if !ResolveLegacyState(false)
        ; 구 상태를 완전하게 이전하지 못했거나 다른 시스템의 일반 alias가 도로롱을
        ; 소유하면 teammate/package는 그대로 두고 커스텀 타이머만 멈춘다.
        StopTicking()
        return
    endif

    DoroAutoTeleport teleportModule = GetTeleportModule()
    if teleportModule != None
        teleportModule.ResetApproachTracking()
    endif

    if IsActiveFollower()
        ApplyPassiveMode()
    endif

    if IsWaiting()
        EndHealerPoses()
        StayHere()
        Self.SetPlayerTeammate(false, false)
        return
    endif

    if IsActiveFollower()
        Self.SetDontMove(false)
        Self.SetPlayerTeammate(false, false)
        Self.ClearKeepOffsetFromActor()
        if player != None
            Self.KeepOffsetFromActor(player, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, GetFollowCatchUpRadius(), GetFollowRadius())
        endif
        ; 미리 제자리에 있는 패키지로 바꿔 둔다. 대기 명령 때 바꾸면 늦게 바뀌는 사이에 원래 자리로 달려간다.
        Self.EvaluatePackage()
        return
    endif

    EndHealerPoses()
    Self.ClearKeepOffsetFromActor()
    Self.SetDontMove(false)
    ClearPassiveMode()
    Self.EvaluatePackage()
EndFunction

Function EndHealerPoses()
    {치유 검사는 따라다닐 때만 돈다. 멈추기 전에 서 있거나 엎드린 자세를 되돌린다.}
    DoroHealer healerModule = GetHealerModule()
    if healerModule != None
        ; 다른 팔로워 시스템이 데려갔으면 자세만 끝내고 따라가기를 다시 걸지 않는다.
        healerModule.EndPoses(!HasManagedHumanFollowerState())
    endif
EndFunction

Function QueueLoadRecovery()
    float now = Utility.GetCurrentRealTime()
    RepairDueTimes(now)

    if !ResolveLegacyState(false)
        StopTicking()
        return
    endif

    if NeedsLoadRecovery()
        LoadRecoveryDueTime = now + ClampFloat(LoadRecoveryDelay, 0.1, 10.0)
    endif

    if TeleportDueTime < now
        TeleportDueTime = now
    endif

    if HealDueTime < now
        HealDueTime = now
    endif

    ScheduleNextTick(now)
EndFunction

Function PlaceNearPlayer(Actor player)
    if player == None
        return
    endif

    float offsetY = GetLoadRecoveryOffsetY()
    float offsetZ = GetLoadRecoveryOffsetZ()

    if Self.Is3DLoaded()
        Self.MoveTo(player, 0.0, offsetY, offsetZ, false)
        EnsureCharacterCollisionDisabled()
    else
        ; 언로드 중에는 캐릭터 컨트롤러가 없다. 3D가 붙으면 OnLoad/OnCellAttach가 적용한다.
        Self.MoveToIfUnloaded(player, 0.0, offsetY, offsetZ)
    endif
EndFunction

bool Function RecoverFollowPosition()
    {실제로 재배치했으면 true. 호출자는 같은 틱에서 또 옮기지 않기 위해 이 값을 봐야 한다.}
    Actor player = Game.GetPlayer()
    if player == None || !IsFollowing()
        return false
    endif

    if !NeedsLoadRecovery()
        return false
    endif

    PlaceNearPlayer(player)

    ApplyCurrentMode()
    return true
EndFunction

Function StartFollowing()
    if !PrepareLegacyStateForCommand()
        return
    endif

    if DoroActiveFaction != None && !Self.IsInFaction(DoroActiveFaction)
        Self.AddToFaction(DoroActiveFaction)
    endif

    if DoroWaitFaction != None && Self.IsInFaction(DoroWaitFaction)
        Self.RemoveFromFaction(DoroWaitFaction)
    endif

    DoroAutoTeleport teleportModule = GetTeleportModule()
    if teleportModule != None
        teleportModule.ForgetGoal()
    endif

    ApplyCurrentMode()
    WakeUp()
EndFunction

Function WaitHere()
    if !PrepareLegacyStateForCommand()
        return
    endif

    if DoroActiveFaction != None && !Self.IsInFaction(DoroActiveFaction)
        Self.AddToFaction(DoroActiveFaction)
    endif

    if DoroWaitFaction != None && !Self.IsInFaction(DoroWaitFaction)
        Self.AddToFaction(DoroWaitFaction)
    endif

    ApplyCurrentMode()
    ScheduleNextTick(Utility.GetCurrentRealTime())
EndFunction

Function DismissFollower()
    if !PrepareLegacyStateForCommand()
        return
    endif

    if DoroWaitFaction != None && Self.IsInFaction(DoroWaitFaction)
        Self.RemoveFromFaction(DoroWaitFaction)
    endif

    if DoroActiveFaction != None && Self.IsInFaction(DoroActiveFaction)
        Self.RemoveFromFaction(DoroActiveFaction)
    endif

    ApplyCurrentMode()
    ScheduleNextTick(Utility.GetCurrentRealTime())
EndFunction

Event OnInit()
    ApplyCurrentMode()
    QueueLoadRecovery()
EndEvent

Event OnLoad()
    ApplyCurrentMode()
    QueueLoadRecovery()
EndEvent

Event OnCellAttach()
    ApplyCurrentMode()
    QueueLoadRecovery()
EndEvent

Event OnUpdate()
    float now = Utility.GetCurrentRealTime()
    RepairDueTimes(now)

    if !ResolveLegacyState(false)
        StopTicking()
        return
    endif

    bool placedThisTick = false
    if LoadRecoveryDueTime > 0.0 && now >= LoadRecoveryDueTime
        LoadRecoveryDueTime = 0.0
        placedThisTick = RecoverFollowPosition()
    endif

    if IsFollowing()
        if !Self.Is3DLoaded()
            ; 언로드 상태에서는 거리 계산이 성립하지 않으므로 곧바로 플레이어 곁으로 옮긴다.
            ; 예전에는 OnUnload에서 타이머를 꺼버려 이 경로에 도달할 수 없었다.
            ;
            ; placedThisTick 검사가 없으면 로드 복구가 발동한 틱에서 재배치가 두 번 일어난다.
            ; MoveToIfUnloaded는 3D를 동기적으로 붙이지 않으므로 위에서 옮긴 직후에도
            ; !Is3DLoaded()가 여전히 참이라, PlaceNearPlayer가 중복 실행된다.
            ;
            ; 여기서는 위치만 옮긴다. 3D가 붙으면 OnLoad/OnCellAttach가 ApplyCurrentMode()로
            ; passive·팔로우·충돌 설정을 한 번에 적용하므로 언로드 중 매 틱 반복할 필요가 없다.
            if !placedThisTick
                Actor player = Game.GetPlayer()
                if player != None
                    PlaceNearPlayer(player)
                endif
            endif
        else
            ; 캐릭터 컨트롤러는 MoveTo 등으로 이벤트 없이 다시 만들어질 수 있어 매 틱 재적용한다.
            EnsureCharacterCollisionDisabled()

            ; passive 설정은 외부 요인으로 풀렸을 때를 위한 안전망으로만 주기적으로 다시 건다.
            ; 전투 상태에 남아 있으면 OnCombatStateChanged를 놓쳤을 수 있으므로 즉시 다시 건다.
            if now >= PassiveRefreshDueTime || Self.IsInCombat()
                ApplyPassiveMode()
                PassiveRefreshDueTime = now + GetPassiveRefreshInterval()
            endif

            ; due time은 모듈을 얻지 못했을 때도 반드시 전진시킨다.
            ; 그러지 않으면 ScheduleNextTick()이 매번 음수 delay를 계산하고
            ; ScheduleTick()의 하한 0.1초에 걸려 초당 10회 틱이 영구화된다.
            if now >= TeleportDueTime
                DoroAutoTeleport teleportModule = GetTeleportModule()
                if teleportModule != None
                    teleportModule.RunTeleportCheck()
                    ; 검사 도중에 대기나 해산 명령이 끼어들면 이 검사가 따라가기를 뒤늦게 다시 걸었을 수 있다.
                    if !IsFollowing()
                        ApplyCurrentMode()
                    endif
                    TeleportDueTime = now + teleportModule.GetCheckInterval()
                else
                    TeleportDueTime = now + GetFallbackInterval()
                endif
            endif

            ; 발 맞춤도 같은 이유로 매 틱 재적용한다. 위의 텔레포트가 다시 만들 수 있어 치유 직전에 한다.
            EnsureRaisedLimbs()

            if now >= HealDueTime
                DoroHealer healerModule = GetHealerModule()
                if healerModule != None
                    healerModule.RunHealCheck()
                    HealDueTime = now + healerModule.GetCheckInterval()
                else
                    HealDueTime = now + GetFallbackInterval()
                endif
            endif
        endif
    endif

    ; 게임 함수를 부를 때마다 한 프레임씩 기다리므로 여기까지 1초 넘게 걸리기도 한다.
    ; 시각을 다시 재야 그만큼 다음 검사가 밀리지 않는다.
    ScheduleNextTick(Utility.GetCurrentRealTime())
EndEvent

Event OnCombatStateChanged(Actor akTarget, int aeCombatState)
    if !ResolveLegacyState(false)
        StopTicking()
        return
    endif

    if aeCombatState != 0 && IsActiveFollower()
        ApplyPassiveMode()
    endif

    if IsFollowing()
        WakeUp()
    endif
EndEvent

Event OnDoroBlocked()
    {DoroCollision.dll이 보낸다. 따라오던 도로롱이 바위나 벽에 막혀 제자리에서 달리고 있다.}
    if !ResolveLegacyState(false)
        StopTicking()
        return
    endif

    DoroAutoTeleport teleportModule = GetTeleportModule()
    if teleportModule == None || !IsFollowing()
        return
    endif

    bool startedDetour = teleportModule.HandleBlocked()
    if !IsFollowing()
        ; 그 사이에 대기나 해산 명령이 끼어들었다. 명령대로 되돌린다.
        ApplyCurrentMode()
    elseif startedDetour
        ; 검사가 스스로 길 찾기를 시작했을 때처럼, 한 간격 뒤에 길을 잘 찾아오는지 본다.
        float now = Utility.GetCurrentRealTime()
        TeleportDueTime = now + teleportModule.GetCheckInterval()
        ScheduleNextTick(now)
    endif
EndEvent

Event OnDoroGameLoaded()
    {DoroCollision.dll이 세이브를 불러올 때마다 보낸다. 게임은 OnInit도 OnLoad도 보내지 않는다.
     1.1.2는 멀리 떨어진 도로롱의 타이머를 꺼 버려서, 그때 저장한 세이브에서는 아무도 틱을 다시 시작하지 않는다.
     1.1.2의 도로롱은 플레이어의 팀원이기도 하다. 그 뒤의 판은 팀원으로 두지 않으므로 옛 상태로 보고 다시 맞춘다.}
    if !IsActiveFollower() || HasManagedHumanFollowerState()
        return
    endif

    ; 멀리서 기다리는 도로롱은 그대로 둔다. 플레이어가 돌아오면 OnCellAttach나 OnLoad가 맞춘다.
    if IsWaiting() && !Self.Is3DLoaded()
        return
    endif

    if Self.IsPlayerTeammate()
        ApplyCurrentMode()
    endif

    if IsFollowing()
        QueueLoadRecovery()
    endif
EndEvent

Event OnPackageStart(Package akNewPackage)
    {대기 명령보다 늦게 제자리 패키지로 바뀌었을 때 StayHere를 마무리한다.
     1.3.0은 기다리게 할 때 몸을 묶었고, 그 상태로 저장한 세이브를 불러와도 OnLoad는 오지 않는다.
     대신 제자리 패키지로 바뀌면서 이 이벤트가 온다. 묶기를 풀지 않으면 제자리에서 계속 뛴다.
     그때 저장된 Confidence는 0이라 passive 설정도 다시 건다.}
    if IsWaiting() && ResolveLegacyState(false)
        AnchorInWater()
        ApplyPassiveMode()
        ReleaseWhenStaying()
    endif
EndEvent

Event OnUnload()
    ; 여기서 UnregisterForUpdate()를 부르지 않는다.
    ; 언로드된 뒤에도 틱이 살아 있어야 플레이어에게서 뒤처졌을 때 복귀할 수 있다.
    ScheduleNextTick(Utility.GetCurrentRealTime())
EndEvent
