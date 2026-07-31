Scriptname DoroOpenInventory extends TopicInfo
{도로롱 인벤토리 열기 대화 프래그먼트}

Function Fragment_0(ObjectReference akSpeakerRef)
    Actor akSpeaker = akSpeakerRef as Actor
    DoroStorageKeeper storageActor = akSpeaker as DoroStorageKeeper

    if storageActor != None
        storageActor.OpenStorage()
    elseif akSpeaker != None
        akSpeaker.OpenInventory(true)
    endif
EndFunction
