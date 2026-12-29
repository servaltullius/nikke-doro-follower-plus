# Nikke Doro Follower Plus

현재 버전: **1.3.7**

Skyrim Special Edition / Anniversary Edition용 도로롱 동행 모드입니다. 전용 추종·대기·해산 상태, 소지품 및 보관함 대화, 수동 전투를 유발하지 않는 passive 동작, 자동 회복과 뒤처짐 복구를 제공합니다.

[![유튜브에서 도로롱 소개 영상 보기](https://img.youtube.com/vi/XkRuS6vTmRM/maxresdefault.jpg)](https://youtu.be/XkRuS6vTmRM)

그림을 누르면 유튜브에서 57초 소개 영상이 열립니다.

## 주요 기능

- 도로롱 전용 동행·대기·재동행·해산 대화
- 비전투형·피해 면역 동행 설정
- 플레이어 체력이 75% 이하로 떨어지면 멈춰 서서 허리에 손을 얹고 치유. 여섯 번 치유하면 지쳐서 엎드려 쉽니다.
- 플레이어가 멀어지면 달리거나 전력 질주하는 속도에 맞춰 빨리 달려서 따라옵니다. 가까이 있을 때의 걸음은 그대로입니다.
- 바위나 벽에 막히면 길을 찾아 돌아서 옵니다. 길이 없거나 너무 멀어지면 플레이어 곁으로 순간이동합니다.
- 별도 보관함과 도로롱 본체 인벤토리
- 도로롱 전용 반복 음성
- 원본 도로롱의 몸 비율과 동작(대기, 네발 뛰기, 회전, 놀람). 다른 스키버에는 영향이 없습니다.
- 지형 충돌은 유지하면서 플레이어와 도로롱 사이의 이동 충돌 제거
- 한국어와 일본어 지원. 설치할 때 고릅니다.

## 요구 사항

- Skyrim Special Edition 계열
- 직접 마스터: `Skyrim.esm`
- SKSE64
- Address Library for SKSE Plugins
- 게임 버전이 1.6.1130보다 낮으면 [Backported Extended ESL Support](https://www.nexusmods.com/skyrimspecialedition/mods/106441)(BEES). 도로롱 ESP가 1.6.1130에서 추가된 형식을 씁니다.
- [Open Animation Replacer](https://www.nexusmods.com/skyrimspecialedition/mods/92109). **1.2.0부터 필수입니다.** 없으면 도로롱의 몸이 심하게 찢어져 보입니다. 3.0 이상을 권합니다. 그보다 낮으면 기다리던 도로롱이 폴짝 뛰어 설 때, 곁에 선 플레이어를 올려다보느라 고개가 뒤로 젖혀집니다.

자유 카메라(`tfc`)로 싸움을 보면 게임이 꺼질 수 있습니다. 게임 자체의 결함이라 도로롱이 없어도 생깁니다. 자유 카메라를 자주 쓴다면 이를 고치는 [Crash Fix Compendium](https://www.nexusmods.com/skyrimspecialedition/mods/198155)을 권합니다. 도로롱 모드에 필요한 것은 아닙니다.

## 설치

1. `Nikke Doro Follower Plus - 1.3.7.zip`을 MO2로 설치합니다.
2. 설치 화면에서 게임에 나올 글자를 고릅니다. 한국어가 미리 골라져 있습니다. 日本語를 고르면 도로롱의 이름과 대화, 알림이 일본어로 나옵니다. 日本語는 일본어로 하는 게임에서 고릅니다. 한국어 글꼴에는 일본어 글자가 없어서 네모(□)로 보입니다.
3. 모드와 `AE_StellarBlade_Doro.esp`를 활성화합니다.
4. 화이트런의 벨레쏘어 잡화점에서 도로롱과 대화합니다.

### 도로롱의 치유

- 체력이 75% 이하이고 도로롱이 가까이 있으면, 도로롱이 그 자리에 멈춰 두 발로 일어서 한 손은 허리에, 한 손은 머리 뒤에 댑니다. 잠시 뒤부터 3초마다 치유하고, 한 번에 최대 체력의 15%(30~60)를 회복합니다.
- 서서 치유하는 동안에는 따라오지 않습니다. 플레이어가 250유닛쯤 더 멀어지면 네발로 따라 달리고, 이때는 치유하지 않습니다. 플레이어가 걸음을 늦추면 다시 멈춰 치유합니다.
- 깊은 물에서는 설 수 없으므로 떠 있는 채로 치유합니다. 치유량과 간격, 지치는 횟수는 뭍과 같습니다.
- 여섯 번 치유하면 지쳐서 엎드립니다. 지친 채로 따라올 때는 네발로 걷고, 멈추면 엎드립니다. 1분쯤 쉬면 다시 일어나고, 2분이면 기운이 다 찹니다. 게임에서 한 시간을 자거나 기다려도 다 찹니다. 쉬는 중에 대기나 해산을 시켜도 남은 휴식은 그대로입니다.
- 도로롱의 **소지품**에 음식을 넣어 두면 지쳤을 때 하나를 꺼내 먹고 바로 기운을 되찾습니다. 술과 물약은 먹지 않습니다. 맡겨 둔 **보관함**의 음식은 건드리지 않습니다.
- 예전처럼 쉬지 않고 치유하게 하려면 "쉬지 말고 계속 치유해 줘, 도로롱."을 고릅니다. "이제 지치면 쉬어도 돼, 도로롱."으로 되돌립니다.

### 이전 버전에서 업데이트

1. 업데이트 전 세이브를 백업하고 Open Animation Replacer가 켜져 있는지 확인합니다.
2. MO2에서 기존 모드를 새 ZIP으로 **Replace**합니다. **Merge는 사용하지 않습니다.**
3. ESP, `Doro*.pex` 11개와 `SKSE/Plugins/DoroCollision.dll`을 반드시 같은 버전으로 함께 교체합니다.
4. 기존 세이브를 불러온 뒤 도로롱과 대화해 동행 상태를 확인합니다.

1.1.2에서 올릴 때는 도로롱을 곁에 두고 저장한 세이브를 씁니다. 1.1.2에서 도로롱을 기다리게 하고 다른 곳에서 저장하면, 불러왔을 때 도로롱이 벨레쏘어 잡화점에 가 있을 때가 있습니다. 1.1.2의 동작이라 새 판으로 열어도 같습니다. 도로롱이 보이지 않으면 벨레쏘어 잡화점부터 찾아봅니다.

구 1.1의 도로롱 소유 바닐라 동물 팔로워 상태는 도로롱 전용 상태로 이전됩니다. 다른 팔로워 시스템의 일반 `pFollowerAlias`가 도로롱을 소유하거나 안전한 이전을 확인할 수 없는 경우에는 해당 alias와 팔로워 수를 변경하지 않고, 충돌을 피하기 위해 도로롱의 커스텀 동행·텔레포트·회복 틱을 중단합니다. 명시적인 동행 명령에서는 안내 알림이 표시됩니다.

## 저장소 구조

- `[NoDelete] [001-020]Nikke Doro Follower Plus/`: 배포 가능한 모드와 Papyrus 소스
- `rebuild_doro_esp.py`: `AE_StellarBlade_Doro.esp.bak`에서 현재 ESP 재생성
- `fix_doro_nif.py`: 도로롱 머리 NIF의 골격 이름 보정 도구
- `tools/stage_doro_papyrus.py`: Papyrus 소스 11개를 UTF-8 BOM 형식으로 컴파일 입력에 동기화
- `skse/DoroCollision/`: 도로롱의 캐릭터 간 충돌을 끄고, 발 맞춤이 도로롱의 손발을 끌어내리거나 몸을 지나치게 눕히지 않게 하고, 밀어도 나아가지 못하면 자세를 바꾸게 하고, 따라올 때 가는 쪽으로 몸을 돌리고 따라가기 요청을 놓치지 않게 하고, 멀어지면 빨리 달리게 하고, 막히면 스크립트에 알리는 CommonLibSSE-NG 플러그인
- `tools/build_doro_native.py`, `tools/doro_native/`: 원본 모델과 동작으로 `EMBody.nif`와 OAR 동작(평소 35개, 치유 포즈 10개, 지친 자세 4개)을 만드는 도구
- `tools/tests/check_doro_*.py`: 소스, ESP, 동작 파일 회귀 검사
- `tools/doro_japanese.py`: 한국어 ESP와 PEX에서 화면에 나오는 글자만 바꿔 일본어판을 만드는 번역 표와 도구
- `tools/doro_fomod.py`, `tools/doro_fomod_ko.jpg`, `tools/doro_fomod_ja.jpg`: 설치할 때 언어를 고르는 화면(FOMOD)
- `tools/package_doro_release.py`: `VERSION`에 맞춘 83파일 MO2 ZIP 생성 및 무결성 확인

`.wine-papyrus`, 외부 Papyrus/CommonLibSSE-NG 참고 소스, 임시 컴파일 결과, 과거 ZIP과 MO2의 로컬 `meta.ini`는 저장소에 포함하지 않습니다.

## 빌드

아래 명령은 저장소 루트에서 실행합니다. 현재 작업 환경에서는 Bethesda Papyrus 컴파일러를 Wine prefix의 `C:\PapyrusBuild`에 배치해 사용합니다. `.wine-papyrus`는 로컬 도구 체인이므로 Git에 포함하지 않습니다. 먼저 저장소의 PSC 11개를 UTF-8 BOM이 필요한 컴파일 입력으로 동기화합니다. `C:\PapyrusBuild\skse`에는 바닐라 `Actor.psc`, `Form.psc`, `ObjectReference.psc`, `Keyword.psc`, `Potion.psc` 끝에 SKSE64의 `scripts/modified`에 있는 같은 이름의 파일을 이어 붙여 둡니다. SKSE64에만 있는 `HeadPart.psc`와 `SoundDescriptor.psc`는 그대로 복사합니다.

```bash
python3 tools/stage_doro_papyrus.py

export WINEPREFIX="$PWD/.wine-papyrus"
export WINEDEBUG=-all

wine 'C:\PapyrusBuild\compiler\PapyrusCompiler.exe' \
  'C:\PapyrusBuild\src' \
  '-f=C:\PapyrusBuild\TESV_Papyrus_Flags.flg' \
  '-i=C:\PapyrusBuild\src;C:\PapyrusBuild\skse;C:\PapyrusBuild\vanilla' \
  '-o=C:\PapyrusBuild\out' \
  -all
```

컴파일 결과가 `11 succeeded, 0 failed`인지 확인합니다. 생성된 `Doro*.pex` 11개를 모드의 `scripts/`에 반영한 뒤 ESP를 재생성합니다.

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

PapyrusCompiler와 C++ 컴파일러는 결과 파일에 PC의 사용자 이름을 남깁니다. PEX나 DLL을 새로 만들었으면 반영한 뒤에 지웁니다. 이름이 남아 있으면 검사와 패키징이 멈춥니다.

```bash
python3 tools/scrub_doro_build.py
```

`rebuild_doro_esp.py`는 저장소 상대경로를 사용하며, 원본 `AE_StellarBlade_Doro.esp.bak`은 변경하지 않습니다.

몸 메시와 동작은 원본 자료가 있을 때만 다시 만듭니다. numpy가 필요하고, 원본 모델과 바닐라 스키버 파일, PyNifly는 저장소에 포함하지 않습니다.

```bash
python3 tools/build_doro_native.py \
  --source /path/to/CH_NPC_Dororong \
  --skeever /path/to/meshes/actors/skeever \
  --pynifly /path/to/PyNifly
```

일어서는 원본 동작(`Evade`)은 네발 몸을 세우면서 가슴과 어깨의 살이 접힙니다. `tools/doro_native/relax.py`가 허리 아래와 머리는 원본 그대로 두고 상체의 뼈를 다시 풀어 접힌 살을 폅니다. 이 동작은 전투용 회피라 몸을 길게 늘인 잔상 자세로 좌우를 스쳐 지나갑니다. 그래서 폴짝 뛰는 동작에는 잔상을 뺀 구간만 골라 이어 씁니다. 고른 구간은 `tools/doro_native/clips.py`의 `STARTLE`에 있습니다. 다른 동작은 원본 자세를 그대로 씁니다.

동작마다 쓴 파일을 다시 읽어 원본과의 오차, 바닥 뚫림과 들뜸, 옆 이탈, 서 있는 포즈의 접힌 살, 자세가 튀는 빠르기, 이벤트를 검사하고 하나라도 어긋나면 실패하며, 이때 기존 파일은 바뀌지 않습니다. 몸 메시와 동작은 한 쌍이므로 항상 함께 배포합니다. 어떤 원본 동작을 어디에 쓰는지는 `tools/doro_native/clips.py`의 `CLIPS`, `STARTLE_CLIPS`, `CHEER_CLIPS`, `TIRED_CLIPS` 표에 있습니다.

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

`check_doro_game_code.py`와 `check_doro_stall_watch.py`는 DLL의 일부를 따로 컴파일해 시험하므로 clang++나 g++가 필요합니다. 검사가 하나라도 실패하면 패키징하지 않습니다. 패키징도 몸 메시와 동작이 빌드가 검증한 내용 그대로인지 `tools/doro_native/outputs.sha256`으로 다시 확인합니다.

같은 버전의 ZIP을 검증 후 다시 생성할 때만 `--replace`를 명시합니다. 기존 ZIP은 새 ZIP이 완성되고 검증될 때까지 보존됩니다.

```bash
python3 tools/package_doro_release.py --replace
```

패키징 도구는 저장소 PSC와 컴파일 스테이징, 컴파일 출력 PEX와 설치 PEX가 모두 일치하고 컴파일 출력이 최신인지 먼저 확인합니다. ESP도 현재 빌더와 원본 `.esp.bak`보다 최신이어야 합니다. 그 다음 아래 런타임 파일 75개를 ZIP의 맨 위에 넣고, 모두 현재 모드 폴더와 바이트 단위로 같은지 확인합니다.

- `AE_StellarBlade_Doro.esp`
- `scripts/Doro*.pex` 11개
- `Meshes/SB_Doro/*.nif` 4개
- `Seq/AE_StellarBlade_Doro.seq`
- `Sound/FX/DORO_V001_LP.wav`
- `Sound/FX/DORO_V002_LP.wav`
- `Textures/SB_Doro/CH_NPC_Dororog_A.dds`
- `SKSE/Plugins/DoroCollision.dll`
- `Meshes/actors/skeever/animations/OpenAnimationReplacer/NikkeDoroFollowerPlus/`의 설정 5개와 동작 49개

여기에 설치 화면 파일 4개(`fomod/`)와 일본어판 파일 4개(`Japanese/`)를 더합니다. 일본어판은 저장소에 두지 않고, 패키징할 때마다 한국어 ESP 1개와 PEX 3개에서 만듭니다. 화면에 나오는 한글을 새로 쓰거나 고치면 `tools/doro_japanese.py`의 번역 표도 고쳐야 합니다. 번역이 빠지거나 남으면 패키징이 멈춥니다. 언어는 게임 설정으로 고르지 않습니다. 한국어 패치 가운데에는 `sLanguage=JAPANESE`인 게임에 한글을 넣는 것이 있어서, 설정만으로는 화면의 언어를 알 수 없습니다.

ESP의 `HEDR` 버전은 플러그인 파일 형식 값이며 모드 버전이 아닙니다. 배포 버전의 권위는 `VERSION`, Git 태그와 ZIP 파일명입니다.

자동 검사는 실게임이나 기존 세이브 검증을 대체하지 않습니다. 1.1.4의 플레이어-도로롱 충돌 제거와 1.1.5의 루프음 단일 재생·틱 경량화는 사용자 환경에서 정상 동작한다는 실게임 테스트 결과를 받았습니다. 1.2.0의 몸 메시와 동작 35개는 드래곤스리치에서 동작마다 재생해 형태를 확인했고, 따라오기의 걷기와 속보, 전력 달리기, 비틀거림, 쳐다보기, 계단, 쓰러졌다 일어나기, 수영은 실제 행동으로도 확인했습니다. 공격은 따라다니는 동안 나오지 않아, 시험용으로 싸우게 만들어 확인했습니다. 1.3.0의 치유 포즈, 지침, 간식, 쉬지 않기, 대기 전환, 지역 이동은 1.1.5로 저장한 세이브로 게임에서 확인했습니다. 1.3.1의 멈춰 서서 하는 치유와 대기도 같은 세이브로 확인했고, 대기는 게임 1.5.97, 1.6.1170, 1.7.104에서 30번씩 시켜 확인했습니다. 1.3.2의 돌아서 따라오기, 킁킁거리는 동안 다시 동행시키기와 해산시키기, 물속 대기도 이 세 버전에서 확인했습니다. 물 건너기와 물속 치유는 1.6.1170에서만 확인했습니다. 1.3.3의 빨리 따라오기와 저장하고 불러오기는 세 버전에서 확인했고, 뒷걸음질 동작에 걸리지 않는 것은 1.6.1170에서 되풀이해 확인했습니다. 전투 중에 달릴 때와, 말을 타고 평지를 초당 450유닛(원래 게임의 달리기)이나 600유닛(전력 질주)으로 달릴 때 뒤처지지 않는 것은 1.6.1170에서 확인했습니다. 말이 초당 1,000유닛까지 빨라지는 모드를 쓰면 뒤처졌다가 순간이동으로 따라옵니다. 1.3.4의 막혔을 때 돌아서 오기는 세 버전에서 확인했습니다. 1.3.5의 막힌 것을 바로 알아채기와 겹친 채 공격할 때의 전진은 1.6.1170에서 1.3.4와 견주어 확인했습니다. 막힌 것을 알아채고 돌아오기와 걸어서 지나가기는 1.5.97과 1.7.104에서도 확인했습니다. 도로롱은 여전히 곧장 달려오다가 막힌 뒤에야 길을 찾으므로, 넘지 못하는 바위 앞에서는 1~2초 멈칫합니다. 1.3.6은 도로롱이 바위를 지나치게 누운 자세로 오르다 턱에 걸리던 것을 고쳤고, 세 버전에서 확인했습니다. 바위와 실내의 가구 사이에서는 여전히 걸려 순간이동할 때가 있습니다. 길을 찾아 나선 뒤 다른 곳에 또 걸려 빠져나오지 못하면 4초쯤, 플레이어가 계속 걷고 있으면 5~7초 뒤에 순간이동합니다. 1.1.2로 저장한 세이브를 이어서 하는 것은 1.7.104에서 다섯 가지, 1.5.97에서 두 가지 상황으로 확인했습니다. 다만 1.1.1 이하의 세이브 이전·외부 팔로워 시스템 충돌·다층 지형·장시간 플레이가 모두 별도 시나리오로 확인됐다는 의미는 아닙니다.

## 출처

이 모드는 아카라이브 툴리우스 채널에 올라온 도로롱 모드들을 이어서 고친 것입니다.

- [AE SE StellarBlade Nikke Boss Doro ESL](https://arca.live/b/tullius/139831909)
- [AE SE StellarBlade Nikke Boss Doro 도로롱 동료 추가 모드 1.1 업데이트](https://arca.live/b/tullius/142809343)
- [도로롱 동료 크기 조정 v1.1](https://arca.live/b/tullius/140379110)
- [도로롱 동료 스키버 소리 변경 모드](https://arca.live/b/tullius/147985146)
- [뷰지스 리다이브 1.3.1 핫픽스 배포](https://arca.live/b/tullius/153285125)
- [바닐라 영입 버그 수정판](https://arca.live/b/tullius/157782922)
- [도로롱 동물동료 수정판 1.1.2](https://arca.live/b/tullius/166645874)

1.2.0부터 몸과 동작은 스텔라 블레이드의 도로롱(`CH_NPC_Dororong`) 원본 자료로 만듭니다. 원본 자료는 툴리우스 채널의 [Stellar blade Doro Resource](https://arca.live/b/tullius/193005198)에서 받았습니다. 리소스 감사합니다. 원본 자료는 저장소에 넣지 않습니다.
