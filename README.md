# Nikke Doro Follower Plus

현재 버전: **1.2.0**

Skyrim Special Edition / Anniversary Edition용 도로롱 동행 모드입니다. 전용 추종·대기·해산 상태, 소지품 및 보관함 대화, 수동 전투를 유발하지 않는 passive 동작, 자동 회복과 뒤처짐 복구를 제공합니다.

## 주요 기능

- 도로롱 전용 동행·대기·재동행·해산 대화
- 비전투형·피해 면역 동행 설정과 플레이어 체력 회복
- 원거리 또는 접근 불가 상황의 자동 위치 복구
- 별도 보관함과 도로롱 본체 인벤토리
- 도로롱 전용 반복 음성
- 원본 도로롱의 몸 비율과 동작(대기, 네발 뛰기, 회전, 놀람). 다른 스키버에는 영향이 없습니다.
- 지형 충돌은 유지하면서 플레이어와 도로롱 사이의 이동 충돌 제거

## 요구 사항

- Skyrim Special Edition 계열
- 직접 마스터: `Skyrim.esm`
- SKSE64
- Address Library for SKSE Plugins
- [Open Animation Replacer](https://www.nexusmods.com/skyrimspecialedition/mods/92109). **1.2.0부터 필수입니다.** 없으면 도로롱의 몸이 심하게 찢어져 보입니다.

## 설치

1. `Nikke Doro Follower Plus - 1.2.0.zip`을 MO2로 설치합니다.
2. 모드와 `AE_StellarBlade_Doro.esp`를 활성화합니다.
3. 화이트런의 벨레쏘어 잡화점에서 도로롱과 대화합니다.

### 1.1.x에서 업데이트

1. 업데이트 전 세이브를 백업하고 Open Animation Replacer가 켜져 있는지 확인합니다.
2. MO2에서 기존 모드를 새 ZIP으로 **Replace**합니다. **Merge는 사용하지 않습니다.**
3. ESP, `Doro*.pex` 10개와 `SKSE/Plugins/DoroCollision.dll`을 반드시 같은 버전으로 함께 교체합니다.
4. 기존 세이브를 불러온 뒤 도로롱과 대화해 동행 상태를 확인합니다.

구 1.1의 도로롱 소유 바닐라 동물 팔로워 상태는 도로롱 전용 상태로 이전됩니다. 다른 팔로워 시스템의 일반 `pFollowerAlias`가 도로롱을 소유하거나 안전한 이전을 확인할 수 없는 경우에는 해당 alias와 팔로워 수를 변경하지 않고, 충돌을 피하기 위해 도로롱의 커스텀 동행·텔레포트·회복 틱을 중단합니다. 명시적인 동행 명령에서는 안내 알림이 표시됩니다.

## 저장소 구조

- `[NoDelete] [001-020]Nikke Doro Follower Plus/`: 배포 가능한 모드와 Papyrus 소스
- `rebuild_doro_esp.py`: `AE_StellarBlade_Doro.esp.bak`에서 현재 ESP 재생성
- `fix_doro_nif.py`: 도로롱 머리 NIF의 골격 이름 보정 도구
- `tools/stage_doro_papyrus.py`: Papyrus 소스 10개를 UTF-8 BOM 형식으로 컴파일 입력에 동기화
- `skse/DoroCollision/`: 도로롱의 캐릭터 간 충돌만 끄는 CommonLibSSE-NG 플러그인
- `tools/build_doro_native.py`, `tools/doro_native/`: 원본 모델과 동작으로 `EMBody.nif`와 OAR 동작 35개를 만드는 도구
- `tools/tests/check_doro_*.py`: 소스, ESP, 동작 파일 회귀 검사
- `tools/package_doro_release.py`: `VERSION`에 맞춘 57파일 MO2 ZIP 생성 및 무결성 확인

`.wine-papyrus`, 외부 Papyrus/CommonLibSSE-NG 참고 소스, 임시 컴파일 결과, 과거 ZIP과 MO2의 로컬 `meta.ini`는 저장소에 포함하지 않습니다.

## 빌드

아래 명령은 저장소 루트에서 실행합니다. 현재 작업 환경에서는 Bethesda Papyrus 컴파일러를 Wine prefix의 `C:\PapyrusBuild`에 배치해 사용합니다. `.wine-papyrus`는 로컬 도구 체인이므로 Git에 포함하지 않습니다. 먼저 저장소의 PSC 10개를 UTF-8 BOM이 필요한 컴파일 입력으로 동기화합니다.

```bash
python3 tools/stage_doro_papyrus.py

export WINEPREFIX="$PWD/.wine-papyrus"
export WINEDEBUG=-all

wine 'C:\PapyrusBuild\compiler\PapyrusCompiler.exe' \
  'C:\PapyrusBuild\src' \
  '-f=C:\PapyrusBuild\TESV_Papyrus_Flags.flg' \
  '-i=C:\PapyrusBuild\src;C:\PapyrusBuild\vanilla' \
  '-o=C:\PapyrusBuild\out' \
  -all
```

컴파일 결과가 `10 succeeded, 0 failed`인지 확인합니다. 생성된 `Doro*.pex` 10개를 모드의 `scripts/`에 반영한 뒤 ESP를 재생성합니다.

```bash
cp .wine-papyrus/drive_c/PapyrusBuild/out/Doro*.pex \
  "[NoDelete] [001-020]Nikke Doro Follower Plus/scripts/"

python3 rebuild_doro_esp.py
```

충돌 플러그인은 CommonLibSSE-NG 설치 트리를 `CMAKE_PREFIX_PATH`로 지정해 빌드하고 결과 DLL을 모드 폴더에 복사합니다.

```bash
cmake -S skse/DoroCollision -B skse/DoroCollision/build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH=/path/to/CommonLibSSE-NG/install
cmake --build skse/DoroCollision/build
cp skse/DoroCollision/build/DoroCollision.dll \
  "[NoDelete] [001-020]Nikke Doro Follower Plus/SKSE/Plugins/"
```

`rebuild_doro_esp.py`는 저장소 상대경로를 사용하며, 원본 `AE_StellarBlade_Doro.esp.bak`은 변경하지 않습니다.

몸 메시와 동작은 원본 자료가 있을 때만 다시 만듭니다. numpy가 필요하고, 원본 모델과 바닐라 스키버 파일, PyNifly는 저장소에 포함하지 않습니다.

```bash
python3 tools/build_doro_native.py \
  --source /path/to/CH_NPC_Dororong \
  --skeever /path/to/meshes/actors/skeever \
  --pynifly /path/to/PyNifly
```

동작마다 쓴 파일을 다시 읽어 원본과의 오차, 바닥 뚫림, 옆 이탈, 이벤트를 검사하고 하나라도 어긋나면 실패하며, 이때 기존 파일은 바뀌지 않습니다. 몸 메시와 동작은 한 쌍이므로 항상 함께 배포합니다. 어떤 원본 동작을 어디에 쓰는지는 `tools/doro_native/clips.py`의 `CLIPS` 표에 있습니다.

## 검증과 패키징

```bash
(
  set -e
  for test_file in tools/tests/check_doro_*.py; do
    python3 "$test_file"
  done
  python3 tools/package_doro_release.py
)
```

검사가 하나라도 실패하면 패키징하지 않습니다. 패키징도 몸 메시와 동작이 빌드가 검증한 내용 그대로인지 `tools/doro_native/outputs.sha256`으로 다시 확인합니다.

같은 버전의 ZIP을 검증 후 다시 생성할 때만 `--replace`를 명시합니다. 기존 ZIP은 새 ZIP이 완성되고 검증될 때까지 보존됩니다.

```bash
python3 tools/package_doro_release.py --replace
```

패키징 도구는 저장소 PSC와 컴파일 스테이징, 컴파일 출력 PEX와 설치 PEX가 모두 일치하고 컴파일 출력이 최신인지 먼저 확인합니다. ESP도 현재 빌더와 원본 `.esp.bak`보다 최신이어야 합니다. 그 다음 아래 런타임 파일 57개만 포함하고, ZIP 안의 모든 파일이 현재 모드 폴더와 바이트 단위로 같은지 확인합니다.

- `AE_StellarBlade_Doro.esp`
- `scripts/Doro*.pex` 10개
- `Meshes/SB_Doro/*.nif` 4개
- `Seq/AE_StellarBlade_Doro.seq`
- `Sound/FX/DORO_V001_LP.wav`
- `Sound/FX/DORO_V002_LP.wav`
- `Textures/SB_Doro/CH_NPC_Dororog_A.dds`
- `SKSE/Plugins/DoroCollision.dll`
- `Meshes/actors/skeever/animations/OpenAnimationReplacer/NikkeDoroFollowerPlus/`의 설정 2개와 동작 35개

ESP의 `HEDR` 버전은 플러그인 파일 형식 값이며 모드 버전이 아닙니다. 배포 버전의 권위는 `VERSION`, Git 태그와 ZIP 파일명입니다.

자동 검사는 실게임이나 기존 세이브 검증을 대체하지 않습니다. 1.1.4의 플레이어-도로롱 충돌 제거와 1.1.5의 루프음 단일 재생·틱 경량화는 사용자 환경에서 정상 동작한다는 실게임 테스트 결과를 받았습니다. 1.2.0의 몸 메시와 동작 35개는 드래곤스리치에서 동작마다 재생해 형태를 확인했고, 따라오기의 걷기와 속보, 전력 달리기, 비틀거림, 쳐다보기, 계단, 쓰러졌다 일어나기, 수영은 실제 행동으로도 확인했습니다. 공격은 따라다니는 동안 나오지 않아, 시험용으로 싸우게 만들어 확인했습니다. 다만 구 세이브 이전·외부 팔로워 시스템 충돌·다층 지형·장시간 플레이가 모두 별도 시나리오로 확인됐다는 의미는 아닙니다.
