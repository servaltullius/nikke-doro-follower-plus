Scriptname DoroStorageKeeper extends Actor
{도로롱 전용 별도 저장공간을 생성/오픈}

Container Property StorageContainerBase Auto
{도로롱 전용 저장공간 베이스 컨테이너}

ObjectReference StorageRef

Function EnsureStorage()
    if StorageRef != None && !StorageRef.IsDeleted()
        return
    endif

    if StorageContainerBase == None
        return
    endif

    StorageRef = Self.PlaceAtMe(StorageContainerBase, 1, true, false)
    if StorageRef != None
        StorageRef.SetContainerAllowStolenItems(true)
    endif
EndFunction

Function OpenStorage()
    EnsureStorage()

    if StorageRef == None
        Debug.Notification("도로롱 보관함을 열 수 없습니다.")
        return
    endif

    if StorageRef.IsDisabled()
        StorageRef.EnableNoWait()
    endif

    StorageRef.MoveTo(Self, 0.0, 80.0, 0.0)
    StorageRef.Activate(Game.GetPlayer())
EndFunction
