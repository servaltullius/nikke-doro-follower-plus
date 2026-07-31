Scriptname DoroCommandFollow extends TopicInfo
{도로롱을 플레이어 추종 상태로 전환}

Function Fragment_0(ObjectReference akSpeakerRef)
    DoroFollowerController controller = akSpeakerRef as DoroFollowerController
    if controller != None
        controller.StartFollowing()
    endif
EndFunction
