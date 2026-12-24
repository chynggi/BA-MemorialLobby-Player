# 로컬 에셋 변환 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** JP 원본에서 메모리얼 로비 290개를 직접 변환해, 원작자 서버 없이 `npm start`로 재생한다.

**Architecture:** Python 변환기가 번들·미디어·테이블을 읽어 로비별 조각을 만들고, 이를 플레이어가 이미 읽는 `assets/` 형식으로 합친다. 클라우드 `meta`·`core`는 `.reference/`에 두고 정답지로만 쓴다. 플레이어에는 로컬 모드 분기만 추가한다.

**Tech Stack:** Python 3.12, UnityPy 1.25.3, `unittest`; Electron 45, Node 24, 저장소의 기존 `.mjs` 테스트 방식; ffmpeg(PNG→webp, 영상 변환).

**Spec:** `docs/superpowers/specs/2026-12-24-local-assets-design.md`

## Global Constraints

- 원본은 읽기 전용이다: `C:\Utils\Blue-Archive-Asset-Downloader`, `C:\Utils\ba-src-dump-n`, `C:\YostarGames`.
- 로컬 모드에서 `ba-assets.*.workers.dev` 호출은 0회다.
- 모르는 값을 추측하거나 `.reference/` 값으로 채우지 않는다. 예외는 Task 5의 `curated.json`에 이유와 함께 적은 값뿐이다.
- `renderer/app.js`의 렌더링 식은 바꾸지 않는다.
- 게임 에셋, `.reference/`, `tools/local_assets/local.json`은 커밋하지 않는다.
- 변환 병렬 작업은 최대 4개다. 변환기가 만들지 않은 파일은 지우지 않는다.
- 종료 코드: 로비 실패가 있으면 1, 경고만 있으면 0.
- 명령: `python tools/local_assets/build.py [--only KEY[,KEY]] [--force]`.
- 콘솔이 cp949이므로 진입점마다 `sys.stdout.reconfigure(encoding='utf-8')`를 호출한다.
- 주석과 docstring은 한국어로 쓴다. 커밋은 `feat/local-assets` 브랜치에만 하고 push하지 않는다. `git add -A`를 쓰지 않는다.

## Review Focus

1. 변환 도중 Ctrl+C나 전원 차단: 이전 로비 파일과 통합 JSON이 그대로 열려야 한다 → Task 5
2. 다운로드가 덜 된 zip 하나: 해당 로비만 실패하고 나머지는 변환되며 종료 코드가 1이어야 한다 → Task 5
3. `--only` 실행: 다른 로비가 목록에서 사라지면 안 된다 → Task 5
4. 플레이어가 켜져 있어 파일 교체가 막힘(Windows `PermissionError`): 이전 결과를 유지하고 어느 파일인지 알려야 한다 → Task 5
5. 테이블에 아직 없는 새 로비: 코드명으로 목록에 나오고 재생되어야 한다 → Task 6, 8

## File Structure

모두 `tools/local_assets/` 아래에 두며 서로 형제 모듈로 import한다.

| 파일 | 책임 |
|---|---|
| `sources.py` | 설정, 번들 색인, 패치 우선순위, PPtr 해석, 음성 zip |
| `unity.py` | 프리팹 노드 트리, 월드 변환, 컴포넌트 조회 |
| `spine.py` | skel·atlas·이미지, 로비 목록, 재질 분류 |
| `interaction.py` | 터치, 말풍선, 변환값, 화면비 |
| `clips.py` / `timeline.py` | SpineClip / 오프닝·활성 구간·플래시 |
| `post.py` / `particles.py` / `mesh.py` | 후처리 / 파티클 / 추가 메시 |
| `audio.py` | 타임라인 소리, 환경음, SFX |
| `tables.py` | 이름, 프로필, 자막, 일정, BGM, 음성 복사 |
| `shared.py`, `shared_map.json` | UI·폰트·로딩 등 공용 리소스와 원본 이름 대응표 |
| `curated.json` | 번들에서 구할 수 없는 값과 근거 |
| `build.py` | 실행, 증분, 병합, 보고서 |
| `compare.py`, `known_diffs.json` | 정답지 비교와 설명된 차이 |
| `tests/test_*.py` | 단위 테스트 |

플레이어: `local-assets.js`(신규), `main.js`, `preload.js`, `wallpaper.js`, `renderer/app.js`, `index.html`, `assets/ui/ui_i18n.json`, `package.json`.

## 공통 인터페이스

모든 로비 추출 모듈은 다음 함수 하나를 제공한다.

```python
def extract(lobby: Lobby, src: Sources, out: Path) -> Fragment
# Fragment = dict[str, dict]: {"clip_graph.json": {로비키: 값}, ...}
# out: 임시 assets 루트. 이미지·skel 같은 파일은 여기에 쓴다.
```

`_meta`, `lobbies`, `halls` 같은 바깥 구조는 `build.py`의 `LAYOUT` 표만 안다. 로비 키의 대소문자는 정답지 관례를 따른다. `lobby_index`처럼 `Hanako_home`인 파일과 `lobby_particles`처럼 `hanako_home`인 파일이 섞여 있으므로 추출 모듈이 파일별로 맞춘다.

**정답지 테스트.** 추출 Task의 통과 조건은 아래 명령이 `unresolved=0`을 내는 것이다.

```powershell
python tools/local_assets/compare.py <파일명...>
```

차이가 나면 먼저 추출 코드를 의심한다. 원본 번들 값이 달라진 것을 typetree로 확인했을 때만 `known_diffs.json`에 `{file, key, path, reason, evidence}`를 추가한다. `evidence`에는 번들 이름과 path_id를 적는다.

---

### Task 1: 작업 기반과 정답지 비교기

**Files:**
- Create: `tools/local_assets/compare.py`, `tools/local_assets/known_diffs.json`, `tools/local_assets/tests/test_compare.py`
- Modify: `.gitignore`

**Interfaces:**
- Produces: `diff(ref, got, tol=1e-3) -> list[Diff]`, `Diff(path: str, ref, got)`, `classify(file, key, diffs, known) -> dict[str, int]`, 상수 `PLAYER_DATA: tuple[str, ...]`

- [ ] **Step 1:** `git switch -c feat/local-assets`. `.gitignore`에 `.reference/`와 `tools/local_assets/local.json`을 추가한다. 설계와 계획 문서를 함께 커밋한다.
- [ ] **Step 2:** `npm install` 후 `npm run test:unit`을 실행해 결과를 `tests/.out/baseline-unit.txt`에 남긴다. 이 스크립트는 `&&`로 이어져 첫 실패에서 멈추므로, 각 파일을 따로 실행해 통과·실패 목록을 만든다.
- [ ] **Step 3:** 실패하는 테스트를 쓴다.

```python
def test_float_noise_is_equal(self):
    self.assertEqual(diff({"a": 0.1}, {"a": 0.1000004}), [])
def test_missing_and_extra_keys_are_reported(self):
    self.assertEqual([d.path for d in diff({"a": 1}, {"b": 1})], ["/a", "/b"])
def test_only_exact_known_path_is_excused(self):
    known = [{"file": "f.json", "key": "K", "path": "/a", "reason": "r", "evidence": "e"}]
    self.assertEqual(classify("f.json", "K", diff({"a": 1, "c": 1}, {"a": 2, "c": 2}), known),
                     {"known": 1, "unresolved": 1})
def test_new_local_lobby_is_not_a_failure(self):  # 정답지에 없는 CH0358
    self.assertEqual(compare_tables("f.json", {}, {"CH0358_home": 1}, [])["new"], ["CH0358_home"])
def test_player_data_matches_renderer(self):  # renderer/*.js 에서 직접 추출
    self.assertEqual(set(PLAYER_DATA), scan_renderer_data_files())
```

- [ ] **Step 4:** `python -m unittest discover -s tools/local_assets/tests` → import 오류로 FAIL.
- [ ] **Step 5:** `compare.py`를 구현한다. `PLAYER_DATA`는 플레이어가 실제로 읽는 49개 파일이다. 정답지의 감사용 파일(`*_classification`, `*_audit`, `clickfx_typetrees` 등)은 만들지 않는다. CSV는 첫 열을 키로 비교한다. `_meta`는 비교하지 않는다. 출력은 `파일 same= known= unresolved= new= missing=` 한 줄씩이고, `unresolved`나 `missing`이 있으면 종료 코드 1이다.
- [ ] **Step 6:** 테스트 PASS 확인 후 커밋: `feat: 로컬 에셋 정답지 비교기 추가`.

### Task 2: 원본 색인

**Files:** Create: `tools/local_assets/sources.py`, `tests/test_sources.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class BundleRef: zip: str; member: str
@dataclass(frozen=True)
class Lobby: key: str; group: str; prefab: str   # "CH0358_home", "ch0358_home", "LobbyCH0358"
class Sources:
    raw: Path; gl_raw: Path | None; tables: Path; ffmpeg: str
    def lobbies(self) -> list[Lobby]
    def bundles(self, group: str, kind: str) -> list[BundleRef]  # "textassets", "timelines" ...
    def prefab_bundle(self, prefab: str) -> BundleRef
    def load(self, ref: BundleRef)                               # UnityPy 환경
    def resolve(self, ref: BundleRef, sf, pptr: dict) -> tuple[BundleRef, int] | None
    def find_asset(self, type_name: str, name: str) -> tuple[BundleRef, int] | None
    def voice(self, zip_name: str, member: str, lang: str) -> bytes | None   # lang: "jp" | "kr"
def patch_key(zip_name: str) -> tuple
def zip_password(zip_name: str) -> bytes
def load_config(argv, local_json: Path) -> Config
```

- [ ] **Step 1:** 실패하는 테스트를 쓴다.

```python
def test_patch_numbers_compare_numerically(self):
    z = ["FullPatch_501.zip", "UpdatePatch_v0_002.zip", "UpdatePatch_v18_000.zip", "UpdatePatch_v2_010.zip"]
    self.assertEqual(max(z, key=patch_key), "UpdatePatch_v18_000.zip")
    self.assertEqual(min(z, key=patch_key), "FullPatch_501.zip")
def test_missing_bundles_dir_stops(self):
    with self.assertRaisesRegex(SystemExit, "bundles"): load_config(["--raw-dir", self.tmp], self.no_json)
def test_cli_overrides_local_json(self): ...  # raw_dir가 인자 값과 같다
def test_config_without_gl_raw_is_allowed(self): ...  # gl_raw is None
```

실제 원본이 있을 때만 도는 통합 테스트(`@skipUnless`): `len(lobbies()) == 290`; `prefab_bundle("LobbyCH0327").zip == "UpdatePatch_v18_000.zip"`; `voice("JP_Airi.zip", "airi_memoriallobby_0.ogg", "jp")`가 `b"OggS"`로 시작; `voice("KR_CH0358.zip", ..., "kr") is None`.

- [ ] **Step 2:** FAIL 확인.
- [ ] **Step 3:** 구현한다. 패치 정렬, 암호 계산, `surrogateescape` 바이트 복원은 `C:\Utils\ba-src-dump-n\LobbyViewer\extract_assets.py`의 함수를 옮긴다. JP 음성은 암호를 쓰고 KR 음성은 암호가 없다. PPtr 해석은 `externals[m_FileID-1].path`의 마지막 `CAB-*` 이름으로 번들을 찾는다.
- [ ] **Step 4:** 색인을 `assets/.build/index.json`에 캐시한다. zip 이름, 크기, 수정 시각이 같으면 해당 zip을 다시 읽지 않는다. CAB 이름과 프리팹 컨테이너 경로는 이름이 `spinelobbies|uilobbyelement|effectsfreezed|shaders|audio|uis|prologgroup|etceffects|npcs|characters`에 맞는 번들만 읽는다. 전체 번들을 UnityPy로 여는 방식은 4분 안에 끝나지 않았으므로, CAB 이름은 UnityFS 헤더의 블록 정보만 풀어 읽는다.
- [ ] **Step 5:** 테스트 PASS. 캐시가 있는 두 번째 실행이 10초 안에 끝나는지 확인하고 커밋.

### Task 3: 스파인과 로비 목록

**Files:** Create: `tools/local_assets/spine.py`, `tests/test_spine.py`

**Interfaces:**
- Consumes: `Sources`, `Lobby`
- Produces: `extract(...)` → `lobby_index`, `spine_mix`, `spine_page_family`, `lobby_mat_family`, `lobby_page_queues`, `spine_noise`; 파일 `assets/spine/<key>/`, `assets/scene/<key>/`; `read_skel(lobby, src) -> bytes`; `skel_events(data: bytes) -> dict[str, list]`

- [ ] **Step 1:** 실패하는 테스트: atlas 페이지 추출(빈 줄과 CRLF 포함), skel이 둘일 때 atlas와 이름이 같은 것 선택, 재질 분류(`Spine/Skeleton`→`official`, `Spine/Skeleton MX*`→`mx`, `Spine/Blend Modes/Skeleton PMA Multiply`→`multiply`), `_StraightAlphaInput=1`→`straight`.
- [ ] **Step 2:** FAIL 확인 후 구현한다. TextAsset 읽기는 `scripts/install_lobby_spine.py`의 `text_bytes`, 배경 atlas 병합은 `scripts/copy_assets.py`의 `_split_atlas`~`merge` 로직을 재사용한다. 이벤트 읽기는 `scripts/spine_ref/skel_parser.py`를 쓴다. 이미지 이름의 대소문자는 atlas를 따른다. `lobby_index`의 `skel`은 원본 하위 폴더를 유지한다(`Aru_home/Aru_home.skel`, `./Hanako_home.skel`). `Airi0_home`은 `Airi_home` 스켈레톤을 자기 폴더에 복사한다. 렌더 큐는 재질의 `m_CustomRenderQueue`이며 -1을 유지한다.
- [ ] **Step 3:** 여섯 로비(`CH0358_home, CH0359_home, Hanako_home, Aru_home, Airi0_home, LobbyShiroko_multi`)를 추출한다. 단위 테스트 PASS, 정답지 비교 6개 파일 `unresolved=0`.
- [ ] **Step 4:** 커밋.

### Task 4: 프리팹 읽기와 상호작용

**Files:** Create: `tools/local_assets/unity.py`, `tools/local_assets/interaction.py`, `tests/test_unity.py`, `tests/test_interaction.py`

**Interfaces:**
- Produces:

```python
@dataclass
class Node: path_id: int; name: str; parent: "Node | None"; pos; rot; scale; active: bool; children: list
class Prefab:
    ref: BundleRef; root: Node
    def components(self, cls: str) -> list[Component]   # Component(path_id, node, tree)
    def world(self, node: Node) -> Matrix               # 프리팹 루트까지의 TRS 합성
    def find(self, name: str) -> list[Node]
def load_prefab(lobby: Lobby, src: Sources) -> Prefab
```

- `interaction.extract` → `lobby_ikzones`, `lobby_bodytouch`, `lobby_chat_anchors`, `lobby_balloon_padding`, `lobby_transforms`, `lobby_aspect_scale`

- [ ] **Step 1:** `test_unity.py`: 부모 이동 (10,0,0)·크기 2·Z축 90° 회전에서 자식 (1,0,0)의 월드 좌표가 (10,2,0); 비활성 조상 판정; 부모가 32단계를 넘어도 끝까지 합성.
- [ ] **Step 2:** `test_interaction.py`: BoxCollider 중심·크기 변환, 영역 이름 대응(`EyeIK`→`eye`, `HairPatIK`→`hairpat`, `Pinch_L`→`pinch`, `HandFollowIK`→`hand`), 여백은 절댓값 저장.
- [ ] **Step 3:** FAIL 확인 후 구현한다. MonoBehaviour 클래스 이름은 `m_Script`가 가리키는 MonoScript의 `m_ClassName`이다. 좌표와 이름 규칙은 `scripts/extract_ikzones.py`, `scripts/extract_bodytouch.py`, `scripts/extract_lobby_transforms.py`를 따른다. `clip`과 `end`는 `IngClip`·`EndClip` PPtr이 가리키는 SpineClip 이름이고, 비어 있으면 `null`이다. 말풍선 필드는 `{prefab, skY, skScale, tx, ty, flip, thinkOffsetX, thinkOffsetY}`다.
- [ ] **Step 4:** 여섯 로비로 비교 6개 파일 `unresolved=0`. `LobbyNonomi_multi`, `LobbySerika_multi`의 `synthesized` 터치 영역은 Task 5의 `curated.json`이 담당한다. 커밋.

### Task 5: 변환 실행기

**Files:** Create: `tools/local_assets/build.py`, `tools/local_assets/curated.json`, `tests/test_build.py`

**Interfaces:**
- Consumes: 모듈별 `extract`
- Produces: `run(cfg, lobbies, extractors, jobs=4) -> Report`, `merge(fragments: dict[str, Fragment]) -> dict[str, object]`, `replace_tree(tmp: Path, dst: Path)`, `CONVERTER_VERSION: int`; `assets/.build/fragments/<key>.json`, `assets/.build/state.json`, `assets/local_report.json`, `assets/.local.json`

`.local.json` 형식(Task 8이 읽는다):

```json
{"schema": 1, "rawVersion": "1.76.488433", "convertedAt": "2026-12-24T12:00:00+09:00",
 "lobbies": ["CH0358_home"], "warnings": [{"lobby": "CH0358_home", "code": "kr_voice_missing"}]}
```

- [ ] **Step 1:** 가짜 추출기로 실패하는 테스트를 쓴다.

```python
def test_second_run_converts_nothing(self): ...           # converted == [], 추출기 호출 0회
def test_new_bundle_name_reconverts_only_that_lobby(self): ...
def test_converter_version_change_reconverts_all(self): ...
def test_failed_lobby_keeps_previous_output(self): ...    # 이전 바이트와 동일, report.failed == ["B"]
def test_corrupt_zip_fails_one_lobby_only(self): ...      # A 성공, B 실패, exit_code == 1
def test_only_keeps_other_lobbies_in_index(self): ...     # --only A 뒤에도 index에 A, B
def test_interrupt_leaves_old_files_readable(self): ...   # 교체 직전 KeyboardInterrupt
def test_locked_file_reports_path_and_keeps_old(self): ...# os.replace가 PermissionError
def test_warning_only_exits_zero(self): ...
def test_foreign_file_is_not_deleted(self): ...
```

- [ ] **Step 2:** FAIL 확인 후 구현한다. 상태 키는 `sha256(사용한 번들 멤버 이름 + 사용한 테이블 파일 해시 + CONVERTER_VERSION)`이다. JSON은 임시 파일에 쓰고 다시 파싱한 뒤 `os.replace`한다. 폴더 교체는 `dst`→`dst.old`, `tmp`→`dst`, `dst.old` 삭제 순서이고, 시작할 때 남은 `.old`를 복구한다. 병렬 처리는 `ProcessPoolExecutor(max_workers=4)`다.
- [ ] **Step 3:** `curated.json`을 만든다. 항목마다 `source`를 적는다.
  - `lobby_render_mode_override`: `yuuka_home`, `koharu_home` = `plain` (`docs/render_mode_ruling.md`). 같은 문서의 hanako·ch0070=`v2`는 아래 규칙만으로 `v2`가 되므로 넣지 않는다.
  - `lobby_idle_cov`: 정답지의 6개 값 (CH0070 1.0, CH0230 2.32, CH0284 0.89, Hanako 1.59, Koharu 0.16, Yuuka 0.14). 근거는 같은 문서의 측정 기록이다.
  - `lobby_camera_config`: 원작자가 정한 `MaxScale` 4.0, `Weight` 0.5와 나머지 전역 필드.
  - `lobby_bodytouch`: 프리팹에 10×10 자리표시만 있는 `LobbyNonomi_multi`, `LobbySerika_multi`의 `synthesized` 영역.
- [ ] **Step 4:** 테스트 PASS. `build.py --only CH0358_home`을 두 번 실행해 두 번째에 `변환 0 · 그대로 1`이 나오는지 확인하고 커밋.

### Task 6: 테이블, 자막, 음성, BGM

**Files:** Create: `tools/local_assets/tables.py`, `tests/test_tables.py`

**Interfaces:**
- Consumes: `Sources.voice`, `spine.skel_events`
- Produces: `extract(...)` → `lobby_subtitle`, `lobby_dialog_types`, `char_profiles`, `students_data.csv`, `lobby_display_names`, `lobby_bgm_mapping.csv`, `voice_index`, `lobby_voice_schedule`, `title_voices`; 파일 `assets/voice/{JP,KR}_*/`, `assets/voice_title/`, `assets/bgm/`; 경고 코드 `table_row_missing`, `kr_voice_missing`, `bgm_missing`

- [ ] **Step 1:** 실패하는 테스트를 쓴다.

```python
def test_character_dialog_becomes_kr_jp_subtitle(self): ...  # 키는 음성 파일명 소문자, {"jp", "kr"}
def test_dialog_type_names(self): ...                        # 0→"Talk", 1→"Think", 2→"UITalk"
def test_lobby_without_table_row_warns_and_continues(self):  # 표시 이름 "CH0999", table_row_missing
def test_missing_kr_zip_warns_and_jp_is_written(self): ...   # kr_voice_missing
```

- [ ] **Step 2:** FAIL 확인 후 구현한다. 연결은 `MemoryLobbyExcel.PrefabName`→`CharacterId`→`CharacterExcel.LocalizeEtcId`→`LocalizeEtcExcel`이고, BGM은 `Bgmid`→`BGMExcel`이다. 로비 대사는 `CharacterDialogExcel.DialogCategory == 8`이다. 음성은 로비에 쓰이는 `*memoriallobby*`와 `*_Title`만 복사한다. 글로벌판 음성은 `gl_raw/media/Audio/VOC_KR`에서 읽는다.
- [ ] **Step 3:** 비교. 정답지의 `en`, `tw`, `cn` 필드와 GL 전용 로비는 설계에서 제외했으므로 `compare.py`에 언어 제외 규칙(`IGNORED_LANGS = {"en", "tw", "cn"}`)으로 넣는다. 9개 파일 `unresolved=0`.
- [ ] **Step 4:** CH0358의 이름이 `이쿠미`/`イクミ`, 자막 10줄, BGM 268번 파일이 나오는지 통합 테스트로 고정하고 커밋.

### Task 7: 공용 리소스

**Files:** Create: `tools/local_assets/shared.py`, `tools/local_assets/shared_map.json`, `tests/test_shared.py`

**Interfaces:**
- Produces: `extract_shared(src, out) -> list[Warning]`; `assets/{ui,fonts,loading,intro,students,clickfx,spine_noise}/`, `assets/students/icon_index.json`

- [ ] **Step 1:** 대응표를 만드는 `python shared.py --discover`를 구현한다. `.reference/core`의 파일마다 원본 Texture2D/Sprite/AudioClip/Font를 이름으로 찾고, 이미지는 RGBA 픽셀, 폰트는 바이트, 소리는 길이로 확인한다. 결과는 `{출력 경로: {type, name, bundle_prefix, rect?, resize?}}`다. 번들 해시는 업데이트마다 바뀌므로 넣지 않는다.
- [ ] **Step 2:** 실패하는 테스트: 대응표의 모든 출력이 생성됨; 원본이 없는 항목은 실패가 아니라 `shared_missing` 경고; 해시가 다른 새 번들에서도 `bundle_prefix`와 이름으로 찾음.
- [ ] **Step 3:** 구현한다. 아이콘은 `scripts/copy_assets.py`의 `extract_portraits` 규칙과 120×120 webp를 따른다. 오프닝은 `raw/media/GameData/Video`에서 `title_h264.mp4`(H.264)와 `pv-a.ogg`를 만든다.
- [ ] **Step 4:** `.reference/core`와 비교한다. 폴더별 누락 0. 원본을 못 찾은 파일이 있으면 목록을 사용자에게 보이고 처리 방법을 묻는다. 커밋.

### Task 8: 플레이어 로컬 모드

**Files:**
- Create: `local-assets.js`, `tests/local_assets_mode_test.mjs`, `tests/local_mode_probe_main.js`
- Modify: `main.js`(`check-assets`, `ensure-lobby`, `download-assets`, `assets-repair`, `assets-manage-list`, 창 생성), `preload.js`, `wallpaper.js`(창 생성), `renderer/app.js`(`ensureLobbyAssets`, 순위·통계, 설정 화면), `index.html`, `assets/ui/ui_i18n.json`, `package.json`(`build.files`, `test:unit`)

**Interfaces:**
- Consumes: `assets/.local.json`
- Produces (CommonJS): `readLocal(assetsDir) -> object | null`, `localAssetInfo(local) -> object`, `lobbyReady(assetsDir, lobby) -> boolean`; `window.ba.localMode: boolean`

- [ ] **Step 1:** 실패하는 테스트를 쓴다.

```js
readLocal(빈 폴더) === null
readLocal(깨진 JSON) === null            // 클라우드 동작으로 돌아가고 경고 로그
localAssetInfo(local) // needsDownload:false, needsBootDownload:false, needsDownloadPacks:[], bootPacks:[],
                      // packages:null, lobbies:null, remoteVersion:null, local:true, localVersion:"1.76.488433"
lobbyReady(dir, 'CH0358_home') === true   // lobby_index의 skel, atlas, png가 모두 있을 때
lobbyReady(dir, '../x') === false
```

- [ ] **Step 2:** FAIL 확인 후 구현한다. 로컬 모드 여부는 렌더러의 타이머가 돌기 전에 필요하므로, 창의 `webPreferences.additionalArguments`에 `--ba-local`을 넣고 `preload.js`가 `process.argv`로 읽는다. 메인 창과 `wallpaper.js:122` 창 모두에 넣는다.
- [ ] **Step 3:** 메인 처리기: 로컬 모드에서 `check-assets`는 `localAssetInfo`, `ensure-lobby`는 `lobbyReady` 결과, `download-assets`와 `assets-repair`는 `{ok:false, error:'local_mode'}`를 네트워크 없이 돌려준다.
- [ ] **Step 4:** 렌더러: `statsFetchTop`과 통계 전송 함수의 첫 줄에서 `window.ba?.localMode`이면 끝낸다. 순위 버튼, 순위 탭, 통계 설정, 첫 실행 통계 안내를 숨긴다. 로비 파일이 없으면 `local.missing`("변환된 파일이 없습니다. build.py를 실행하세요.")을 표시한다. 관리 화면에는 원본 버전, 변환 시각, 경고 수를 보여 준다. 문구는 `ui_i18n.json`의 다섯 언어에 모두 넣는다. 음성 언어 선택은 유지하고, 기존 KR→JP 대체 재생(`dataset.jpFallback`)을 그대로 쓴다.
- [ ] **Step 5:** `local_mode_probe_main.js`: `app_boot_probe_main.js` 방식으로 실제 `main.js`를 연다. `main.js`를 불러오기 전에 `https.get`과 `https.request`를 기록용으로 감싸고, `session.webRequest`로 렌더러 요청도 기록한다. 60초 동안 `workers.dev` 요청이 1회라도 있으면 실패한다.
- [ ] **Step 6:** `node tests/local_assets_mode_test.mjs`, `npm run lint:i18n`, `node tests/package_files_test.mjs` PASS. `.local.json`이 없을 때의 기존 테스트 결과가 baseline과 같은지 확인하고 커밋.

### Task 9: CH0358 첫 재생 확인

**Files:** Modify: 앞 Task에서 드러난 문제의 해당 파일

- [ ] **Step 1:** `python tools/local_assets/build.py --only CH0358_home,Hanako_home` → 실패 0.
- [ ] **Step 2:** `HASH=#lobby=CH0358_home`으로 `npm start`를 실행한다. 캐릭터 표시, 이름 `이쿠미`, 대사 음성과 한국어·일본어 자막, 머리 쓰다듬기, 시선, BGM을 확인하고 스크린샷을 남긴다. 파티클과 오프닝 연출은 아직 없어도 된다. 이 단계에서 콘솔 오류는 아직 만들지 않은 데이터의 404만 허용한다.
- [ ] **Step 3:** `Hanako_home`도 같은 항목을 확인한다.
- [ ] **Step 4:** 스크린샷과 결과를 사용자에게 보인다. 읽을 수 없는 필수 데이터가 있으면 여기서 멈추고 묻는다. 수정이 있으면 커밋.

### Task 10: 동작 클립과 오프닝

**Files:** Create: `tools/local_assets/clips.py`, `tools/local_assets/timeline.py`, `tests/test_clips.py`, `tests/test_timeline.py`

**Interfaces:**
- Produces: `clips.extract` → `clip_graph`, `clip_intro_mix`, `lobby_spine_pools`, `lobby_soundkeys`; `timeline.extract` → `lobby_timelines`, `activation_windows`, `control_windows`, `lobby_toggles`, `flash_curves`; `streamed_curves(clip) -> list[Curve]`; `intro_end(lobby) -> float`

- [ ] **Step 1:** 실패하는 테스트: `NextClip`·`Sync` PPtr이 클립 이름으로 바뀜; streamed 곡선 `[t,a,b,c,d]` 디코딩; 바인딩 경로 해시가 `crc32(utf8 경로)`와 일치; 활성 구간의 끝이 없으면 `1e9`; `EnableObject`/`DisableObject` 이벤트의 `Int`가 `toggleObjects` 색인.
- [ ] **Step 2:** FAIL 확인 후 구현한다. 플래시 바인딩은 `m_Color.a`→`sprite`, C 볼륨 `m_Weight`→`exposure`, D 볼륨 `m_Weight`→`dof`다. 병합 규칙은 `docs/memory/ba-workorder*`, `ba-flash-dof-stage23-refs.md`와 정답지의 `control_windows_classification.json`을 근거로 한다.
- [ ] **Step 3:** 여섯 로비로 비교 9개 파일 `unresolved=0`, 커밋.

### Task 11: 후처리와 빛 분류

**Files:** Create: `tools/local_assets/post.py`, `tests/test_post.py`; Modify: `scripts/light_score.py`(원작자 PC 고정 경로를 인자로 변경)

**Interfaces:**
- Consumes: `timeline.extract`의 플래시 곡선
- Produces: `extract` → `lobby_post_config`, `lobby_post_components`, `lobby_post_slots`, `lobby_light_tier`; `render_mode(key, tiers, post, overrides, cov) -> "plain" | "v2"`

- [ ] **Step 1:** 실패하는 테스트: `e == 2**postExposure`(5.5 → 45.25483399593904); `ch == intensity*0.05`(0.12 → 0.006); `p == [distance, cropToFit]`; `c == 1+contrast/100`(68.1 → 1.681); `render_mode`는 `app.js:9797-9811`과 같은 순서(직접 지정 → T3 → `g`/`gm` → cov<0.8 → `v2`).
- [ ] **Step 2:** FAIL 확인 후 구현한다. LGG는 `scripts/fix_post_config_from_ppv.py`의 `prepare_lgg`를 옮긴다. 빛 분류는 `scripts/light_census.mjs`와 `light_score.py`를 쓴다: 단일 additive 슬롯의 화면 비율이 80% 이상 T1, 10~80% T2, 그 밖은 T3.
- [ ] **Step 3:** 비교 4개 파일 `unresolved=0`. 정답지의 288개 로비에서 `render_mode` 결과가 모두 같은지 검사하고 커밋.

### Task 12: 파티클

**Files:** Create: `tools/local_assets/particles.py`, `tests/test_particles.py`

**Interfaces:**
- Consumes: `Prefab`, `timeline.intro_end`, `Sources.resolve`
- Produces: `extract` → `lobby_particles`, `custom_data_curves`, `alignment_roll`, `orbital_offsets`; 파일 `assets/particles/common/<재질 이름>.png`

- [ ] **Step 1:** 실패하는 테스트: MinMaxCurve 네 상태의 변환; 앵커 배율 A=115일 때 `pxu == 0.8696`; 축 불변식 `|vAxes[i]| ≈ axLen[i]`의 평면 성분; `m_Enabled=0` 렌더러는 `psrEnabled: false`; 비유한 값(`Infinity`)을 JSON에 쓰지 않음; path_id는 문자열.
- [ ] **Step 2:** FAIL 확인 후 구현한다. 좌표는 노드와 앵커를 각각 프리팹 루트까지 합성하고 `100/A`를 곱한 뒤 앵커 회전의 역으로 돌린다. 규칙은 `docs/memory/ba-fx-rebuild-ruling.md` 3·4회차, `docs/particles-audit-2026-10-26.md`, `docs/particle-fidelity-round8.md`에 있다. 텍스처는 재질의 `_Texture`에서 찾는다.
- [ ] **Step 3:** 전체 로비의 파티클만 추출해 비교 4개 파일 `unresolved=0`. 텍스처 365개의 이름과 크기를 `.reference/core`와 비교한다.
- [ ] **Step 4:** 저장소의 `particle_fields_full_coverage_test.mjs`, `golden_uv_vectors_test.mjs`, `custom_data_test.mjs` PASS 후 커밋.

### Task 13: 추가 메시

**Files:** Create: `tools/local_assets/mesh.py`, `tests/test_mesh.py`

**Interfaces:** Produces: `extract` → `mesh_geom`, `lobby_extra_mesh`, `lobby_extra_mesh_geom`, `lobby_extra_mesh_mats`

- [ ] **Step 1:** 실패하는 테스트: 정점·UV·인덱스 읽기, 내장 Quad(path_id 10210) 처리, 잘못된 정점 제거.
- [ ] **Step 2:** `scripts/extract_extra_mesh_geom.py`의 `read_positions`, `read_uv0`, `read_indices`, `filter_bad_vertices`를 재사용해 구현한다.
- [ ] **Step 3:** 전체 로비로 비교 4개 파일 `unresolved=0`, `node tests/extra_mesh_test.mjs` PASS, 커밋.

### Task 14: 소리 연출

**Files:** Create: `tools/local_assets/audio.py`, `tests/test_audio.py`

**Interfaces:** Produces: `extract` → `lobby_timeline_audio`, `lobby_ambient`, `lobby_sfx_manifest`, `lobby_bgm_mixer`; 파일 `assets/sfx/<클립>.ogg`

- [ ] **Step 1:** 실패하는 테스트: cue 필드(`start`, `clipIn`, `pitch`, `volume`, `delay`) 변환; 같은 클립을 여러 로비가 써도 파일은 하나; 찾지 못한 클립은 `resolved: false`와 경고.
- [ ] **Step 2:** 구현한다. AudioClip은 UnityPy `samples`로 풀고 ffmpeg로 ogg를 만든다. `Audio` 0은 SFX, 1은 Voice다.
- [ ] **Step 3:** 전체 로비로 비교 4개 파일 `unresolved=0`. SFX 565개의 이름과 길이(±0.01초)를 비교하고 커밋.

### Task 15: 전체 변환과 최종 확인

**Files:** Modify: `README.md`, `AGENTS.md`(로컬 변환 절), 필요하면 `known_diffs.json`

- [ ] **Step 1:** 빈 디스크 공간이 10GB 이상인지 확인한 뒤 `python tools/local_assets/build.py`를 백그라운드로 실행한다. 최대 메모리를 기록한다. 기대: 로비 290, 실패 0.
- [ ] **Step 2:** 다시 실행한다. 기대: `변환 0 · 그대로 290`.
- [ ] **Step 3:** `python tools/local_assets/compare.py --all` → 49개 파일 모두 `unresolved=0 missing=0`. `known_diffs.json`의 이유를 사람이 읽을 수 있는 표로 요약한다.
- [ ] **Step 4:** Python 테스트, 새 Node 테스트, `npm run lint:i18n`을 실행한다. `npm run test:unit`의 각 파일 결과를 baseline과 비교한다. 데이터가 없어 건너뛰던 테스트가 새로 실패하면 원인을 확인한다.
- [ ] **Step 5:** `local_mode_probe_main.js` → `workers.dev` 요청 0회.
- [ ] **Step 6:** `CH0358, CH0359, Hanako, Aru, Airi0, LobbyShiroko_multi`를 실제로 연다. 표시, 오프닝, 대사·음성(KR/JP 전환), 터치, 파티클, BGM을 로비마다 표로 기록하고 스크린샷을 남긴다. CH0358·CH0359에서 KR을 고르면 일본어 음성이 나와야 한다.
- [ ] **Step 7:** README와 AGENTS.md에 업데이트 순서를 적는다: 다운로더 실행 → `ba-src-dump-n\SC\extract_local.ps1` → `build.py` → `npm start`. `local.json` 예시와 `.reference/`의 용도도 적는다. 커밋.
