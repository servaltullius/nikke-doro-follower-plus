#!/usr/bin/env python3
"""도로롱의 몸을 얼마나, 누가 기울이는지 정하는 규칙(FootTilt.h, Scramble.h)을 컴파일해 시험한다.

한도를 넘으면 도로롱이 바위 턱에 걸리고, 발 맞춤이 끝난 것을 놓치면 화면 밖의 도로롱이 기울기가 굳은 채 바위 앞에서 멈춘다.
막혔는데 자세를 바꾸지 않으면 바위틈에 낀 채 있고, 막히지 않았는데 바꾸면 평지에서 고개를 쳐든다.
코를 들면 안 되는 실내에서 들면 가구 앞에서 고개를 쳐든다.
"""

import native_test


def main() -> None:
    native_test.run("foot_tilt_test")
    native_test.run("scramble_test")
    print("PASS: 발 맞춤은 몸이 스스로 기우는 만큼만 기울이고, 도로롱은 밀어도 나아가지 못할 때만 두 번까지 자세를 바꿉니다")


if __name__ == "__main__":
    main()
