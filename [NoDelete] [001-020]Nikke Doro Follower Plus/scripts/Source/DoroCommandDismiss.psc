Scriptname DoroCommandDismiss extends TopicInfo
{도로롱을 동행 해산 상태로 전환}

Function Fragment_0(ObjectReference akSpeakerRef)
    DoroFollowerController controller = akSpeakerRef as DoroFollowerController
    if controller != None
        controller.DismissFollower()
    endif
EndFunction
