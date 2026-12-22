Scriptname DoroCommandToggleRest extends TopicInfo
{도로롱이 치유하다 지치면 쉴지, 쉬지 않고 계속할지 바꾸는 대화 프래그먼트}

Function Fragment_0(ObjectReference akSpeakerRef)
    Actor akSpeaker = akSpeakerRef as Actor
    DoroHealer healer = akSpeaker as DoroHealer
    if healer != None
        healer.SetTireless(!healer.IsTireless())
    endif
EndFunction
