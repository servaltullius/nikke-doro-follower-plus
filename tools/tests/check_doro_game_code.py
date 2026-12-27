#!/usr/bin/env python3
"""플러그인이 게임 코드를 읽는 부분을 컴파일해 시험한다.

플러그인은 게임에서 읽은 위치의 잠금을 기다린다. 위치가 틀리면 게임이 멈추므로, 의심스러운 입력에는
짐작한 위치가 아니라 빈 값을 내야 한다. 따라오는 방향을 고치는 훅은 기계어가 분석한 것과 같을 때만 건다.
"""

import native_test


def main() -> None:
    native_test.run("game_code_test")
    print("PASS: 게임 코드에서 분명하게 읽히는 위치만 쓰고, 다른 코드는 알아봅니다")


if __name__ == "__main__":
    main()
