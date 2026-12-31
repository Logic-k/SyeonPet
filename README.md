<div align="center">
  <img src="docs/images/syeon-v020-banner.png" alt="책상 위에서 반갑게 손을 흔드는 션" width="760"><br><br>
  <img src="docs/wave.gif" alt="인사하는 데스크톱 펫 션" width="150">
  <h1>션 · SyeonPet Quiet Atelier</h1>
  <p><strong>조용한 책상 위에서, 마음에 드는 장면을 한 장의 이미지로.</strong><br>
  Windows 데스크톱 펫 션과 무료 AI 이미지 스튜디오</p>
  <p>
    <a href="https://github.com/Logic-k/SyeonPet/releases/latest"><img src="https://img.shields.io/badge/release-v0.3.18-cf1c4b?style=for-the-badge" alt="최신 릴리즈 v0.3.18"></a>
    <img src="https://img.shields.io/badge/platform-Windows%20x64-2d80c8?style=for-the-badge" alt="Windows x64">
    <img src="https://img.shields.io/badge/tests-585%20passed-2e9b66?style=for-the-badge" alt="자동 시험 585건 통과">
    <img src="https://img.shields.io/badge/update-signed%20public%20feed-6b5bd2?style=for-the-badge" alt="서명된 공개 자동 업데이트">
  </p>
</div>

> **🎉 v0.3.18 공개 릴리즈** — 2026년 12월 31일 공개했습니다. 책상 위의 션과 함께 **한 줄 장면을 이미지로 만들고, 옷을 갈아입히고, 집중·휴식 시간을 챙기는** 작은 스튜디오입니다. 공개 자동 업데이트는 서명된 릴리즈만 사용하며 GitHub 계정이나 개인 토큰이 필요 없습니다.

<p align="center">
  <a href="#-빠른-시작"><strong>🚀 빠른 시작</strong></a>
  &nbsp;·&nbsp;
  <a href="#-션-아틀리에--한-줄이-그림-한-장이-됩니다"><strong>🎨 아틀리에</strong></a>
  &nbsp;·&nbsp;
  <a href="https://homedroid.tail6815cf.ts.net/syeonpet/"><strong>🌐 소개 페이지</strong></a>
  &nbsp;·&nbsp;
  <a href="docs/ATELIER.md"><strong>📖 사용 안내</strong></a>
  &nbsp;·&nbsp;
  <a href="docs/PUBLIC_RELEASE.md"><strong>📦 설치·업데이트</strong></a>
</p>

---

## ✨ v0.3.18 한눈에

- **🎨 션 아틀리에** — 한국어 한 줄 장면에 분위기를 골라 주면 무료 AI가 이미지 한 장을 만듭니다. 결과는 내 PC 갤러리에만 저장됩니다.
- **🪄 프롬프트 다듬기** — 짧은 문장은 이미지용 영어 프롬프트로 다듬고, 이미 충분히 구체적인 영어 문장은 원문을 그대로 지킵니다.
- **🛡️ 안전한 전송과 정직한 실패** — 명확한 프롬프트 인젝션·토큰·Bearer 입력은 보내기 전에 거절하고, 실패하거나 취소해도 원래 문장을 잃지 않습니다.
- **🎁 무료로 바로 시작** — Pollinations Classic은 가입·키·카드 없이 사용할 수 있습니다. 원하면 내 Cloudflare Workers AI 계정을 선택적으로 연결할 수 있습니다.
- **🐾 함께 남긴 션** — 쓰다듬으면 하트로 답하는 데스크톱 펫, 옷장 12종, 10·25·50분 집중과 5분 휴식 타이머.

---

## 🎨 션 아틀리에 — 한 줄이 그림 한 장이 됩니다

<p align="center">
  <img src="docs/images/atelier-result.png" alt="Quiet Atelier 실제 앱 화면. 왼쪽에 장면 입력과 네 가지 분위기 카드, 오른쪽에 완성된 창가의 고양이 그림과 내 이미지 갤러리가 보입니다." width="820">
</p>
<p align="center"><sub>실제 앱 화면 · 왼쪽의 ‘오늘의 생각’에 장면을 적고, 분위기를 고른 뒤 오른쪽에 결과가 나타납니다.</sub></p>

### 🪄 네 단계면 한 장이 완성됩니다

1. **장면을 한 줄로 적습니다** — “비 오는 날 창가에서 책 읽는 고양이, 따뜻한 차 한 잔”처럼 떠오른 장면을 한국어로 편하게 적습니다.
2. **분위기를 고릅니다** — 종이 오려 붙이기 · 수채화 엽서 · 동화책 파스텔 · 포근한 점토 인형 중 하나를 고릅니다.
3. **‘한 장 만들기’를 누릅니다** — 계정 연결이 없으면 Pollinations Classic 공식 무료 경로가 최대 768×768 JPEG 한 장을 만듭니다. 같은 인터넷 연결에서 45초에 한 장이며 작은 Pollinations 로고가 들어갑니다.
4. **내 갤러리에 모읍니다** — 완성된 그림과 사용한 프롬프트를 PC의 `%LOCALAPPDATA%\SyeonPet\Atelier`에 저장합니다. 최근 이미지를 다시 보고, 한 장씩 지우거나 갤러리를 비울 수 있습니다.

<p align="center">
  <img src="docs/images/art-window-cat.jpg" alt="비 오는 날 창가에서 책 읽는 고양이를 수채화 엽서 분위기로 만든 실제 결과물" width="330">
  &nbsp;&nbsp;
  <img src="docs/images/art-paper-boat.jpg" alt="연못 위에 떠 있는 작은 종이배를 수채화풍으로 만든 실제 결과물" width="330">
</p>
<p align="center"><sub>개발 중 실제 무료 경로에서 만든 예시입니다. 결과물은 모델과 시점에 따라 달라집니다.</sub></p>

### 🧪 프롬프트 다듬기는 이렇게 달라졌습니다

| | 내용 |
|---|---|
| **문장이 막막할 때** | ‘프롬프트 다듬기’를 누르면 로그인 없는 외부 무료 텍스트 AI가 장면을 더 구체적인 이미지용 문장으로 다듬습니다. 다듬은 문장은 직접 고칠 수 있고, 다듬은 뒤 이미지를 자동으로 만들지 않습니다. |
| **원문을 지키는 경우** | 이미 충분히 구체적인 영어 프롬프트에 스타일을 고른 경우에는 외부 호출 없이 원문을 그대로 유지합니다. 변경 없음이 정상인 응답은 원문과 되돌리기 기준을 그대로 둡니다. |
| **그대로 돌려보내는 답은 거절** | 한국어·혼합·흐릿한 초안을 다듬지 않고 그대로 돌려주는 응답은 성공으로 인정하지 않습니다. 다음 무료 제공자를 시도하고, 모두 그러면 원문을 지킨 채 솔직하게 오류를 안내합니다. |
| **전송 전에 거절** | 명확한 프롬프트 인젝션이나 토큰·Bearer·비밀번호가 든 URL처럼 민감한 입력은 외부로 보내지 않습니다. 결과에 섞인 자격증명 모양의 문자열은 가려서 보여 줍니다. |
| **의미를 지키는 규칙** | 작은 수량과 색·재질의 대상 결속, 좌우·위아래·앞뒤 관계, 없다·없이 같은 부정, 간판·현수막의 인용 글자, `아마` 같은 한정 표현, 사용자가 고른 매체·스타일을 함부로 바꾸지 않습니다. 700자·단어 예산을 넘으면 잘라 쓰지 않고 거절합니다. |

- **실패해도 원문은 그대로:** 시간초과·한도 초과·오류·취소가 생겨도 입력한 장면을 잃지 않습니다. 무료 텍스트 제공자는 Vireonix → JarvisClaw → Kilo → OVHcloud 순서로 best effort 시도합니다.
- **직접 연결도 선택:** 더 많이·로고 없이 만들고 싶다면 ‘무료 이미지 연결’에서 내 Cloudflare Account ID와 Workers AI 토큰을 연결합니다. 연결 정보는 Windows DPAPI로 현재 사용자에게만 암호화해 저장합니다.
- **시험으로 다져진 동작:** 30개 합성 사례·21개 범주와 선택 실행 평가기로 프롬프트 다듬기를 점검했습니다. 자세한 조사·표본·한계는 [프롬프트 최적화 시험 기록](docs/PROMPT_OPTIMIZER_TESTING.md)에 투명하게 남겼습니다.

> **💛 무료 AI를 쓸 때 기억해 주세요** — 프롬프트 다듬기는 버튼을 누를 때만 입력한 장면을 외부 무료 텍스트 서비스로 보냅니다. Pollinations는 최종 프롬프트가 URL에 실리고 같은 주소의 결과가 공개 캐시로 다시 보일 수 있으며, Cloudflare는 직접 연결한 경우에만 내 계정을 사용합니다. 민감한 개인정보·비밀 이미지·학생 작품은 무료 외부 AI에 입력하지 마세요. AI가 만든 글자·수치·사실과 이미지 품질은 생성할 때마다 달라질 수 있습니다.

---

## 🐾 션과 함께하는 하루

| 기능 | 이렇게 즐겨요 |
|---|---|
| **🐾 데스크톱 펫 션** | 책상 위를 걷고, 기다리고, 졸고, 낮잠을 잡니다. 마우스로 잡아 옮기거나 살짝 던지면 여러 모니터에서도 각 화면의 바닥을 찾아 내려앉습니다. |
| **💖 쓰다듬기와 말풍선** | 머리 위를 쓰다듬으면 하트가 피어오릅니다. 걷기·인사·기지개·춤·점프·꾸벅 인사 같은 실제 모션과 차분한 말풍선이 함께합니다. |
| **👗 션의 옷장 12종** | 기본 모습, 모자 3종(별 베레모·해바라기 모자·분홍 리본 모자), 목도리 3종, 의상 5종을 큰 미리보기와 카드로 바로 입혀 봅니다. 움직임 재생·프레임 슬라이더·좌우 반전이 있습니다. |
| **⏱️ 집중·휴식 타이머** | 10·25·50분 집중과 5분 휴식을 고르고, 25분 집중+5분 휴식 반복 사이클을 시작합니다. 남은 시간은 션 위의 배지로 보이고, 네 번 집중한 뒤에는 15분 긴 휴식이 이어집니다. |
| **🌙 차분하고 조용하게** | 차분 모드·고요 모드·Windows 동작 줄이기 따르기, 말풍선 끄기, 클릭 통과 모드(`Ctrl+Alt+S` 해제), Windows 시작 시 자동 실행을 지원합니다. |

---

## 🚀 빠른 시작

**Windows 10/11 x64**에서 사용합니다. 최신 공개판은 [GitHub Releases](https://github.com/Logic-k/SyeonPet/releases/latest)에서 받습니다.

### 방법 A · 설치 파일 (권장)

1. `SyeonPet-Setup-0.3.18.exe`를 내려받아 실행합니다. 관리자 권한을 요구하지 않습니다.
2. 설치 폴더를 확인하고 설치합니다. 기본 경로는 `%LOCALAPPDATA%\Programs\SyeonPet`입니다.
3. 바탕화면·시작 메뉴 바로가기 또는 설치 폴더의 `SyeonPet.exe`로 실행합니다.

### 방법 B · 무설치 ZIP

1. `SyeonPet-0.3.18-windows.zip`을 **새 폴더**에 모두 풉니다. `SyeonPet.exe` 하나만 따로 옮기면 동작하지 않습니다.
2. 폴더 안의 `SyeonPet.exe` 또는 `run.cmd`를 실행합니다. 바탕화면 바로가기가 필요하면 `바탕화면에_션_바로가기_만들기.cmd`를 실행합니다.

> **SmartScreen 안내** — 공개판 실행 파일에는 Windows Authenticode 서명이 없어 “Windows의 PC 보호” 경고가 나올 수 있습니다. 공식 릴리즈에서 받은 파일인지 확인하고 `.sha256` 해시가 실제 파일과 같은지 대조한 뒤 실행해 주세요. 업데이트용 Ed25519 서명과 Authenticode 서명은 다릅니다.

### 🔄 자동 업데이트

- 앱을 시작할 때와 설정 메뉴의 **업데이트 확인**에서 공개 GitHub 저장소 `Logic-k/SyeonPet`의 최신 안정 릴리즈를 확인합니다.
- 새 버전은 **Ed25519 서명 + 크기 + SHA-256 + 내부 파일 해시**를 검증한 뒤 별도 대기 폴더에 준비합니다. 기존 설치나 저장 이미지를 바로 덮어쓰지 않습니다.
- GitHub 계정이나 개인 액세스 토큰은 필요하지 않습니다. ‘나중에’가 기본이며 ‘지금 다시 시작’을 직접 선택할 때만 적용됩니다. 시작에 실패하면 이전에 검증된 버전으로 되돌립니다.
- 자세한 설치·업데이트·제거·데이터 보존 안내는 [공개 설치·업데이트 안내](docs/PUBLIC_RELEASE.md)에 있습니다.

---

## 🛡️ 개인정보와 안전

- **기본은 내 PC 안에서** — 펫·옷장·타이머는 로컬에서 동작하고, 저장 이미지와 JSON 기록은 `%LOCALAPPDATA%\SyeonPet\Atelier`에 남습니다.
- **외부 전송은 버튼을 누를 때만** — 프롬프트 다듬기는 입력한 장면과 선택한 분위기 방향을, 이미지 생성은 최종 프롬프트를 외부 서비스로 보냅니다. 다듬은 결과를 자동으로 전송하지 않습니다.
- **민감 입력 보호** — 명확한 프롬프트 인젝션·토큰·Bearer 입력은 전송 전에 거절하고, 결과의 비밀 값은 가립니다. 다만 모든 민감 정보를 완벽히 탐지하는 보안 제품은 아니므로 중요한 비밀은 직접 입력해 주세요.
- **자격증명 보관** — 선택한 Cloudflare 연결 정보는 Windows DPAPI로 현재 사용자에게만 암호화해 저장합니다. 다른 Windows 사용자나 다른 PC로 옮길 수 없습니다.
- **공개 업데이트는 공개 정보만** — 업데이트 확인은 공개 GitHub 저장소에 설치 버전을 확인하는 요청을 보내며 GitHub 계정·개인 토큰을 저장하거나 전송하지 않습니다.
- **제거** — 설치 폴더의 `션_삭제하기.cmd`는 설치한 프로그램 파일·바로가기·이 폴더를 가리키는 자동 실행 등록만 지우고 개인 갤러리·연결 정보·업데이트 데이터는 남깁니다.

---

## 📂 패키지 구조

```text
SyeonPet/
├── main.py                       # 트레이 메뉴·펫·아틀리에·옷장·타이머 진입점
├── pet.py / behavior.py / bubble.py
├── wardrobe.py / focus_timer.py
├── atelier_ui.py                 # 션 아틀리에 화면과 갤러리 UI
├── private_update.py / private_update_ui.py
├── updater_core.py / updater_ui.py / updater_switch.py
├── update_trust.py               # 공개·비공개 채널의 고정 Ed25519 공개키
├── version.py                    # v0.3.18 · 공개 채널 정책
├── syeonpet/
│   └── atelier/
│       ├── prompts.py            # 다듬기 규칙·가드·자격증명 가리기
│       ├── free_text.py          # 무료 텍스트 제공자 폴백
│       ├── pollinations.py       # 계정 없는 무료 이미지 생성
│       ├── cloudflare.py         # 선택적 Cloudflare Workers AI 연결
│       ├── gallery.py            # 내 PC 갤러리
│       └── models.py / transport.py / workers.py
├── tools/
│   ├── build_release.py / build_setup.py
│   ├── sign_update.py            # Ed25519 업데이트 서명 도구
│   ├── smoke_release.py          # 격리 스모크·공개 정책 프로브
│   └── evaluate_prompt_optimizer.py
├── docs/
│   ├── PUBLIC_RELEASE.md         # 공개 설치·업데이트 안내
│   ├── ATELIER.md                # 상세 사용 안내
│   └── PROMPT_OPTIMIZER_TESTING.md
├── tests/                        # 자동 시험 585건
└── assets/                       # 션 스프라이트·옷장·모션
```

---

## 📚 문서와 시험

- [📖 션 아틀리에 사용 안내](docs/ATELIER.md) — 프롬프트 다듬기, 무료 이미지 경로, 갤러리, 문제 해결
- [📦 공개 설치·업데이트 안내](docs/PUBLIC_RELEASE.md) — 설치, 자동 업데이트, 제거, 데이터 보존, 외부 전송
- [🧪 프롬프트 최적화 시험 기록](docs/PROMPT_OPTIMIZER_TESTING.md) — 30개 합성 사례·21개 범주, 실제 표본과 한계
- [🧭 Kiro Crew 프롬프트 최적화 참고 기록](docs/PROMPT_OPTIMIZER_KIRO_CREW.md) — v0.3.17의 설계 배경과 대응표
- [🛠️ Windows 패키지·공개 배포 안내](docs/RELEASE_GUIDE.md) — 직접 빌드·서명·검증하는 방법
- [📜 오픈소스 제3자 라이선스 고지](tools/THIRD_PARTY.md)

**현재 공개판 검증:** v0.3.18 공개 소스에서 자동 시험 **585/585 통과**(실패·오류·건너뜀 0). ZIP·Setup 반복 빌드 해시 일치, 격리 스모크와 공개 정책 프로브 통과, 공개 Ed25519 서명·원격 자산 해시 검증, 기존 공개 업데이터로 실제 업데이트 준비까지 확인했습니다. 실제 다른 PC·고DPI·다중 모니터·화면 읽기 프로그램의 사람 최종 검수와 생성 이미지 품질 평가는 별도입니다.

---

<div align="center">
  <sub>조용한 책상 위의 작은 스튜디오 · <a href="https://github.com/Logic-k/SyeonPet">Logic-k / SyeonPet</a></sub><br>
  <sub>부산광역시교육청의 공식 배포 페이지가 아닙니다. · © 2026 SyeonPet</sub>
</div>
