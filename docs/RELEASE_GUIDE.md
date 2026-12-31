# Windows 패키지·공개 배포 안내

이 문서는 Quiet Atelier v0.3.18의 **공개 설치판**을 만드는 사람과 전달받는 사람을 위한
안내입니다. 공개 자동 업데이트는 공개 GitHub 저장소 `Logic-k/SyeonPet`의 서명된 안정
릴리스만 사용하며 GitHub 계정이나 개인 액세스 토큰이 필요하지 않습니다. 사용자용
설치·제거·체크섬·데이터 보존 설명은 [공개 설치·업데이트 안내](PUBLIC_RELEASE.md)에 있습니다.

## 실행

`SyeonPet.exe`는 같은 폴더의 `main.py`와 포함된 Python 런타임을 실행하는 런처이며,
`run.cmd`는 대체 실행 방법입니다. 둘 중 하나만 옮기는 독립 실행 파일이 아닙니다. 소스와
`assets`, Python·Qt 런타임, `config.json`을 함께 유지해야 합니다.

기존 런처가 같은 폴더의 합성 `main.py`를 실행하는 동작은 별도 임시 폴더에서 확인했습니다.
이 시험만으로 새로 만든 ZIP의 완전성이나 다른 PC의 실행까지 보장할 수는 없습니다.

## 첫 설치와 기존 데이터

권장 방법은 검증한 `SyeonPet-Setup-X.Y.Z.exe`를 실행하는 것입니다. 설치기는 관리자 권한 없이
현재 사용자 폴더에 설치하며, 기존 션 설치 폴더를 선택하면 `config.json`과 패키지에 속하지 않은
사용자 파일을 보존합니다. 비어 있지 않은 임의 폴더·드라이브 루트·다운그레이드·경로 이탈·
중복/예상하지 못한 항목은 거부하고, 임시 폴더에 모두 쓴 뒤 폴더를 교환하므로 실패한 부분 설치를
남기지 않습니다. 설치기를 만들 때는 원본 ZIP을 임시 사본으로 한 번 복사하고 그 사본만 검증·
내장해 검사와 사용 사이의 바뀌기를 막습니다. 기존 설치의 `package-manifest.json` 버전이 없거나
안정 `X.Y.Z` 형식이 아니면 파일을 바꾸기 전에 중단하고, 새 파일 경로가 기존 폴더와 충돌하거나
junction·reparse 지점이 있으면 사용자 파일과 링크 밖 파일을 건드리지 않고 중단합니다. 실행 중인
션은 정상 종료를 요청하고, 남으면 강제 종료하지 않고 중단합니다.

ZIP으로 직접 설치할 때는 **기존 앱과 다른 새 폴더**에 모두 풉니다. ZIP에는 배포용 기본
`config.json`이 들어 있으므로 기존 폴더에 그대로 덮어쓰면 개인 설정을 잃을 수 있습니다.

- 저장 이미지와 JSON 기록은 `%LOCALAPPDATA%\SyeonPet\Atelier`에 남습니다.
- Cloudflare 연결 정보는 현재 Windows 사용자의 DPAPI로 암호화됩니다. 다른 사용자·PC로
  옮기면 다시 연결해야 합니다.
- 작성 중이던 프롬프트·다듬기 원문·되돌리기 상태는 보존되지 않습니다. 중요한 내용은 앱을
  닫기 전에 직접 보관하세요.
- 제거는 설치 폴더의 `션_삭제하기.cmd`로 합니다. 프로그램 파일·바로가기·이 폴더를 가리키는
  자동 실행 등록만 지우고 개인 갤러리·연결 정보·업데이트 데이터는 남깁니다.

외부 AI에 개인정보·비공개 자료를 보내기 전에는 기관의 정책과 허용된 서비스를 확인해야 합니다.

## 공개 업데이트

공개 빌드는 `DISTRIBUTION_CHANNEL = "public"`, `AUTO_UPDATE_ENABLED = True`이며
`updater_core.API_URL`·`RELEASE_ROOT`가 가리키는 공개 GitHub 저장소만 사용합니다.
`updater_ui.UpdatePreparer`는 `updater_core.prepare_update`를 호출하고, 공개 채널의
`update_trust.PUBLIC_KEY_BYTES`로 서명을 검증합니다. GitHub 계정이나 개인 액세스 토큰은
사용하지 않습니다.

- **자동 확인·준비:** 앱 시작 2.5초 뒤 공개 저장소의 최신 안정 릴리즈를 확인합니다.
  새 버전이 있으면 서명된 `update.json`·`update.sig`·ZIP을 내려받아 공개 채널의
  Ed25519 키로 서명·크기·SHA-256·내부 파일 해시를 검증하고, 기존 설치를 건드리지 않은 채
  사용자별 업데이트 대기 폴더에 준비합니다.
- **적용:** 준비가 끝나면 재시작을 확인합니다. 카운트다운은 없고 **나중에**가 기본 단추·Esc·
  처음 초점입니다. **지금 다시 시작**을 직접 선택할 때만 종료·재시작을 거쳐 새 버전을
  시작합니다. 시작 확인에 실패하거나 새 버전이 비정상 종료하면 감독 프로세스가 이전에 검증된
  버전(없으면 기존 설치)으로 되돌립니다.
- **서명 자산 필수:** 공개 저장소의 최신 안정 릴리즈에 ZIP·`update.json`·`update.sig`가
  모두 있어야 자동 업데이트가 동작합니다. 비공개 채널용 코드와 키는 공개 빌드의 업데이트
  경로에서 호출하지 않습니다.
- 저장 이미지는 남지만 작성 중이던 프롬프트·다듬기 원문·되돌리기 상태는 재시작·업데이트 뒤
  보존하지 않습니다.

## 공급자 연결·응답 안전성

- 프롬프트 다듬기는 Vireonix → JarvisClaw → Kilo → OVHcloud 순서로 시도합니다. DNS가 확인한
  공개 IP를 DNS 순서대로 TCP/TLS 연결 시도하고, 연결된 한 곳에만 요청을 한 번 보냅니다.
  요청을 보낸 뒤 응답 시간초과나 `5xx`를 받으면 다음 제공자로 넘어갑니다. 반대로 DNS·연결·TLS
  실패처럼 이 PC가 네트워크에 닿지 못한 로컬 연결 오류는 남은 제공자를 호출하지 않고 중단합니다.
- Pollinations 응답은 매직 바이트뿐 아니라 Qt 완전 디코드를 확인하고, Cloudflare 응답은 JPEG
  EOI·PNG IEND·WebP RIFF 선언 길이와 완전한 디코드를 확인한 뒤에만 저장합니다.
- `config.json`은 JSON 객체와 필드별 타입·유한수·허용 동작만 받아들이고, 잘못된 값은 안전한
  기본값으로 바꿉니다. 형식이 깨진 파일은 기본 설정으로 시작합니다.

## 패키지 생성

Windows에서 저장소 루트를 기준으로 Python 3.10 이상을 사용합니다. `--version`은
`version.py`의 `APP_VERSION`과 일치해야 하며, 출력은 저장소 밖의 **아직 존재하지 않는**
경로여야 합니다.

```powershell
# 공식 포터블 ZIP과 SHA-256
python tools/build_release.py --version 0.3.18 --output <새_출력_폴더>/SyeonPet-0.3.18-windows.zip

# 검증한 공식 ZIP을 내장한 사용자별 설치기와 SHA-256
python tools/build_setup.py --zip <새_출력_폴더>/SyeonPet-0.3.18-windows.zip --output <새_출력_폴더>/SyeonPet-Setup-0.3.18.exe --version 0.3.18
```

`build_release.py`는 기존 ZIP과 `.sha256`을 덮어쓰지 않고, 허용 목록에 있는 런타임·소스·자산과
공개 안내만 포함합니다. 사용자 `config.json` 대신 공개 기본 설정을 쓰고, 보관함·로컬 인수인계
문서·시험 파일은 넣지 않습니다. `package-manifest.json`에는 포함 파일별 SHA-256이 기록되며,
공식 공개 빌드는 `--revision <40자리_커밋_SHA>`를 반드시 지정해 대상 파일이 해당 커밋과
일치하는지 검사하고 `source_commit`을 기록합니다. `--revision` 없는 빌드는 `source_commit`이
`null`인 개발용 시험 산출물이므로 배포하지 않습니다.

`build_setup.py`는 공식 이름·버전·매니페스트·파일 해시가 맞는 ZIP만 받아 설치기를 만듭니다.
원본 ZIP을 임시 사본으로 한 번 복사한 뒤 그 사본을 검증하고 같은 사본을 내장하므로, 검사 뒤
원본 경로가 바뀌는 경쟁을 쓰지 않습니다. 설치기에도 버전·파일 목록·안전 경로 검사가 들어가며,
기존 설치기나 체크섬이 있으면 덮어쓰지 않습니다.

## 기본 시험과 격리 스모크

내장 Python/PySide6로 기본 시험을 실행합니다. 기본 게이트에는 아틀리에·UI·공개 배포 정책·
비공개 채널 회귀·런타임 회복·설치기·서명·패키지 시험이 포함됩니다.

```powershell
.\pythonw.exe -B tools\run_tests.py
```

임시 폴더에 만든 ZIP은 격리 스모크로 확인합니다. 스모크는 임시 추출 폴더에서 `main.py`만
합성 래퍼로 바꾸고, QSettings 기본 형식을 INI·임시 `qa-settings`로 돌려 실제 사용자의 HKCU
설정과 `onboarding_seen`을 읽거나 쓰지 않게 합니다. 업데이트 준비기도 `enabled` 키워드를 받는
무네트워크 대체물로 바꿉니다.

```powershell
.\pythonw.exe -B tools\smoke_release.py <임시_폴더>/SyeonPet-0.3.18-windows.zip
```

스모크는 합성 이미지 작업자로 런처 기동·아틀리에 결과·로컬 갤러리 저장을 확인하고, 별도의
정책 프로브로 실제 production `main`을 `run_name='__main__'`으로 실행합니다.
프로브는 `QApplication.exec`를 짧게 이벤트 펌프한 뒤 종료하고, 그동안
`updater_switch.bootstrap`·`wait_for_restart`·`notify_ready`·`UpdatePreparer.check`·
`updater_core.prepare_update`·`private_update.prepare_private_update`·`socket.connect`/
`connect_ex` 호출을 기록합니다. 공개 빌드는 공개 `updater_core.prepare_update`가 정확히 1회
호출되고 비공개 준비 함수·실제 소켓 연결은 0이어야 합니다. `AUTO_UPDATE_ENABLED=False`이거나
채널이 `public`이 아니거나 비공개 경로가 호출되면 실패합니다.
QSettings는 임시 INI로, `LOCALAPPDATA`·`APPDATA`는 임시 폴더로 돌립니다. 실제 외부 AI·실제
업데이트 서버를 호출하지 않습니다. 임시
폴더·미리보기에서 앱을 실행한 뒤에는 작업 규칙에 따라 트레이 아이콘 흔적을 정리하고 드라이런이
0인지 확인합니다.

## 업데이트 서명과 배포 담당자 안내

공개 자동 업데이트 릴리스에는 표준 이름의 ZIP과 함께 버전별 업데이트 정보·Ed25519 서명
파일이 필요하며, 공개 저장소의 최신 안정 릴리스에 ZIP·`update.json`·`update.sig` 세 자산을
모두 올려야 합니다. 서명에는 공개 채널의 키를 사용합니다.

```powershell
python tools/sign_update.py --channel public --archive <검증한_SyeonPet-X.Y.Z-windows.zip> --private-key <별도_보관한_개인키_PEM> --output-dir <새_서명_파일을_보관할_폴더> --openssl <OpenSSL_3_실행_파일>
```

개인키는 저장소·릴리스 자산·배포 ZIP·문서·로그에 두지 않습니다. 앱에 고정된 공개 채널
공개키와 맞지 않는 개인키는 서명 도구가 거부합니다. 같은 버전의 ZIP·업데이트 JSON·서명 파일을
공개 저장소의 같은 릴리스에 함께 올리고, 실제 준비·적용·복구 과정을 확인해야 합니다. ZIP의
`.sha256`은 무결성 확인용이며 서명을 대신할 수 없습니다.

업데이트 메타데이터 서명은 Windows 실행 파일의 Authenticode 서명과 다릅니다. 현재 공개
실행 파일은 Authenticode 서명되지 않았으므로 SmartScreen 경고가 표시될 수 있습니다. 전달
경로와 `.sha256`을 확인하고, 코드 서명 여부는 별도 배포 결정으로 다룹니다.

개인키가 유출되거나 사라지면 공개키가 고정된 기존 앱의 신뢰 관계를 그대로 유지할 수 없습니다.
개인키 접근 권한을 제한하고 안전한 오프라인 백업과 사고 대응 절차를 마련하세요.
