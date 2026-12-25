# In-App Inspector Mode Design

- **Date**: 2026-12-25
- **Project**: `BA-MemorialLobby-Player`
- **Status**: Draft (pending user review)

## 1. Goal & Scope

Add an in-app **Inspector Mode** inside the Electron Memorial Lobby player so the user can inspect and toggle both Spine internals (slot layers, bones, mesh wireframes, dim rendering, camera presets, playback speed, animations) and viewer pipeline layers (particles, extra meshes, post-processing, water layer) on any of the 300+ lobbies without reloading assets or opening a second window.

### Non-Goals
- Do not modify pixel-calibrated Spine/shader/lighting rendering math in `renderer/app.js`.
- Do not add a separate Electron `BrowserWindow` or separate HTML entry point (`inspector.html`).
- Do not persist temporary inspector toggle overrides into normal viewer settings (`localStorage`).

---

## 2. Entry Points & Layout

### Entry & Exit
- **HUD Button**: Add an Inspector toggle button (`#btnCtlInspector`) inside `#hudCapsule` in `index.html`.
- **Keyboard Shortcuts**:
  - `F8` or `Ctrl+Shift+D`: toggle Inspector Mode on/off.
  - `Escape`: close Inspector Mode when open (before falling through to other panels).
- **URL / Hash Parameter**: `#inspector=1` (or `?inspector=1`) opens Inspector Mode automatically once the initial lobby finishes loading.

### Workspace Layout (`body.ba-inspector-open`)
When Inspector Mode is active, normal viewer HUD (`#hud`, `#hudBottom`, `#lobbyArrows`, `#hudRestore`, etc.) is hidden and replaced by a dark inspector workspace:
- **Top Bar (`40px` height)**:
  - Left: Lobby switcher `<select>` (populated from the loaded lobby index + display names, allowing instant switching while staying in Inspector Mode) and current lobby key label.
  - Right: `초기화` (Reset all toggles, dim, speed, camera zoom/pan) and `닫기` (Exit Inspector Mode and restore viewer state).
- **Left Viewport (`calc(100vw - 320px)` × `calc(100vh - 40px)`)**:
  - Hosts the existing Pixi `<canvas>` with letterbox overlays hidden.
  - Supports **mouse wheel zoom** (around cursor), **left-drag pan**, and **double-click camera reset**.
  - Normal viewer pointer interactions (eye gaze, headpat/body touch, pinch) are suppressed while Inspector Mode is active.
  - A transparent HTML 2D `<canvas id="inspectorOverlay">` is layered directly over the Pixi canvas (`pointer-events: none`) to render crisp 1px bone skeletons and mesh wireframes unaffected by Pixi post-processing, tone mapping, or the dim-image alpha toggle.
- **Right Sidebar (`320px` width, independently scrollable)**:
  - Dark panel matching the reference screenshot layout, organized into collapsible/compact sections.

---

## 3. Right Sidebar Sections & Behavior

### 3.1 Header & Stats
- Displays the current lobby display name and live counts across active Spine instances:
  `뼈 {boneCount}개 · 슬롯 {slotCount}개` (and counts per Spine instance when `scene` or `bg` skeletons exist alongside the character `spine`).

### 3.2 화면 (Camera Presets)
- **`장면 전체`**: Resets inspector zoom/pan to the default `fitScene()` framing inside the inspector viewport.
- **`캐릭터`**: Frames the bounding box of the primary character `spine` with ~8% padding.
- **`머리 확대`**: Locates head/face/eye bones via `findHeadBone()` in `renderer/inspector-classify.js` and zooms (~2.6×) centered on the head region; falls back to upper-center of the character bounding box if no matching bone exists.
- Shows current zoom percentage badge (e.g. `100%`) alongside wheel zoom (`0.25×`–`8×`) and drag pan.

### 3.3 겹 켜고 끄기 (Slot / Layer Toggles)
- **Automatic Category Buttons**:
  - Every slot across active Spine skeletons (`spine`, `scene`, `bg`) is assigned to one semantic category using slot name, attachment name, attached bone name, and ancestor bone chain:
    1. `얼굴` (face, eye, brow, mouth, cheek, blush, nose, ear, tear, sweat, pupil, lash)
    2. `머리카락` (hair, ahoge, bangs, ponytail, twin, braid, sidehair, backhair)
    3. `몸통` (body, torso, chest, arm, hand, finger, leg, foot, thigh, shoulder, neck, skin)
    4. `의상·장식` (cloth, dress, skirt, shirt, coat, ribbon, tie, collar, sleeve, sock, shoe, hat, glass, acc, bag, weapon, gun, swim, bikini, frill, belt, button, jewel, brooch, glove)
    5. `날개·헤일로` (wing, halo, feather, tail, horn)
    6. `배경·하늘` (bg, sky, cloud, star, moon, sun, mountain, building, window, curtain, wall, room, tree, flower, grass, sea, ocean, horizon)
    7. `바닥·물` (floor, ground, sand, beach, wave, water, ripple, road, chair, desk, table, bed, sofa, prop, cushion)
    8. `빛·효과` (light, glow, flare, bloom, spark, shine, ray, shadow, shade, fx, eff, dust, mist, fog, smoke, bubble, lens, grad, vignette, overlay, additive blend slots)
    9. `기타` (fallback for unmatched slots)
  - Only categories with ≥1 slot in the current lobby are shown as pill toggle buttons (yellow/gold = visible, dark = hidden), plus `전체 켜기` / `전체 끄기` quick actions.
- **Individual Slot Accordion**:
  - Expandable section containing a search filter input and per-slot checkboxes grouped by Spine target (`캐릭터` / `씬` / `배경`).
  - Category toggle buttons reflect partial/all-on/all-off state accurately when individual slots are toggled.
- **Non-Destructive Slot Hiding**:
  - Because Spine `AlphaTimeline` animations overwrite `slot.color.a` every frame, Inspector Mode stores hidden slot keys in a `Set` and enforces `slot.color.a = 0` in a Pixi ticker callback running at `UPDATE_PRIORITY.LOW + 2` (after Spine animation updates and before render), restoring original alpha values whenever a slot is unhidden or Inspector Mode closes.

### 3.4 뼈 보기 (Bone Visualization)
- Toggle buttons: `끄기` (off), `전체 {N}` (all bones), and per-category bone buttons with counts (using the same semantic classifier on bone names + ancestor chain).
- Clicking a category toggles that bone group on/off in the 2D overlay; clicking `끄기` clears all bone groups; clicking `전체` enables all groups.
- **Individual Bone Accordion**:
  - Expandable section with search input and individual bone list; clicking/selecting a bone highlights it in bright cyan with its bone name label on the overlay.
- **Overlay Rendering**:
  - Projects each bone's world coordinates (`bone.worldX`, `bone.worldY`) through the owning Spine's Pixi `worldTransform` matrix to CSS pixels on `#inspectorOverlay`.
  - Draws parent→child bone segments (or bone length tip when no child) with distinct per-category colors and joint dots.

### 3.5 구조 (Structure)
- **`메시 보기`**: Draws `MeshAttachment` triangle wireframes (via `attachment.computeWorldVertices(slot, 0, worldVerticesLength, buf, 0, 2)` and `attachment.triangles`) and `RegionAttachment` 4-corner quads on `#inspectorOverlay` for visible slots.
- **`그림 흐리게`**: Sets the display alpha of active Spine objects (`spine`, `scene`, `bg`) to `0.25` (restoring `1.0` when unchecked or on exit) so bones and wireframes stand out clearly.

### 3.6 뷰어 레이어 (Viewer Pipeline Toggles)
- Toggles for live viewer layers (disabled/dimmed if not present in the current lobby):
  - `캐릭터 Spine` (`spine.visible`)
  - `씬 Spine` (`scene.visible`)
  - `배경 Spine` (`bg.visible`)
  - `파티클` (`particleLayer.visible` + `particleBehind.visible`)
  - `추가 메시` (`extraMeshLayer.visible`)
  - `후처리` (toggles `postWrap` filter / `baPostOn` temporarily without altering saved user settings)
  - `물 효과` (`waterLayer.visible`)

### 3.7 재생 & 모션 (Playback & Animation)
- **`일시정지` / `재생`**: Sets active Spine `state.timeScale` to `0` (paused) or the selected playback speed.
- **배속 드롭다운**: `0.25배`, `0.5배`, `1배`, `1.5배`, `2배`.
- **모션 드롭다운**: Lists all animations from `spine.skeleton.data.animations` (plus `scene`/`bg` if character has none), allowing instant switching via `setAnimation(0, name, true)`.

---

## 4. Architecture & File Boundaries

### New Files (Isolated Inspector Modules)
1. **`renderer/inspector-classify.js`** (Pure ES module, zero DOM/Pixi dependencies):
   - Exports `CATEGORIES`, `classifyBone(boneName, ancestorNames)`, `classifySlot(slotName, boneName, ancestorNames, blendMode)`, `groupBones(bones)`, `groupSlots(slots)`, `findHeadBone(bones)`.
   - Fully unit-testable in Node (`tests/inspector_classify_test.mjs`).
2. **`renderer/inspector-overlay.js`**:
   - Manages `#inspectorOverlay` sizing (DPR-aware) and per-frame 2D canvas drawing of bones, highlighted bone label, and mesh/region wireframes using each Spine object's `worldTransform`.
   - Reuses a single `Float32Array` vertex scratch buffer to avoid per-frame GC allocations.
3. **`renderer/inspector.js`**:
   - Exports `initInspector(bridge)`.
   - Builds the top bar and right sidebar DOM dynamically on init (keeps `index.html` clean and avoids inline scripts/CSP issues).
   - Manages inspector state, camera zoom/pan transform applied via `bridge.setCameraTransform(zoom, panX, panY)`, slot-hiding ticker hook, keyboard shortcuts, and full state restoration on close.
4. **`renderer/inspector.css`**:
   - Scoped under `body.ba-inspector-open` and `.insp-*` classes; matches the dark warm-yellow accent aesthetic from the reference screenshot without affecting normal viewer CSS.

### Minimal Changes to Existing Files
1. **`index.html`**:
   - Link `<link rel="stylesheet" href="./renderer/inspector.css">` in `<head>`.
   - Add `<button id="btnCtlInspector" class="ctl-btn cap-btn" ...>` inside `#hudCapsule`.
   - No inline `<script>` edits (preserves `tests/csp_inline_hash_test.mjs`).
2. **`renderer/app.js`**:
   - Expose a narrow bridge object (`createInspectorBridge()`) providing getters/setters for:
     - `app` (Pixi Application), `getSpines()` (`{ char: spine, scene, bg }`),
     - `getLayers()` (`{ particleFg: particleLayer, particleBg: particleBehind, extraMesh: extraMeshLayer, water: waterLayer }`),
     - `getPostEnabled()` / `setPostEnabled(on)`,
     - `getLobbyInfo()` (`{ key, displayName, list }`), `loadLobby(key)`,
     - `refitScene()` and `setInspectorCamera(zoom, panX, panY)` (applies zoom/pan on a container or post-`fitScene` offset cleanly and restores on exit),
     - `isInspectorOpen()` flag so pointer interaction handlers (gaze/touch/pinch) early-return when Inspector Mode is active.
   - Call `initInspector(bridge)` once on startup and `inspectorApi.onLobbyLoaded()` at the end of `loadLobby()`.
   - Add `hud.inspector` to all language dictionaries in `renderer/app.js` (so `scripts/check_i18n.py` passes).
3. **`tests/inspector_classify_test.mjs`**:
   - Unit tests covering `classifyBone`, `classifySlot`, `groupBones`, `groupSlots`, and `findHeadBone`, registered in `package.json` `test:unit`.

---

## 5. Error Handling & Edge Cases

- **No lobby loaded yet**: Inspector opens gracefully with empty stats (`뼈 0개 · 슬롯 0개`) and populates automatically once `onLobbyLoaded()` fires.
- **Lobby switch while open**: Resets per-lobby slot/bone selections, re-classifies the new lobby's skeletons, and keeps Inspector Mode open.
- **Multiple Spine skeletons (`spine`, `scene`, `bg`)**: Slot/bone keys are namespaced (`char:<name>`, `scene:<name>`, `bg:<name>`) so identically named slots/bones across skeletons never collide.
- **State restoration on close**: Closing Inspector Mode removes the slot-hide ticker, restores original slot alphas (`slot.color.a`), restores Spine display alpha (`1.0`), clears the 2D overlay, restores `timeScale = 1`, restores layer visibility (`particleLayer`, `particleBehind`, `extraMeshLayer`, `waterLayer`, post-processing), resets camera zoom/pan, and calls `fitScene()`.
- **Window resize**: Resizes `#inspectorOverlay` and triggers `fitScene()` using the inspector viewport width (`window.innerWidth - 320`) while open, and full width after closing.

---

## 6. Verification Plan

1. `node tests/inspector_classify_test.mjs` — classifier and head-bone detection unit tests pass.
2. `npm run test:unit` — all existing unit tests (including `csp_inline_hash_test.mjs`, `ui_polish_static_test.mjs`) pass.
3. `npm run lint` — `check_i18n.py` and `check_asset_core_parity.py` pass.
4. `npm run build:renderer` — Vite production build succeeds cleanly with the new modules.
5. Manual/Electron smoke check (single Electron instance): open Inspector Mode via button/`F8`, toggle slot groups & individual slots, toggle bone groups & mesh wireframe & dim image, toggle viewer layers (particles/post/extraMesh), test camera presets & zoom/pan, switch animations & lobbies, close Inspector Mode and verify clean restoration.
