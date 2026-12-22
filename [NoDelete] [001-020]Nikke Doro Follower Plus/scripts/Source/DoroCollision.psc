Scriptname DoroCollision Hidden
{도로롱의 몸이 게임 엔진과 맞물리는 부분을 고치는 SKSE 네이티브 함수}

bool Function SetCharacterCollisionDisabled(Actor target, bool disabled = true) Global Native
{지형 충돌은 유지하고 다른 캐릭터와의 충돌만 끈다}

bool Function LiftFootIkHeightLimit(Actor target) Global Native
{발 맞춤이 손발을 낮은 높이까지 끌어내리지 않게 한다. 발 맞춤이 아직 준비되지 않았으면 false}
