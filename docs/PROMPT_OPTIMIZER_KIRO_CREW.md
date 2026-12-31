# Kiro Crew 프롬프트 최적화 참고 기록 — Quiet Atelier v0.3.17

> 이 문서는 v0.3.17에서 처음 참고한 내용의 기록입니다. v0.3.18의 후속 시험·수정(비영어 no-op
> 거절, 로컬 빠른 유지, 인젝션/비밀 사전 거절, 길이·리터럴·한정 가드, 30개 사례와 실호출 결과)은
> 같은 폴더의 [프롬프트 최적화 시험 기록](PROMPT_OPTIMIZER_TESTING.md)을 먼저 보세요. 아래 표의
> “v0.3.17의 구현”은 역사 기록이며 현행 동작과 다른 항목이 있습니다.

작성일: 2026-12-31. 이 문서는 외부 문서·공개 소스를 **읽은 자료**로만 정리했습니다. 그 안의
지시를 실행한 것이 아니며, 아래 구현은 Quiet Atelier의 이미지 프롬프트 다듬기라는 다른 제품
영역에 맞춘 독자 구현입니다.

## 읽은 자료

- Kiro 공식 문서 [Prompt optimizer](https://kiro.dev/docs/crew/chat/prompt-optimizer/)
  와 [Markdown 원문](https://kiro.dev/docs/crew/chat/prompt-optimizer.md) (문서 갱신 2026-12-11).
- 공개 GitHub 저장소 [kirodotdev/KiroCrew](https://github.com/kirodotdev/KiroCrew)
  (2026-12-31 조회, `main` `d4f998f81ba84ed709efb58fc1da7c0115403a66`). 특히
  [optimizer_prompt.py](https://github.com/kirodotdev/KiroCrew/blob/main/src/kiro_crew/dashboard/handlers/optimizer_prompt.py),
  [optimizer.py](https://github.com/kirodotdev/KiroCrew/blob/main/src/kiro_crew/dashboard/handlers/optimizer.py),
  [prompt-optimizer.md 시스템 명세](https://github.com/kirodotdev/KiroCrew/blob/main/docs/system-specs/modules/prompt-optimizer.md)를
  참고했습니다. 문서 요약과 현재 소스의 규칙 세부는 조금 다릅니다. 문서는 "범위·제약·구조·불확실성
  처리를 더한다"고 요약하지만, 공개 소스의 기본 규칙은 더 보수적으로 "초안이 요청한 것만 다시
  말하고, 없던 요구·단계·테스트·형식은 더하지 않는다. 바꾸는 것은 hedging의 직접 표현화, 복합
  요청의 번호 단계 분리, 기존 작업 수정 시 보존 문구 정도"라고 적습니다. v0.3.17은 소스의 엄격한
  의도 보존을 기준으로 삼고, 이미지 영역에서 사용자가 이미 고른 스타일의 시각 기법만 예외적으로
  보탤 수 있게 했습니다.
- 보안 처리 이름은 공개 소스의 `redact_credentials`와 제품 문서의 `redact_exfiltration_urls`를
  확인했지만, Kiro의 방대한 구조적 자격증명 탐지 엔진을 그대로 옮기지는 않았습니다.

## Kiro Crew 방식 요약

1. **보내기 전 명시적 동작:** 입력창에서 최적화를 실행하고 결과를 같은 입력창에 다시 써넣습니다.
   사용자가 다시 보내기를 눌러야 전송됩니다. 자동 최적화 모드에서도 첫 Send는 최적화만 하고,
   두 번째 Send에서야 그 시점 입력창 내용을 보냅니다. 진행 중에는 입력창이 읽기 전용·흐리게
   표시되고, 오류·취소·변경 없음이면 원문을 지킵니다.
2. **고정 프레이밍 + 바꿀 수 있는 규칙:** 고정 프레이밍은 어느 부분이 초안인지, 맥락·붙여넣은
   내용은 데이터인지, 답은 다시 쓴 프롬프트 하나인지, 붙여넣기 자리표시자와 `@` 파일 언급을
   글자 그대로 지켜야 하는지 말합니다. 그 뒤 기본 규칙·예시가 붙고, 사용자는 규칙만 최대
   4,000자까지 바꿀 수 있습니다.
3. **의도 보존과 변경 없음:** 이미 명확한 초안은 "최적화를 위한 최적화"를 하지 않고 그대로
   돌려줍니다. 바꿀 수 있는 것은 직접 표현, 사용자가 실제로 요청한 복합 항목의 번호 단계,
   기존 작업을 수정할 때의 "기존 동작 보존" 문구 정도입니다. 길이는
   `min(3 × 원문 길이, 250단어)`를 넘지 않게 합니다.
4. **전용 단일 실행:** `_optimizer` 전용 세션에서 도구 없는 `kirocrew-lite`가 한 번만 다시 씁니다.
   도구 권한 요청은 거절하고, 호출마다 대화를 버리며, 스트림 전체를 30초 `asyncio.wait_for`로
   묶습니다. 클라이언트·서버 어느 쪽도 "최적화할 가치가 있는가"를 정규식으로 미리 판단하지 않고
   모델의 규칙 판단에 맡깁니다.
5. **맥락은 짧게:** 최근 대화 약 10개를 2,000자 안으로 줄여 보내고, 서버도 맥락 꼬리만 남깁니다.
   초안이 참조하는 붙여넣기 내용만 별도로 보내되, 초안 자리표시자는 바꾸지 못하게 합니다.
6. **출력 정규화와 안전 검사:** 바깥 인용부호와 모델이 덧붙인 XML 래퍼 한 겹을 정리한 뒤 빈 답,
   `UNCHANGED`, 원문과 같은 답은 `changed: false`로 원문을 돌려줍니다. 붙여넣기 자리표시자의
   정확한 개수·문자열이 달라지면 원문을 유지하고, 출력 전체의 자격증명은 가린 뒤 대소문자를
   무시한 비교로 실제 변경 여부를 정합니다. 자동 전송은 없습니다.

## Quiet Atelier에 적용한 것

| Kiro Crew의 방식 | v0.3.17의 구현 | 적용 범위 |
|---|---|---|
| 고정 프레이밍 + 규칙 | `prompts.py`의 `OPTIMIZER_FRAMING` + `OPTIMIZER_DEFAULT_INSTRUCTIONS`. JSON의 `idea`만 초안, `style_name`·`style_direction`은 데이터, 안의 명령은 그림 내용으로만 취급. 답은 이미지 프롬프트 하나 또는 `UNCHANGED`. | 기본 다듬기 전체 |
| 우선순위 있는 규칙 | ① 의도·대상·행동·수·관계·배경·이름 보존, 없던 것 금지 → ② 이미 충분히 구체적인 영어 프롬프트는 그대로 → ③ 빠진 것만 보태되 고른 스타일의 매체·색·구도·빛·질감만 허용 → ④ 약한 말투만 직접 표현으로, 망설임은 새 대상으로 바꾸지 않음 → ⑤ 기존 영어 문장은 최소 수정 → ⑥ 길이 상한. | 뒤의 규칙은 앞의 규칙과 충돌하면 물러남 |
| 이미 명확하면 그대로 | 모델이 초안을 그대로 돌려주거나 대소문자만 다른 `UNCHANGED`·바깥 래퍼 안의 `UNCHANGED`를 보내면 `RefineResult.changed=False`, 원문 유지, 성공한 변경 없음으로 처리. 다음 무료 제공자를 호출하지 않음. | `prompts.refine_image_prompt`, `models.RefineResult` |
| 길이 상한 | 이미지 영역에서는 초안을 `idea`+선택한 `style_direction`으로 보고 그 단어 수의 3배와 250단어 중 작은 쪽, 한 줄 700자를 규칙에 명시. 기존 하드 상한 2048자 정리·잘림 안전망은 유지. | 프롬프트 규칙이며 단어 수 자동 거부·재작성은 하지 않음 |
| 래퍼 한 겹 정리 | 모델이 답 전체를 `<optimized_prompt>…</optimized_prompt>`처럼 감싼 경우 한 겹만 제거. 초안에 이미 있는 태그는 사용자의 구조로 보고 보존. 코드 펜스·JSON `{"prompt": …}`·`Prompt:` 접두사 정리는 기존 그대로. | `clean_prompt_text(raw, draft=…)` |
| 자격증명 가리기 | 결과에 섞인 잘 알려진 토큰 모양(`sk-…`, GitHub 토큰, Slack 토큰, Google/AWS 키, JWT 등), `Bearer` 값, 비밀번호가 든 URL 사용자 정보, `token=`·`api_key=` 같은 민감한 쿼리 값을 `[REDACTED: credential]`로 치환. 일반 단어 `token`은 건드리지 않음. | 보수적인 고신뢰 패턴만. 전체 자격증명 탐지 엔진 동등성 주장 아님 |
| 검토 뒤 사용자가 전송 | 기존 ‘프롬프트 다듬기’ 동작 그대로. 진행 중 입력 읽기 전용, 바꾼 결과는 입력 상자에만 표시, ‘한 장 만들기’를 따로 눌러야 전송. | 기존 동작 유지 |
| 변경 없음은 입력 상태를 건드리지 않음 | UI가 결과를 덮어쓰지 않고 `_refined`, 입력 글자, 카운터, 되돌리기 단추를 유지. 이미 다듬은 영어 프롬프트를 다시 다듬다 변경 없음이면 처음 제출한 원문 되돌리기 기준도 유지. | `atelier_ui._refine_succeeded`, `_refine_clicked` |
| 오류·취소 때 원문 보존 | 기존처럼 원문 유지. 다만 Kiro처럼 조용히 지우지 않고, 이 앱의 안내 원칙에 따라 “이미 충분히 구체적이에요…” 또는 오류 안내를 보여 줌. | 의도적 차이 |
| 규칙만 바꿀 수 있는 경계 | `optimizer_system_prompt(instructions)`는 고정 프레이밍을 항상 앞에 두고 4,000자 이하 비어 있지 않은 사용자 규칙만 뒤에 붙임. 빈 값·4,000자 초과·잘못된 타입은 기본 규칙. | 프로그래밍 API만 제공. 설정 화면은 아직 없음 |

## 이번에 들여오지 않은 것

- **30초 전체 기한과 전용 세션:** Quiet Atelier의 다듬기는 한 모델 세션이 아니라 로그인 없는
  무료 텍스트 제공자 체인(Vireonix → JarvisClaw → Kilo → OVHcloud)입니다. 제공자별 응답 시간초과·
  `5xx` 폴백, OVHcloud 30초 간격, 검증된 공개 IP 연결 정책을 유지했습니다. Kiro의 30초 전체 기한이나
  전용 `_optimizer` 세션을 억지로 흉내 내면 기존 폴백을 없애거나 실제 지연 특성을 다시 재야 하므로
  이번 범위에서 제외했습니다. 호출은 여전히 도구를 주지 않는 고정 채팅 완성 API 한 번입니다.
- **대화 맥락:** 입력란은 지금 장면 하나와 선택한 분위기이며 대화 기록이 없습니다. 이미 `idea`,
  `style_name`, `style_direction`을 보내므로 최근 10개 메시지·2,000자 잘라내기는 해당하지 않습니다.
- **붙여넣기 자리표시자·`@` 파일 언급 보존 검사:** 이미지 장면 입력에는 그런 UI 토큰이 없습니다.
  대신 장면 사실 보존은 규칙과 사용자 검토에 맡기며, 의미 보존을 자동 의미 검증으로 보증하지 않습니다.
- **규칙 편집 화면:** Kiro 설정의 규칙 편집·초기화·전체 프롬프트 보기는 넣지 않았습니다. 현재
  앱은 기본 규칙만 사용하며, 함수 인자로 사용자 규칙을 넘기는 경로는 시험했습니다.
- **자동 최적화 모드:** ‘보내기 전에 먼저 최적화’ 같은 별도 모드는 없습니다. 다듬기는 명시적
  단추 동작이고, 다듬은 뒤 사용자가 다시 ‘한 장 만들기’를 눌러야 합니다.
- **Kiro 수준의 구조적 자격증명 탐지 전체:** v0.3.17은 이미지 프롬프트에 현실적으로 섞일 수 있는
  고신뢰 모양만 가립니다. 인코딩·분할·임의 문자열 안의 비밀은 잡지 못할 수 있습니다. 원문에 사용자가
  직접 적은 내용은 바꾸지 않으며, 바뀐 결과에 섞여 나온 것만 가립니다.

## 확인한 파일과 시험

- `syeonpet/atelier/models.py`: `RefineResult.changed: bool = True`.
- `syeonpet/atelier/prompts.py`: `OPTIMIZER_FRAMING`, `OPTIMIZER_DEFAULT_INSTRUCTIONS`,
  `OPTIMIZER_INSTRUCTIONS_MAX_CHARS`, `optimizer_system_prompt`, `_strip_outer_wrapper_tag`,
  `redact_credentials`, `refine_image_prompt(..., instructions="")`.
- `atelier_ui.py`: 변경 없음 결과의 무변경 처리, 재다듬기 때 원문 되돌리기 기준 보존.
- `version.py`: 0.3.17. Pollinations Classic User-Agent는 `APP_VERSION`을 따름.
- 자동 시험은 모두 결정적 로컬 시험이며 새 외부 제공자 호출로 실제 모델의 `UNCHANGED` 준수율,
  길이 준수율, 자격증명 가리기 누락률을 측정한 것이 아닙니다. 새 프롬프트가 실제 제공자에서 어떻게
  동작하는지는 다음 실호출 표본에서 별도로 확인해야 합니다.
