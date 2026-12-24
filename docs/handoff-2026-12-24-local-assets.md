# 인수인계: 로컬 에셋 변환 (2026-12-24)

> **2026-12-24 추가: Task 12~15 완료.** 로비 290개 변환 실패 0, 정답지 비교 49개 파일 모두 `unresolved=0 missing=0`, 로컬 모드에서 290개 모두 열림(HTTP 오류 0). 아래 본문은 그 전 시점의 기록이다.
>
> **2026-12-25 추가: 입자 색 수정.** `tickLobbyParticles`가 수명 색으로 시작 색을 덮어쓰던 것을 유니티처럼 곱하게 고쳤다(사용자 승인으로 "렌더링 식은 바꾸지 않는다"의 예외). 클라우드 모드에도 적용된다. 테스트는 `tests/particle_start_color_test.mjs`.
>
> **2026-12-25 추가: 동작 전환 시간.** 본체 클립은 그 로비의 `clip_graph` 값을 먼저 쓰고, 없을 때만 이름별 공통 값(`clip_intro_mix`)을 쓴다(`clipIntroMix`). 배경 골격은 `clip_graph`에 없어 공통 값을 그대로 쓴다. 테스트는 `tests/clip_mix_test.mjs`.
>
> `7d96e01`까지 `main`에 병합하고 fork에 push했다.
>
> 남은 일
> - 하나에 대기 화면 위쪽의 약 30px 검은 띠(원인 미확인)

브랜치 `feat/local-assets`. 15개 작업 중 11개를 끝냈다. 다음은 **Task 12(파티클)**.

- 목표: 원작자 서버 없이, JP 원본에서 직접 변환한 데이터로 `npm start` 재생
- 설계: `docs/superpowers/specs/2026-12-24-local-assets-design.md`
- 계획: `docs/superpowers/plans/2026-12-24-local-assets.md` (작업별 요구사항)

## 다시 시작하는 방법

1. 이 문서와 계획의 Task 12를 읽는다.
2. 이 PC라면 `.superpowers/sdd/2026-12-24-local-assets/progress.md`가 전체 기록이다(git에 없음). 결정 A~Z의 원문, 작업별 보고서(`task-N-report.md`), 캡처(`shots*/`), 게임 화면(`shots11/game/`)이 같은 폴더에 있다. 기록 속 커밋 번호는 작성자 이름을 바꾸기 전 것이라 지금과 다르다. 옛 번호는 로컬 백업 브랜치 `backup/local-assets-pre-rename`에서 찾는다.
3. 진행 방식: 작업마다 구현 → 검토 → 수정 → 재검토. 끝나면 브랜치 전체 검토.

## 상태

| 작업 | 내용 | 상태 |
|---|---|---|
| 1~8 | 비교기, 원본 색인, 스파인, 상호작용, 빌드, 테이블, 공용 리소스, 플레이어 로컬 모드 | 완료 |
| 9 | 첫 재생 확인, 끌기 배율과 시선 잠금 수정 | 완료 |
| 10 | 동작 연결, 오프닝, 활성 구간 | 완료 |
| 11 | 후처리 값, 빛 등급, 플레이어 색 계산 수정 | 완료 |
| 12 | 파티클 | **다음** |
| 13 / 14 | 추가 메시 / 소리 | 남음 |
| 15 | 290개 전체 변환, 확인, README·AGENTS | 남음 |
| 마지막 | 브랜치 전체 검토, `main` 병합 여부 결정 | 남음 |

`assets/`에는 확인용 로비 11개만 있다. 전체 변환은 아직 한 번도 끝까지 하지 않았다(추정 2.1GB, 5~6분). **Task 15 전에는 `build.py`에 항상 `--only`를 붙인다.**

## 명령

```powershell
python tools/local_assets/build.py --only CH0358_home,Hanako_home
python tools/local_assets/compare.py --module post --only Hanako_home
python -m unittest discover -s tools/local_assets/tests
npm run test:unit
```

- 원본 경로는 `tools/local_assets/local.json`(git에 없음), 정답지는 `.reference/`(git에 없음)에 있다. 정답지는 비교에만 쓴다.
- 출력이 바뀌는 수정에는 `build.py`의 `CONVERTER_VERSION`을 올린다(현재 8).
- `scripts/light_census.mjs`, `scripts/light_score.py`를 고치거나 `spine-core`를 올려도 상태 키는 바뀌지 않는다. 이때도 버전을 올린다.
- `test:unit`은 46개 중 24개가 실패한다. 전체 데이터가 없어서 생기는 실패이며, Task 15 뒤에 다시 판단한다.

## Task 11의 색 수정

실제 게임 화면 5장(CH0318 두 장, 아루, 슌, CH0123)과 맞춰 플레이어를 고쳤다.

| 화면 | 평균 색 차이, 수정 전 → 후 (0~255) |
|---|---|
| CH0318 (한국어 자막) | 28.7 → 2.1 |
| CH0318 (일본어 자막) | 28.7 → 7.4 (게임 화면 두 장끼리도 비슷하게 다름) |
| 아루 | 42.8 → 5.2 |
| 슌 | 4.0 → 3.3 |
| CH0123 | 6.8 → 2.7 |

- LogC 상수를 URP 값으로 고침. 어두운 부분이 검게 뭉개지던 원인이다.
- v2 방식에서 감마를 두 번 풀던 것을 고침.
- 필터의 중간 텍스처를 `rgba16float`로 바꿈. 8비트 선형이라 어두운 색이 12단계 안팎으로 끊기던 문제다(지금은 46~61단계). `HDR_MODE`가 켜져 있고 WebGL2 확장이 있을 때만 적용된다.
- 색 보정(LGG)이 있으면 plain으로 그리던 규칙을 없앰. 약 152개 로비가 v2로 바뀐다. **게임 화면으로 확인한 것은 3개뿐이다.** CH0230, CH0284, Koharu와 T3 등급은 plain을 유지한다.
- 렌즈 왜곡은 볼륨 세기를 따른다. CH0123 오프닝의 약 2초짜리 왜곡은 세기 데이터가 없어 지금은 나오지 않는다.
- 대기 화면의 `_C` 세기는 오프닝 곡선의 끝값이 더 낮으면 그 값을 쓴다. 아루, 츠바키, 히나만 바뀐다.

**근거가 약한 것:** 아루의 대기 밝기. 받은 아루 화면은 후처리가 꺼진 상태로 보인다(색 번짐이 없음). Unity 문서대로라면 1.44배 밝기가 맞을 수도 있다. 후처리를 켠 아루의 대기 로비 화면이 있으면 결론이 난다. 받은 화면은 모두 스토리 장면(AUTO/MENU)이다.

## 남은 작업에 전할 것

**Task 12 (파티클)**
- 통과 기준에 게임 화면 비교를 넣는다. 슌의 무지개 반짝임(반복 5개, 오프닝용 별 2개), 아루의 빛 먼지, CH0123의 둥근 빛, CH0318의 빛 점.
- `renderer/app.js`의 `TOGGLE_WINDOWS[로비][path_id]`는 `.windows` 아래를 읽어야 한다. 지금은 CH0217, CH0301의 이벤트 파티클이 동작을 따르지 않는다. 테스트를 먼저 쓴다.
- 오프닝 뒤 다시 켜지는 파티클 8개 로비(CH0145, 0172, 0179, 0287, 0292, 0302, 0325, 0337)를 화면으로 확인한다.
- `find_asset`은 이름이 빈 Shader를 찾지 못한다. PPtr이 풀리지 않으면 `CAB_MEMBERS`를 넓힌다.
- 중간 텍스처가 float이 되어 1을 넘는 밝기가 합성 도중 유지된다. 가산 파티클 위에 다른 그림이 겹치거나 흐림이 걸리면 전보다 밝을 수 있으니 확인한다. 오프닝의 흐림(DOF)도 수정 전후를 비교하지 못했다.
- 로비를 바꿀 때 `not found in the Cache` 경고가 4개 찍힌다. 전부터 있던 것인지 모른다.
- 시작할 때 `Vite dev server 連線失敗`가 찍히는 이유를 본다. 앱은 정상으로 열린다.

**Task 14 (소리)**
- `mixVoicePcm`에 KR→JP 대체가 없어, 한국어 음성을 고르면 JP 음성만 있는 학생의 내보낸 영상에 목소리가 빠진다.
- 같은 학생의 대사가 0.2~0.4초 늦게 시작한다. `.local.json`의 `kr_voice_missing` 경고로 미리 알 수 있다.

**Task 15 (전체)**
- 첫 변환 전에 `.local.json`을 먼저 쓴다.
- 우리 출력과 맞지 않는 테스트: `c04_data_coverage`, `aspect_scale`, `lobby_display_names`, `toggle_windows`(`_meta.n_lobbies`), `post_weights`, `post_gaps`.
- 눈으로 볼 로비: CH0284, v2로 바뀐 로비 몇 곳, 정답지에 후처리 값이 없던 11개(CH0252, 0320, 0321, 0322, 0327, 0339, 0340, 0368, 0369, 0379, 0380), 츠바키, 히나.
- 들어 볼 자막: ch0326_5_2, ch0173_6_1, ch0182_2_2, ch0182_4_2, ch0235_2_2. 지금까지 소리를 귀로 확인한 적은 없다.
- README에 KR 음성이 없는 두 이유를 적는다. "아직 글로벌 서버 데이터에 없음"과 "일본어 음성만 제공"(콜라보).
- `state.json`의 `owned`에 없는 파일 5개가 적혀 있다.
- 원인을 모르는 일: CH0186 실행이 한 번 오류 없이 종료됨(재현 안 됨).

## 바꾸지 않을 규칙

- 원본 폴더와 설치된 게임은 읽기만 한다.
- 게임 에셋, 추출한 글꼴, `.reference/`, `local.json`은 커밋하지 않는다. 모리사와 글꼴(ShinMGoUpr)은 상용이라 이 PC에서만 쓴다.
- 앱을 패키징하면 `assets/loading/**`의 게임 파일과 글꼴이 함께 들어간다. 배포 전에 반드시 사용자에게 확인한다.
- 정답지와 다른 값은 `known_diffs.json`에 이유와 근거(번들과 path_id)를 적는다.
- 신규 학생과 콜라보 학생에게 KR 음성이 없는 것은 정상이다.

## 미뤄 둔 작은 개선

마지막 전체 검토에서 고칠지 정한다. 전체 목록은 `progress.md`의 `minor (deferred)` 줄에 있다.

- `Opened.require`와 `Prefab._strict` 중복, `build.py`가 `compare.py`를 import하는 구조
- `clips.intro_mix`의 `except Exception`이 ImportError도 삼킴
- 움직이는 스프라이트나 볼륨이 둘일 때 마지막 곡선만 남음, AnimationTrack의 일반 클립을 조용히 무시함
- 꺼진 노드의 볼륨도 읽음(지금은 세기가 모두 0)
- `render_mode`와 `app.js`를 맞춰 보는 테스트 없음

## 그다음

momo-call-viewer 통합은 이 브랜치가 끝난 뒤 따로 설계한다.
