#!/usr/bin/env python3
"""플러그인이 막힌 걸음을 알아보는 규칙(StallWatch.h)을 컴파일해 시험한다.

늦게 알아채면 도로롱이 바위 앞에서 오래 제자리걸음을 하고, 잘못 알아채면 잘 따라오던 도로롱이 먼 길로 돌아간다.
"""

import native_test


def main() -> None:
    native_test.run("stall_watch_test")
    print("PASS: 나아가지 못하는 걸음만, 정한 시간 안에 알아봅니다")


if __name__ == "__main__":
    main()
