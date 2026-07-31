Scriptname DoroOpenActorInventory extends TopicInfo
{도로롱 본체 인벤토리 열기 대화 프래그먼트}

Function Fragment_0(ObjectReference akSpeakerRef)
    Actor akSpeaker = akSpeakerRef as Actor
    if akSpeaker != None
        akSpeaker.OpenInventory(true)
    endif
EndFunction
