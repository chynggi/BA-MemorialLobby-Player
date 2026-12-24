# 로컬 에셋 변환 설계

작성: 2026-12-24 · 상태: 승인 대기 · 규모: 프로젝트

## 1. 의도

플레이어는 지금 원작자의 서버에서 에셋을 받는다. 그래서 게임이 업데이트되어도 원작자가 새로 배포할 때까지 새 로비를 볼 수 없고, 그 서버가 사라지면 앱도 쓸 수 없다. 이 포크는 Blue-Archive-Asset-Downloader가 받아 둔 JP 원본과 글로벌판의 한국어 음성으로 필요한 데이터를 직접 만든다.

2026-12-24 실측: 클라우드 최신판 `2026.1221.0`에 없는 `CH0358_home`, `CH0359_home`이 로컬 원본에는 있다.

## 2. 목표와 범위

**목표**
- 게임 업데이트를 내려받은 뒤 명령 한 번으로 새 로비까지 볼 수 있다.
- 로비, 음성, BGM, 공용 리소스, 보정 데이터를 모두 로컬 원본에서 만든다.
- 기존 로비의 화면과 상호작용은 지금 수준을 유지한다.
- 로컬 모드에서는 원작자 서버(`ba-assets.*.workers.dev`)를 한 번도 호출하지 않는다.

**이번에 하지 않는 것**
- 모모콜 통합. 이 작업이 끝난 뒤 별도 설계로 진행한다.
- 렌더링 코드 재작성. `renderer/app.js`의 보정된 렌더링 식은 바꾸지 않는다.
- 설치 파일(패키지 앱)과 GitHub Pages판의 로컬화. 대상은 `npm start` 실행이다.
- 게임 원본 다운로드 자동화와 SQLCipher 키 추출.

**이렇게 되면 실패다**
- 일부가 빠졌는데 변환이 성공으로 끝난다.
- 모르는 값을 클라우드에서 몰래 가져와 채운다.
- 게임 에셋이 git에 들어간다.

## 3. 확인된 사실과 제약

| 항목 | 실측 |
|---|---|
| 원본 | `jp\windows\raw`, 1.76.488433. 번들 zip 안에 57,535개 항목 |
| 로비 스파인 | 291그룹(공용 `_mxcommon` 1개 포함), 약 4.2GB |
| 로비 프리팹 | `ui-uilobbyelement-*` 618개 항목. 같은 로비가 여러 패치에 중복될 수 있다 |
| 읽기 가능성 | CH0358의 스파인·타임라인 번들과 프리팹의 MonoBehaviour typetree를 실패 없이 읽음 (UnityPy 1.25.3) |
| 중복 예 | `LobbyCH0327.prefab`이 `UpdatePatch_v0_002`와 `UpdatePatch_v18_000`에 모두 있음. 최신 패치를 골라야 한다 |
| 테이블 | `FlatBufferParser\*.jsonl`을 1.76.488433으로 추출함. 477/477 테이블, 실패 0. `MemoryLobbyExcel` 289행, `VoiceMailExcel` 105행 |
| 새 로비 | CH0358은 이쿠미, CH0359는 마미. 둘 다 이름, BGM 번호, 로비 대사 10줄(한국어·일본어)이 테이블에 있음 |
| 글로벌판 원본 | `gl\android\raw`. `VOC_KR` zip 301개, 암호화 없음. 메모리얼 로비 대사는 zip 272개에 2,613개. CH0358·CH0359 등 JP zip 14개에 대응하는 한국어 zip은 없음 |
| 원작자 도구 | 원작자의 Assets 저장소에 접근할 수 없음. Player에는 일부 추출 스크립트만 있고 경로가 원작자 PC에 고정됨 |

**테이블과 원본의 버전:** 게임이 업데이트되면 `ba-src-dump-n`의 `SC\extract_local.ps1`로 테이블을 먼저 추출한다. 변환기는 테이블을 직접 복호화하지 않는다. 새 로비가 테이블에 없으면 변환은 진행하되, 빠진 이름·자막·BGM을 보고서와 종료 메시지에 표시한다.

## 4. 검토한 방식

| 방식 | 장점 | 단점 |
|---|---|---|
| **A. 미리 변환 (사용자 선택)** | 플레이어가 읽는 형식을 유지해 화면 품질을 지키기 쉽다. 누락을 한 번에 검사할 수 있다 | 로비 데이터만 2GB 이상을 더 쓰고 첫 변환에 시간이 걸린다 |
| B. 열 때 변환 | 디스크를 덜 쓰고 명령이 필요 없다 | 첫 진입이 느리고, 감상 중에 오류를 만나며, 앱이 Python 과정을 관리해야 한다 |
| C. 번들 직접 읽기 | 중간 파일이 없다 | 보정된 렌더링 코드를 크게 다시 써야 한다 |

사용자가 정한 것: 보정 데이터까지 로컬 번들에서 만든다. 미리 변환한다. 그 밖의 세부는 이 문서의 제안이다.

## 5. 사용 흐름

```powershell
python tools/local_assets/build.py                    # 바뀐 로비만 변환
python tools/local_assets/build.py --only CH0358_home # 한 로비만
python tools/local_assets/build.py --force            # 전체 다시 변환
npm start
```

끝나면 이렇게 보여 준다(숫자는 예시).

```text
원본 1.76.488433 · 테이블 289개 로비
로비   변환 2 · 그대로 288 · 실패 0
음성   누락 0
주의   CH0358_home, CH0359_home: 한국어 음성 없음, 일본어로 재생
보고서 assets/local_report.json
```

실패가 하나라도 있으면 종료 코드는 1이다. 테이블이나 한국어 음성에 없어서 빠진 항목은 경고이며 종료 코드는 0이다.

## 6. 구조

```text
raw/bundles, raw/media ─┐
                        ├─ tools/local_assets/build.py ─→ assets/ ─→ 기존 플레이어
FlatBufferParser/*.jsonl┘
```

변환기는 Python 3.12와 UnityPy를 쓴다. 단위는 다음과 같다.

| 단위 | 맡는 일 |
|---|---|
| `sources` | 경로 설정, 번들 색인, 최신 패치 선택, 음성 zip 읽기 |
| `spine` | skel·atlas·이미지, 배경 스켈레톤, 로비 목록 |
| `prefab` | 터치, 말풍선, 변환값, 화면비, 카메라, 파티클, 추가 메시 |
| `timeline` | 오프닝, 활성 구간, 플래시, 소리 시점 |
| `tables` | 이름, 프로필, 자막, 음성 일정, BGM |
| `shared` | 학생 아이콘, UI, 폰트, 로딩, 효과음, 공용 파티클, 오프닝 영상 |
| `build` | 실행 순서, 증분 판정, 병합, 보고서 |

경로는 `tools/local_assets/local.json`(git 제외)의 `raw_dir`, `fb_dir`, `gl_raw_dir`로 지정한다. 앞의 둘은 LobbyViewer와 같은 키 이름이다. `gl_raw_dir`이 없으면 한국어 음성만 빠지고 나머지는 변환한다. 우선순위는 명령행 인자, `local.json` 순서다. 경로가 없거나 `raw_dir\bundles`가 없으면 바로 멈춘다.

LobbyViewer의 패치 정렬, TextAsset 바이트 복원, 음성 zip 암호 계산은 검증된 규칙이다. 별도 저장소이므로 import하지 않고 필요한 함수만 옮긴다.

## 7. 데이터 출처

파일 형식의 기준은 플레이어의 읽기 코드(`loadBootData`와 지연 로딩 부분)다.

| 출력 (`assets/data/`) | 출처 |
|---|---|
| `lobby_index`, `spine_mix`, `spine_page_family`, `lobby_mat_family` | 스파인 번들의 textassets, textures, assets, materials |
| `clip_graph`, `clip_intro_mix`, `lobby_spine_pools` | SpineClip과 프리팹의 클립 풀 |
| `lobby_ikzones`, `lobby_bodytouch` | 프리팹의 SpineDragIK, BoxCollider, UIWidget, Transform |
| `lobby_chat_anchors`, `lobby_balloon_padding`, `lobby_transforms`, `lobby_aspect_scale` | 프리팹의 말풍선, Transform, UIManualScaleByAspect |
| `lobby_camera_config`, `lobby_post_*` | 프리팹의 카메라·Volume, 스파인 번들의 후처리 프로필 |
| `lobby_particles`, `custom_data_curves`, `alignment_roll`, `orbital_offsets`, `mesh_geom`, `lobby_extra_mesh*` | 프리팹의 ParticleSystem, Renderer, Mesh와 참조 재질·이미지 |
| `lobby_timelines`, `activation_windows`, `control_windows`, `lobby_toggles`, `flash_curves`, `lobby_timeline_audio` | 타임라인 번들, AnimationClip, 프리팹의 PlayableDirector |
| `lobby_ambient`, `lobby_soundkeys`, `lobby_sfx_manifest`, `lobby_bgm_mixer` | 프리팹의 오디오 구성, 타임라인, 오디오 번들 |
| `lobby_subtitle`, `lobby_dialog_types`, `char_profiles`, `students_data`, `lobby_display_names`, `lobby_bgm_mapping`, `voice_index`, `lobby_voice_schedule` | JP 테이블과 음성 zip 목록, 스파인 이벤트 |
| `spine_noise`, `lobby_page_queues`, `lobby_light_tier`, `title_voices` | 스파인 재질과 텍스처, 저장소의 빛 분류 도구, 음성 목록 |

**번들에서 바로 읽을 수 없는 값**
- `lobby_render_mode_override`: 원작자가 화면을 보고 정한 값이다. `docs/render_mode_ruling.md`에 확정된 yuuka·koharu=`plain`을 저장소의 작은 설정 파일로 옮긴다. hanako·ch0070=`v2`는 플레이어의 규칙만으로 같은 결과가 된다.
- `lobby_idle_cov`: 원작자가 화면에서 잰 값이다. 정답지에도 6개 로비만 있고 같은 문서에 측정 기록이 있으므로, 그 값을 설정 파일에 근거와 함께 적는다. 나머지 로비는 플레이어의 기존 규칙을 따른다. 기존 로비는 정답지와 최종 합성 방식(`plain`/`v2`)이 같은지 비교한다.
- 카메라의 `MaxScale`·`Weight`와 `LobbyNonomi_multi`·`LobbySerika_multi`의 몸통 터치 영역: 프리팹에 쓸 수 있는 값이 없어 원작자가 직접 정했다. 이 값도 설정 파일에 근거와 함께 적는다.
- 한국어 더빙은 글로벌판 원본(`gl\android\raw\media\Audio\VOC_KR`)에서 가져온다. 글로벌판에 아직 없는 학생은 일본어 음성으로 재생하고 보고서에 남긴다.
- 자막은 공식 JP 테이블의 한국어·일본어만 쓴다. 중국어·영어는 이번 범위에 넣지 않는다.

구현 중 출처를 찾지 못한 필드는 추측하거나 클라우드 값으로 채우지 않는다. 이유와 영향을 보고서에 남기고, 화면에 보이는 차이가 있으면 사용자에게 묻는다.

## 8. 증분 변환과 실패 처리

- 로비마다 사용한 번들 이름(해시 포함), 관련 테이블의 해시, 변환기 버전을 기록하고, 셋 중 하나라도 바뀌면 다시 변환한다.
- 결과를 임시 폴더에 만들고 검사한 뒤 교체한다. 중단되어도 이전 결과가 남는다.
- 로비별 조각을 따로 보관하고 마지막에 `assets/data/`의 통합 파일로 합친다.
- 한 로비가 실패하면 이전 결과를 유지하고 다음 로비로 넘어간다.
- `UpdatePatch`는 버전과 패치 번호를 숫자로 비교해 최신을 고르고, `FullPatch`보다 우선한다. 프리팹은 번들 이름만으로 로비를 알 수 없으므로 컨테이너 경로로 식별하고 색인을 캐시한다.
- 병렬 작업은 최대 4개로 시작하고 메모리를 확인한 뒤 조정한다.
- 변환기가 만들지 않은 파일은 지우지 않는다.

## 9. 플레이어 변경

변환이 끝나면 `assets/.local.json`에 원본 버전과 로비 목록을 쓴다. 이 파일이 있으면 로컬 모드다.

- `check-assets`: 네트워크 없이 로컬 버전과 목록을 돌려준다.
- `ensure-lobby`: 내려받지 않고 파일 존재만 확인한다. 없으면 변환 명령을 안내한다.
- 다운로드·복구 기능을 끈다. 설정의 관리 화면에는 원본 버전, 변환 시각, 경고를 보여 준다.
- 인기 순위와 익명 통계를 숨기고 전송하지 않는다. 둘 다 원작자 서버를 쓴다.
- 음성 언어는 일본어와 한국어를 모두 유지한다. 한국어 음성이 없는 로비는 일본어로 재생한다.
- 테이블에 이름이 없는 로비는 `CH0358`처럼 코드로 표시하고 목록에서 빼지 않는다.

`.local.json`이 없으면 지금의 클라우드 동작을 유지한다. 정보 화면의 외부 링크와 스토어 배지는 에셋과 무관하므로 그대로 둔다.

## 10. 검증

**정답지 비교.** 클라우드의 `meta`(약 3MB)와 `core`(약 80MB) 묶음을 한 번 내려받아 `assets` 밖의 git 제외 폴더에 둔다. 비교에만 쓰고 결과물에 섞지 않는다. 기존 로비의 값을 필드별로 비교해 차이를 `일치`, `게임 업데이트로 설명됨`, `알려진 예외`, `미해결`로 나눈다.

**자동 테스트.** 패치 선택, atlas 해석, 좌표 계산, 증분 판정, 실패 시 이전 결과 보존은 작은 합성 데이터로 검사한다. 플레이어의 로컬 모드는 네트워크 호출이 0회인지 검사한다. 기존 `npm run test:unit`은 변경 전 결과를 기록하고 변경 후와 비교한다.

**실제 화면.** 다음 로비를 열어 표시, 오프닝, 대사·음성, 터치, 파티클, BGM을 확인한다.
- `CH0358`, `CH0359`: 클라우드에 없는 새 로비
- `Hanako`: 원작자가 가장 정밀하게 맞춘 기준 로비
- `Aru`: 별도 배경 스켈레톤
- `Airi0`: 이름 예외
- `Shiroko_multi`: 여러 명 로비

## 11. 진행 순서

1. **CH0358 한 로비를 끝까지.** 앱 시작에 필요한 공용 리소스를 포함해 변환부터 화면 재생까지 연결한다. 이때 7절의 미확정 출처를 정한다.
2. **전체 로비.** 정답지와 비교하며 290개 로비로 넓히고 증분 변환과 보고서를 완성한다.
3. **클라우드 분리.** 로컬 모드의 네트워크 호출을 0회로 만들고 실제 화면을 검증한다.

1단계에서 읽을 수 없는 필수 데이터가 나오면 2단계로 넘어가기 전에 사용자에게 알린다.

## 12. 완료 기준

- 로컬 원본의 290개 로비가 모두 목록에 있고 변환 실패가 0이다.
- 정답지 비교에서 `미해결`이 0이고, `알려진 예외`마다 이유가 있다.
- 원작자 서버를 막은 상태에서 10절의 여섯 로비가 정상 재생된다.
- 원본이 그대로일 때 다시 실행하면 변환되는 로비가 0개다.
- CH0358과 CH0359에 이름, 한국어·일본어 자막, BGM이 나온다.

## 13. 구현자에게 맡기는 것

모듈 안의 함수 구성, 캐시 파일 형식, 진행률 표시, 병렬 처리 방식은 구현자가 정한다. 단, 출력 경로와 플레이어가 읽는 JSON 구조, 5절의 명령과 종료 코드는 지킨다.
