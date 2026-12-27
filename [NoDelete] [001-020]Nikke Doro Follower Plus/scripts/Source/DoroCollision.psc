Scriptname DoroCollision Hidden
{도로롱의 몸이 게임 엔진과 맞물리는 부분을 고치는 SKSE 네이티브 함수}

bool Function SetCharacterCollisionDisabled(Actor target, bool disabled = true) Global Native
{지형 충돌은 유지하고 다른 캐릭터와의 충돌만 끈다}

float Function GetGameSeconds() Global Native
{게임에서 흐른 시간(초). 시간을 느리게 하는 외침이나 연출 도중에는 그만큼 천천히 흐르고, 멈춘 동안에는 흐르지 않는다.
 게임을 다시 켜면 0부터 시작한다}

bool Function LiftFootIkHeightLimit(Actor target) Global Native
{발 맞춤이 손발을 낮은 높이까지 끌어내리지 않게 한다. 발 맞춤이 아직 준비되지 않았으면 false}
