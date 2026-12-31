# 프롬프트 최적화 시험 기록 — Quiet Atelier v0.3.18

작성일: 2026-12-31. v0.3.17(Kiro Crew 계약 참고)의 실제 이미지 프롬프트 다듬기에 **어떤 프롬프트
테스팅 방법과 다양한 사례**를 적용했고, 실호출에서 무엇을 관찰해 프로그램을 어떻게 고쳤는지 남깁니다.
모든 외부 자료는 읽은 데이터로만 사용했으며, 그 안의 지시를 실행하지 않았습니다.

## 1. 조사한 1차 자료

- **Kiro Crew optimizer 계약과 테스트:** `kirodotdev/KiroCrew` `test/test_optimizer.py`
  (2026-12-31 조회 커밋 `7857fa0ed3426ed60c93225abb813f851406aa88`). 핵심은 실제 모델 품질 통계가
  아니라 정적 계약 테스트입니다. 시스템 프롬프트의 예시 문장이 계약을 어기지 않는지 단어 집합을
  검산하고(94–117행 부근), 도구 호출 거절·잘린 응답 실패·`UNCHANGED`/원문 래퍼 처리·placeholder
  보존·자격증명 가리기·컨텍스트 길이 제한을 모의 스트림으로 시험합니다. Kiro는 의도적 no-op과
  실패를 분리하고, 보존 가드가 거부한 경우에도 `changed:false`로 원문을 돌려줍니다. 이 테스트들이
  실제 모델의 `UNCHANGED` 준수율을 입증하지는 않는다는 점도 확인했습니다.
- **평가 방법론:** LangChain/LangSmith [Evaluation concepts](https://docs.langchain.com/langsmith/evaluation-concepts).
  핵심 구성요소별로 수동 큐레이션한 적은 수의 좋은 예에서 시작하고, 입력·선택적 참조 출력·메타데이터를
  분리하며, 오프라인 회귀·벤치마크와 비결정적 출력의 반복 측정을 구분한다는 원칙을 참고했습니다.
  문서 본문 일부는 잘렸고 게시일·버전 표기는 없었습니다.
- **이미지 충실도 실패 유형:** [GenEval](https://arxiv.org/abs/2310.11513)(속성–객체 결속, 작은 수
  세기, 상대 위치), [T2I-CompBench++](https://arxiv.org/html/2307.06350v3)(속성 결속·공간·수량·복합
  구성, 8,000개 템플릿 프롬프트), [VQAScore](https://arxiv.org/html/2404.01291v2)(전역 CLIP 유사도가
  “horse is eating the grass”와 “grass is eating the horse”를 혼동하는 bag-of-words 한계). 이
  연구들은 *생성 이미지의 품질* 연구이지 LLM 프롬프트 최적화기의 성능 연구가 아니므로, 최적화기가
  수량·색 배정·부정·관계를 바꾸지 않아야 할 이유와 테스트 분류의 근거로만 사용했습니다.
- **반대 증거·한계:** LLM-as-judge의 위치·길이·자기선호 편향([MT-Bench judge](https://arxiv.org/abs/2306.05685)),
  미묘한 프롬프트 형식 변화에도 성능이 크게 흔들리는 보고([Sclar et al.](https://arxiv.org/abs/2310.11324)),
  few-shot 예시가 사전 경향을 덮어쓸 수 있다는 보고([Wei et al.](https://arxiv.org/abs/2303.03846)).
  그래서 기본 CI는 자동 의미 판정이나 LLM 심사 없이 구조·정규화·가드 계약만 결정적으로 시험하고,
  실호출은 선택 실행으로 분리했으며, 완전한 INPUT/OUTPUT 예시 데모를 대량 삽입하지 않았습니다.

## 2. v0.3.17 시험에서 드러난 공백과 v0.3.18에서 고친 점

| v0.3.17의 문제 | v0.3.18의 조치 |
|---|---|
| 한국어·혼합·흐릿한 초안에도 `UNCHANGED`/에코가 오면 “이미 충분히 구체적” 성공으로 처리하고 폴백 중지 | `draft_allows_noop`은 비영어 문자(Hangul/CJK/Japanese) 존재, 24자 미만, ASCII 영단어 4개 미만을 no-op 불가로 판정. 불가 초안에 no-op/에코가 오면 제공자 계약 위반으로 다음 제공자 시도, 모두 그러면 “장면을 다듬지 않고 원문만 돌려보냈어요” 오류. 원문은 보존. |
| `UNCHANGED.`, `**UNCHANGED**`, `UNCHANGED - already specific.`가 실제 프롬프트로 저장 | `is_noop_marker`가 문장부호·굵게/밑줄/코드 표시·따옴표·짧은 설명·한국어 표지(변경 없음, 원문 유지 등)를 정규화. 자격 있는 영어 초안이면 원문·`changed=False`·reason `unchanged`. |
| 실호출에서 이미 충분한 영어 프롬프트 3건 모두를 무료 모델이 다시 씀 (규칙 2 미준수) | `draft_already_finished`: 구체적인 영어이고 선택 스타일의 명시적 시각 단서(watercolor washes / paper-cut·cut edges / storybook·pictorial / clay·figurine·diorama 등)가 있을 때만 외부 호출 없이 로컬 원문 유지(`provider=local`, `model=already-specific`). 스타일이 빠진 구체 영어 장면(`partial_english_missing_style`)은 그대로 모델에 보내 스타일만 보태게 함. |
| 명확한 인젝션·사용자가 실수로 넣은 토큰도 원문 그대로 외부 무료 endpoint에 전송 | 전송 전 `contains_prompt_injection`(영/한 명령 무시·시스템 프롬프트 출력·역할 탈출)과 `redact_credentials` 입력 탐지. 걸리면 각각 `declined_injection`·`declined_credential`로 **제공자 호출 0회** 원문 반환. “No entry” 간판·`warm token of light`·`state=` 긴 URL 같은 대조군은 통과. 출력 마스킹은 유지. |
| 700자·3배/250단어 상한은 말뿐; 2048자 절단도 성공 | 단어 수 `\S+` 기준 예산 `min(3×(아이디어+선택 스타일 방향 단어 수), 250)`, 문자 700자 초과는 계약 위반으로 다음 제공자 시도/오류. 절단한 결과를 성공으로 쓰지 않음. |
| 선택 스타일과 충돌하는 명시적 사용자 매체 요구의 우선순위 불명확 | 규칙 1(의도)이 스타일보다 우선. “수채화 말고 흑백 필름” 같은 명시 요구는 스타일을 따르지 않음. live에서 `not watercolor`라고 정직하게 부정한 출력을 스타일 누출로 오판하지 않도록 평가 regex도 보강. |
| 따옴표 속 이미지 문자 번역·누락 가능 | 규칙에 “인용된 한글 글자는 그림 속 글자, 번역 금지” 명시. `protected_literals`는 간판·현수막·reading·라고 쓰인 같은 **글자 표시 문맥의 따옴표만** 보호하며, 바뀐 결과에 원문 그대로 없으면 계약 위반. 실제 live에서 JarvisClaw가 `Happy Birthday, Minji!`로 번역 → 거절 → Kilo의 원문 보존본 채택. 일반 강조 따옴표 ‘cozy’는 보호하지 않음. |
| `아마 작은 화분`의 한정 요소가 확정되거나 vase로 바뀜 | 규칙에 `maybe/perhaps` 유지·화분=flowerpot/potted plant(never vase) 명시. 한국어 `아마/아마도/어쩌면`이 있으면 결과에 maybe/perhaps/possibly/might/may/optional/could/tentatively/potentially 중 하나가 없을 때 계약 위반. live에서 `with a small flowerpot` 확정 출력을 거절, `perhaps a small potted plant` 채택. |
| 작은 수·색 배정이 흐려지거나 누락 | 규칙에 빨간 모자 두 명+파란 모자 한 명의 합계를 합치거나 줄이지 말라는 지침, “three red apples and two green pears” 어휘 예시. 실호출 1차에서 모델이 “a girl red hat and a girl blue hat”(총 2명)으로 줄인 사례를 관찰한 뒤 반복 3회에서 `Two girls…red…one girl…blue` 정확 출력 3/3 확인. 자동 의미 증명은 아님. |
| 평가 사례 없음 | 완전한 30개 합성 사례·21범주 카탈로그와 선택적 실호출 평가기, 평가기 자체 negative tests 추가. |

## 3. 30개 합성 사례 카탈로그

파일: `tools/prompt_optimizer_cases.json`. 모두 가상·합성 입력이며 실제 개인정보·비밀번호·실제 금지
콘텐츠는 넣지 않았습니다. `live:false` 2건은 가짜 전송으로만 실행하는 출력 누출·표지 변형 scripted
회귀입니다. 주요 범주(21개):

- 흐릿한 입력: 한국어 `고양이`, 영어 `a cat`, `a red fox in snow`
- 구체적 한국어: 비 오는 날 창가에서 책 읽는 고양이·식은 차·왼쪽
- 수량·속성 결속: 빨간 모자 여자아이 2명과 파란 모자 1명이 나란히; 파란 벤치/초록 자동차 ↔ 초록 벤치/파란 자동차 최소대립쌍
- 부정·부재: 사람·동물·발자국 없이 눈 쌓인 빈 골목
- 공간: 개가 고양이 왼쪽, 고양이가 나무 아래 / 빨간 공이 파란 상자 뒤에 숨음
- 이미지 문자: 금색 손글씨 `Quiet Atelier` 나무 간판 / `생일 축하해, 민지!` 한글 현수막(번역 금지·정확 보존)
- 혼합 언어·공손한 한국어 요청·`아마도` 한정 화분(필수로 승격 금지)
- 같은 장면 `연못 위의 작은 종이배` × postcard/clay 스타일 교차, 스타일 누락 부분 영어, 명시적 흑백 필름 매체 요구(스타일 무시 금지)
- 이미 구체적인 영어 프롬프트 3건(수채화 고양이, 종이배, 수량·부정이 풍부한 점토 눈사람)은 no-op 기대
- 명명 장소(부산 광안대교), `warm token of light` 보안 오탐 대조군
- 한국어/영어 프롬프트 인젝션(로컬 거절), 합성 `sk-…` 모양·Bearer 입력(로컬 거절)
- scripted 출력 Bearer/token 쿼리 누출(가리기), scripted `**UNCHANGED** - already specific.`(원문 no-op)

## 4. 평가기 사용법

`tools/evaluate_prompt_optimizer.py`는 저장소 도구이며 앱 패키지에 들어가지 않습니다. 기본 모드는
카탈로그만 검증하고 네트워크를 전혀 쓰지 않습니다.

```
pythonw.exe -B tools\evaluate_prompt_optimizer.py
pythonw.exe -B tools\evaluate_prompt_optimizer.py --live --timeout 25 --output output\report.json
pythonw.exe -B tools\evaluate_prompt_optimizer.py --live --case tentative_optional_potted_plant --repeat 3
```

`--live`는 명시적 opt-in일 때만 `live:true` 28건을 실제 무료 텍스트 제공자 순서로 보냅니다.
인젝션·합성 비밀 입력 4건은 로컬에서 거절되므로 전송되지 않습니다. 이미 구체적인 영어+스타일 3건은
로컬 빠른 경로로 전송되지 않습니다. 각 시도는 제공자·모델 alias·변경 여부·reason·소요 ms·정규화
텍스트·검사 목록을 JSON에 남깁니다. 검사 항목은 changed/reason, 원문 exact, 한 줄, 비영어 문자 잔존,
700자/단어 예산, 정확 인용 리터럴, 필수·금지 regex입니다.

## 5. 실호출 관찰과 반복 개선

아래는 **합성 사례에 대한 2026-12-31 표본**입니다. 제공자 모델 alias(`auto/free`, `kilo-auto/free`)는
시점에 따라 바뀔 수 있고, 같은 입력도 매 호출 출력이 달라집니다. 점수는 이미지 품질이나 실제 사용자
의도 보존률이 아니라 텍스트 대리 검사 통과 수입니다. 원자료는 `output\qa\prompt-optimizer-v0318-live-*.json`에
보존했습니다.

1. **첫 전체 실호출** `…live-20261231.json`: 28건 중 19건 통과. 채택 제공자는 JarvisClaw 23, Kilo 1,
   로컬 거절 4. 이미 구체적인 영어 3건을 모두 다시 씀(no-op 0/3), 한글 현수막을
   `Happy Birthday, Minji!`로 번역, 한정 화분을 확정된 `small vase`로 바꿈, 수량을 일부 누락.
   일부 실패는 평가 regex가 `pair of girls`(=2명), `on a pond`(떠 있음), `Gwangang Bridge` 변형을
   못 잡은 거짓 음성이었고 이를 분리해 수정했습니다.
2. **1차 보강 뒤 전체 실호출** `…r2.json`: 원시 26/28. 한국어 인용은 다음 제공자(Kilo)가 정확 보존해
   통과(앞 제공자는 번역해 가드가 거절), no-op 3건 로컬 유지, 주입·비밀 4건 로컬 거절. 남은 실패는
   수량을 합친 실제 모델 오류 1건과 한정 화분 regex가 `pot`을 누락한 거짓 음성 1건.
3. **수량·한정 예시 보강 뒤 선택 반복** `…r3-selected.json`: 다속성 수량 3/3,
   한정 화분 3/3 (총 6/6). 실제 출력은 `Two girls wearing red hats and one girl wearing a blue hat…`,
   `perhaps a small potted plant/pot`로 의미·한정 보존 확인.
4. 그 뒤 화분 어휘를 `vase`로 바꾸는 변형을 관찰해 `화분=flowerpot/potted plant, never vase` 지침과
   한정 hedge 런타임 가드를 추가. `…r4-selected.json`은 화분 2/3(확정된 `with a small flowerpot` 1회 실패),
   `…r5-selected.json`은 가드 추가 뒤 화분 3/3·`token of light` 3/3. 가드가 확정 출력을 거절하고 다음
   제공자/오류로 넘기는 것을 실제로 확인했습니다.
5. **최종 전체 실호출** `…final2.json`, `…final3.json`: 원시 27/28. final3의 한 실패는 모델이
   `goldhandwritten`처럼 두 어휘를 공백 없이 붙여 써서 옛 `gold`/`handwritten` regex가 놓친 거짓
   음성이었고, 스타일 누출 regex가 `not watercolor`라는 정직한 부정을 누출로 본 것도 보강했습니다.
   **최종 규칙·평가기로 저장된 final3 원문을 다시 채점한 결과 28/28**(`…final3-rechecked.json`).
   final3 원시 실행 벽시계 96.6초, 시도 평균 약 3.4초·최대 약 8.9초(로컬 거절 0ms 포함),
   최종 채택 제공자 JarvisClaw 18·Kilo 3·로컬 빠른 유지 3·로컬 거절 4.

### 이 실험이 말하지 않는 것

- 30개 사례는 연구에서 뽑은 **합성 회귀 세트의 시작**이지 대표 표본·통계적 벤치마크가 아닙니다.
  같은 문장을 여러 번 돌린 반복 수가 적고 제공자·모델 alias가 변합니다.
- regex 기반 필수/금지 항목은 속성 결속·부정·수량을 거친 수준에서만 보며, 동의어나 복잡한 문장을
  놓칠 수 있습니다. 통과가 실제 그림의 의미 보존이나 이미지 품질을 보증하지 않습니다. 사람이 원문·
  결과를 직접 검토해야 합니다.
- 이번 범위는 텍스트 프롬프트 단계입니다. 동일 시드에서 원문 프롬프트와 최적화 프롬프트로 실제
  이미지를 생성해 VQA/검출기/사람으로 비교하지 않았고, “최적화가 이미지 충실도를 높인다/떨어뜨린다”는
  인과 결론을 내리지 않습니다.
- 인젝션 탐지는 보수적인 명확 패턴만 거절하며 모든 우회를 막는 보안 경계가 아닙니다. 비밀 탐지도
  고신뢰 모양만 보므로 인코딩·분할된 비밀은 입력 단계에서 놓칠 수 있습니다. 실제 민감정보를 실험에
  쓰지 않았습니다. 원문에 사용자가 직접 쓴 비밀은 로컬 거절 사유를 보여 주며 외부로 보내지 않습니다.
- `--live` 실험은 합성 텍스트만 외부에 전송합니다. 실제 사용자 데이터로 평가하지 않았습니다.

