Scriptname DoroCommandWait extends TopicInfo
{도로롱을 현재 위치 대기 상태로 전환}

Function Fragment_0(ObjectReference akSpeakerRef)
    DoroFollowerController controller = akSpeakerRef as DoroFollowerController
    if controller != None
        controller.WaitHere()
    endif
EndFunction
