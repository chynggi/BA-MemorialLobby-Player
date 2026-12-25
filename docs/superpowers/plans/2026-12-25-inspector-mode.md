# In-App Inspector Mode Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an in-app Spine & Viewer Inspector Mode inside the Electron Memorial Lobby player (`F8` / `Ctrl+Shift+D` / HUD button / `#inspector=1`) that lets users toggle Spine slot layers, bone overlays, mesh wireframes, dim rendering, camera presets/zoom/pan, playback speed/animations, and viewer pipeline layers (particles, extra meshes, post-processing, water) without reloading assets or opening a second window.

**Architecture:** Isolate inspector logic into four new files under `renderer/` (`inspector-classify.js`, `inspector-overlay.js`, `inspector.js`, `inspector.css`) and connect them to `renderer/app.js` through a narrow bridge object (`createInspectorBridge()`). Bone and mesh wireframes render onto a transparent 2D `<canvas id="inspectorOverlay">` layered over the Pixi canvas so they stay crisp and unaffected by post-processing or image dimming.

**Tech Stack:** Electron 45, Vite 8, PixiJS v8 (`pixi.js`), `@esotericsoftware/spine-pixi-v8` / `spine-core`, Node built-in test assertions (`node:assert/strict`).

## Global Constraints

- Do NOT modify pixel-calibrated Spine/shader/lighting rendering math in `renderer/app.js`.
- Do NOT add inline `<script>` tags to `index.html` (preserves `tests/csp_inline_hash_test.mjs`).
- Do NOT persist temporary inspector overrides into `localStorage`.
- All new UI labels in `#hudCapsule` must be localized in `CTL_I18N` so `npm run lint` (`check_i18n.py`) passes.
- Machine has 16 GiB RAM: run at most one Electron instance at a time for any smoke check.
- Stage only files modified by this plan when committing (`git add <specific files>`, never `git add -A`).

---

### Task 1: Pure Classifier & Head-Bone Detection

**Files:**
- Create: `renderer/inspector-classify.js`
- Create: `tests/inspector_classify_test.mjs`
- Modify: `package.json` (append `&& node tests/inspector_classify_test.mjs` to `scripts["test:unit"]`)

**Interfaces:**
- Produces in `renderer/inspector-classify.js`:
  - `export const CATEGORIES`: ordered array of `{ id, label, color }` (`face`, `hair`, `body`, `outfit`, `wing`, `bg`, `ground`, `fx`, `other`)
  - `export function classifyBone(boneName, ancestorNames = [])`: returns category `id` string
  - `export function classifySlot(slotName, boneName = '', ancestorNames = [], blendMode = 0)`: returns category `id` string
  - `export function groupBones(boneItems)`: `boneItems` = `Array<{ key, name, ancestorNames, spineTag, bone }>`, returns `Map<categoryId, boneItem[]>` (only categories with ≥1 item, ordered by `CATEGORIES`)
  - `export function groupSlots(slotItems)`: `slotItems` = `Array<{ key, name, boneName, ancestorNames, blendMode, spineTag, slot }>`, returns `Map<categoryId, slotItem[]>` (only categories with ≥1 item, ordered by `CATEGORIES`)
  - `export function findHeadBone(bones)`: `bones` = `Array<{ data: { name: string }, worldX: number, worldY: number }>`, returns best matching head/face bone or `null`

- [ ] **Step 1: Write the failing unit test `tests/inspector_classify_test.mjs`**

```js
import assert from 'node:assert/strict';
import {
  CATEGORIES,
  classifyBone,
  classifySlot,
  groupBones,
  groupSlots,
  findHeadBone,
} from '../renderer/inspector-classify.js';

// 1. CATEGORIES has expected IDs and colors
assert.ok(Array.isArray(CATEGORIES) && CATEGORIES.length === 9);
assert.equal(CATEGORIES[0].id, 'face');
assert.equal(CATEGORIES[CATEGORIES.length - 1].id, 'other');

// 2. Bone classification by direct name and ancestor fallback
assert.equal(classifyBone('Eye_L', ['Head', 'Neck', 'Body']), 'face');
assert.equal(classifyBone('Hair_Back_03', ['Head', 'Neck']), 'hair');
assert.equal(classifyBone('Wing_R_2', ['Body']), 'wing');
assert.equal(classifyBone('Halo_Root', ['Head']), 'wing');
assert.equal(classifyBone('Ribbon_01', ['Chest', 'Body']), 'outfit');
assert.equal(classifyBone('BG_Sky_Cloud', ['root']), 'bg');
assert.equal(classifyBone('Wave_02', ['BG']), 'ground');
assert.equal(classifyBone('Light_Flare_1', ['root']), 'fx');
assert.equal(classifyBone('bone_07', ['Hair_Front', 'Head']), 'hair');
assert.equal(classifyBone('mystery_node', ['root']), 'other');

// 3. Slot classification (direct name, additive blend fallback, bone fallback)
assert.equal(classifySlot('Mouth_Smile', 'Head', ['Neck'], 0), 'face');
assert.equal(classifySlot('Skirt_Frill', 'Hip', ['Body'], 0), 'outfit');
assert.equal(classifySlot('unknown_glow_01', 'root', [], 1), 'fx'); // blendMode 1 = Additive
assert.equal(classifySlot('part_12', 'Hair_Side_L', ['Head'], 0), 'hair');
assert.equal(classifySlot('unmatched_99', 'root', [], 0), 'other');

// 4. Grouping preserves CATEGORIES order and omits empty groups
const groupedB = groupBones([
  { key: 'char:root', name: 'root', ancestorNames: [], spineTag: 'char' },
  { key: 'char:Hair_1', name: 'Hair_1', ancestorNames: ['Head'], spineTag: 'char' },
  { key: 'char:Eye_R', name: 'Eye_R', ancestorNames: ['Head'], spineTag: 'char' },
]);
assert.deepEqual([...groupedB.keys()], ['face', 'hair', 'other']);
assert.equal(groupedB.get('face').length, 1);

const groupedS = groupSlots([
  { key: 'char:s1', name: 'Wing_L', boneName: 'Body', ancestorNames: [], blendMode: 0, spineTag: 'char' },
  { key: 'bg:s2', name: 'Sky_Grad', boneName: 'root', ancestorNames: [], blendMode: 0, spineTag: 'bg' },
]);
assert.deepEqual([...groupedS.keys()], ['wing', 'bg']);

// 5. findHeadBone prefers exact Head/Face bones over child eye/hair bones
const bones = [
  { data: { name: 'root' }, worldX: 0, worldY: 0 },
  { data: { name: 'Eye_L' }, worldX: 10, worldY: 500 },
  { data: { name: 'Head' }, worldX: 0, worldY: 480 },
  { data: { name: 'Hair_Back' }, worldX: 0, worldY: 460 },
];
assert.equal(findHeadBone(bones)?.data.name, 'Head');
assert.equal(findHeadBone([{ data: { name: 'root' } }]), null);

console.log('inspector_classify_test: PASS');
```

- [ ] **Step 2: Run test to verify it fails**

Run: `node tests/inspector_classify_test.mjs`
Expected: FAIL (`ERR_MODULE_NOT_FOUND` for `../renderer/inspector-classify.js`)

- [ ] **Step 3: Implement `renderer/inspector-classify.js`**

```js
// Pure semantic classifier for Spine bones and slots across all Memorial Lobbies.
// Zero DOM / Pixi dependencies so it can be unit-tested directly in Node.

export const CATEGORIES = [
  { id: 'face',   label: '얼굴',       color: '#ff8fb1' },
  { id: 'hair',   label: '머리카락',   color: '#c792ea' },
  { id: 'body',   label: '몸통',       color: '#ffd166' },
  { id: 'outfit', label: '의상·장식',  color: '#64dfdf' },
  { id: 'wing',   label: '날개·헤일로', color: '#a8dadc' },
  { id: 'bg',     label: '배경·하늘',  color: '#72a8ff' },
  { id: 'ground', label: '바닥·물',    color: '#6ee7b7' },
  { id: 'fx',     label: '빛·효과',    color: '#fde047' },
  { id: 'other',  label: '기타',       color: '#9ca3af' },
];

// Ordered rules: more specific semantic categories checked before broad ones (e.g. body/bg).
const RULES = [
  {
    id: 'fx',
    re: /(?:^|[^a-z])(light|glow|flare|bloom|spark|shine|ray|shadow|shade|fx|eff|effect|dust|mist|fog|smoke|bubble|lens|grad|gradient|vignette|overlay|glitter|kirakira|aura|rim|highlight|particle|petal|snow|rain|sunbeam|godray)(?:$|[^a-z])/i,
  },
  {
    id: 'wing',
    re: /(?:^|[^a-z])(wing|halo|feather|tail|horn|angel|demon)(?:$|[^a-z])/i,
  },
  {
    id: 'hair',
    re: /(?:^|[^a-z])(hair|ahoge|bangs|ponytail|twin|braid|sidehair|backhair|fronthair|forehair|bun|curl|strand|lock|mane)(?:$|[^a-z])/i,
  },
  {
    id: 'face',
    re: /(?:^|[^a-z])(face|eye|brow|eyebrow|eyelash|lash|mouth|lip|cheek|blush|nose|ear|tear|sweat|pupil|iris|eyeball|eyelid|head|chin|jaw|expression|smile|wink|blink)(?:$|[^a-z])/i,
  },
  {
    id: 'outfit',
    re: /(?:^|[^a-z])(cloth|dress|skirt|shirt|coat|jacket|blazer|sweater|cardigan|hoodie|uniform|ribbon|tie|bow|collar|sleeve|sock|stocking|tight|shoe|boot|sandal|hat|cap|beret|glass|glasses|acc|accessory|bag|pouch|weapon|gun|rifle|sword|swim|bikini|frill|lace|belt|button|jewel|brooch|glove|scarf|cape|apron|vest|pant|short|bra|strap|choker|necklace|earring|ring|watch|badge|pin|flower_hair|hairpin|headband|hood|mantle)(?:$|[^a-z])/i,
  },
  {
    id: 'ground',
    re: /(?:^|[^a-z])(floor|ground|sand|beach|wave|water|ripple|road|street|chair|desk|table|bed|sofa|couch|bench|pillow|cushion|carpet|rug|grass|lawn|stone|rock|tile|stage|deck|dock|pool|surf|foam|prop|cup|mug|book|phone|umbrella|parasol|towel|mat|seat|rail|fence)(?:$|[^a-z])/i,
  },
  {
    id: 'bg',
    re: /(?:^|[^a-z])(bg|back|background|sky|cloud|star|moon|sun|mountain|hill|building|city|town|window|curtain|wall|room|ceiling|door|tree|leaf|leaves|forest|flower|sakura|sea|ocean|horizon|sunset|sunrise|night|evening|school|class|cafe|bridge|tower|sign|lamp|lantern|frame|border)(?:$|[^a-z])/i,
  },
  {
    id: 'body',
    re: /(?:^|[^a-z])(body|torso|chest|bust|breast|waist|hip|pelvis|arm|forearm|elbow|wrist|hand|palm|finger|thumb|leg|thigh|knee|calf|ankle|foot|feet|toe|shoulder|neck|skin|upper|lower|spine|clavicle|belly|stomach|navel)(?:$|[^a-z])/i,
  },
];

function matchName(name) {
  if (!name) return null;
  const norm = String(name).replace(/_/g, ' ');
  for (const rule of RULES) {
    if (rule.re.test(norm)) return rule.id;
  }
  return null;
}

export function classifyBone(boneName, ancestorNames = []) {
  const direct = matchName(boneName);
  if (direct) return direct;
  if (Array.isArray(ancestorNames)) {
    for (const anc of ancestorNames) {
      const hit = matchName(anc);
      if (hit) return hit;
    }
  }
  return 'other';
}

export function classifySlot(slotName, boneName = '', ancestorNames = [], blendMode = 0) {
  const direct = matchName(slotName);
  if (direct) return direct;
  // BlendMode.Additive (1) or BlendMode.Screen (3) with no other match -> fx
  if (blendMode === 1 || blendMode === 3) return 'fx';
  const fromBone = classifyBone(boneName, ancestorNames);
  if (fromBone !== 'other') return fromBone;
  return 'other';
}

function buildOrderedMap(buckets) {
  const out = new Map();
  for (const cat of CATEGORIES) {
    const arr = buckets.get(cat.id);
    if (arr && arr.length > 0) out.set(cat.id, arr);
  }
  return out;
}

export function groupBones(boneItems) {
  const buckets = new Map();
  for (const item of boneItems) {
    const id = classifyBone(item.name, item.ancestorNames);
    if (!buckets.has(id)) buckets.set(id, []);
    buckets.get(id).push(item);
  }
  return buildOrderedMap(buckets);
}

export function groupSlots(slotItems) {
  const buckets = new Map();
  for (const item of slotItems) {
    const id = classifySlot(item.name, item.boneName, item.ancestorNames, item.blendMode);
    if (!buckets.has(id)) buckets.set(id, []);
    buckets.get(id).push(item);
  }
  return buildOrderedMap(buckets);
}

const HEAD_PRIORITY = [
  /^head$/i,
  /(?:^|[^a-z])head(?:$|[^a-z])/i,
  /(?:^|[^a-z])face(?:$|[^a-z])/i,
  /(?:^|[^a-z])neck(?:$|[^a-z])/i,
  /(?:^|[^a-z])eye(?:$|[^a-z])/i,
];

export function findHeadBone(bones) {
  if (!Array.isArray(bones) || bones.length === 0) return null;
  for (const re of HEAD_PRIORITY) {
    for (const b of bones) {
      const nm = String(b?.data?.name || '').replace(/_/g, ' ');
      if (re.test(nm)) return b;
    }
  }
  return null;
}
```

- [ ] **Step 4: Run test and register in `package.json`**

Run: `node tests/inspector_classify_test.mjs`
Expected: `inspector_classify_test: PASS`

Update `package.json` `scripts["test:unit"]` to append `&& node tests/inspector_classify_test.mjs`.

- [ ] **Step 5: Commit Task 1**

```bash
git add renderer/inspector-classify.js tests/inspector_classify_test.mjs package.json
git commit -m "feat(inspector): add semantic bone/slot classifier and unit tests"
```

---

### Task 2: 2D Bone & Mesh Wireframe Overlay Renderer

**Files:**
- Create: `renderer/inspector-overlay.js`

**Interfaces:**
- Consumes: `CATEGORIES` from `./inspector-classify.js`
- Produces in `renderer/inspector-overlay.js`:
  - `export class InspectorOverlay`:
    - `constructor(containerEl)` — creates `<canvas id="inspectorOverlay" class="insp-overlay">` inside `containerEl`
    - `resize()` — matches `containerEl` clientWidth/clientHeight with `devicePixelRatio`
    - `clear()` — clears the 2D canvas
    - `draw({ spines, visibleBoneKeys, boneColorByKey, highlightedBoneKey, showMesh, hiddenSlotKeys })` — renders bone lines/joints, highlighted bone label, and `MeshAttachment`/`RegionAttachment` wireframes projected through each Spine's Pixi `worldTransform`
    - `destroy()` — removes overlay canvas

- [ ] **Step 1: Create `renderer/inspector-overlay.js`**

```js
import { MeshAttachment, RegionAttachment } from '@esotericsoftware/spine-core';

export class InspectorOverlay {
  constructor(parentEl) {
    this.canvas = document.createElement('canvas');
    this.canvas.id = 'inspectorOverlay';
    this.canvas.className = 'insp-overlay';
    parentEl.appendChild(this.canvas);
    this.ctx = this.canvas.getContext('2d');
    this.dpr = 1;
    this.width = 0;
    this.height = 0;
    // Reusable scratch buffer for computeWorldVertices to avoid per-frame allocations
    this._verts = new Float32Array(2048);
  }

  resize(width, height) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.floor(width));
    const h = Math.max(1, Math.floor(height));
    if (w === this.width && h === this.height && dpr === this.dpr) return;
    this.width = w;
    this.height = h;
    this.dpr = dpr;
    this.canvas.width = Math.floor(w * dpr);
    this.canvas.height = Math.floor(h * dpr);
    this.canvas.style.width = `${w}px`;
    this.canvas.style.height = `${h}px`;
  }

  clear() {
    if (!this.ctx) return;
    this.ctx.setTransform(1, 0, 0, 1, 0, 0);
    this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
  }

  _ensureVerts(n) {
    if (this._verts.length < n) {
      this._verts = new Float32Array(Math.max(n, this._verts.length * 2));
    }
    return this._verts;
  }

  // Project Spine skeleton-space (sx, sy) to viewport CSS pixels using Pixi Spine worldTransform.
  // spine-pixi-v8 uses y-down in Pixi while Spine skeleton coordinates are y-up (or yDown=true):
  // Spine's own internal y-axis matches Pixi local space as (x, -y) when spine.skeleton.yDown is false.
  _project(wt, sx, sy, ySign) {
    const lx = sx;
    const ly = sy * ySign;
    return [
      wt.a * lx + wt.c * ly + wt.tx,
      wt.b * lx + wt.d * ly + wt.ty,
    ];
  }

  draw({ spines, visibleBoneKeys, boneColorByKey, highlightedBoneKey, showMesh, hiddenSlotKeys }) {
    const ctx = this.ctx;
    if (!ctx) return;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.clearRect(0, 0, this.width, this.height);

    const hasBones = (visibleBoneKeys && visibleBoneKeys.size > 0) || !!highlightedBoneKey;
    if (!hasBones && !showMesh) return;

    for (const entry of spines) {
      const sp = entry.spine;
      if (!sp || !sp.visible || !sp.skeleton) continue;
      const wt = sp.worldTransform;
      if (!wt) continue;
      const skel = sp.skeleton;
      // spine-pixi-v8 flips Y during rendering (scaleY or yDown). Check skeleton.yDown:
      // In spine-pixi-v8 Spine.js, Bone.yDown is true globally, so skeleton worldY is already y-down.
      const ySign = (skel.bones?.[0]?.constructor?.yDown) ? 1 : -1;

      if (showMesh) {
        this._drawMeshes(ctx, sp, skel, wt, ySign, entry.tag, hiddenSlotKeys);
      }
      if (hasBones) {
        this._drawBones(ctx, skel, wt, ySign, entry.tag, visibleBoneKeys, boneColorByKey, highlightedBoneKey);
      }
    }
  }

  _drawMeshes(ctx, _sp, skel, wt, ySign, tag, hiddenSlotKeys) {
    ctx.save();
    ctx.lineWidth = 1;
    ctx.strokeStyle = 'rgba(110, 231, 255, 0.45)';
    ctx.beginPath();

    for (const slot of skel.drawOrder) {
      const key = `${tag}:${slot.data.name}`;
      if (hiddenSlotKeys?.has(key)) continue;
      if (slot.color.a <= 0.001) continue;
      const att = slot.getAttachment();
      if (!att) continue;

      if (att instanceof MeshAttachment) {
        const len = att.worldVerticesLength;
        const verts = this._ensureVerts(len);
        att.computeWorldVertices(slot, 0, len, verts, 0, 2);
        const tris = att.triangles;
        for (let i = 0; i < tris.length; i += 3) {
          const i0 = tris[i] * 2;
          const i1 = tris[i + 1] * 2;
          const i2 = tris[i + 2] * 2;
          const [x0, y0] = this._project(wt, verts[i0], verts[i0 + 1], ySign);
          const [x1, y1] = this._project(wt, verts[i1], verts[i1 + 1], ySign);
          const [x2, y2] = this._project(wt, verts[i2], verts[i2 + 1], ySign);
          ctx.moveTo(x0, y0);
          ctx.lineTo(x1, y1);
          ctx.lineTo(x2, y2);
          ctx.lineTo(x0, y0);
        }
      } else if (att instanceof RegionAttachment) {
        const verts = this._ensureVerts(8);
        att.computeWorldVertices(slot, verts, 0, 2);
        const [x0, y0] = this._project(wt, verts[0], verts[1], ySign);
        const [x1, y1] = this._project(wt, verts[2], verts[3], ySign);
        const [x2, y2] = this._project(wt, verts[4], verts[5], ySign);
        const [x3, y3] = this._project(wt, verts[6], verts[7], ySign);
        ctx.moveTo(x0, y0);
        ctx.lineTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.lineTo(x3, y3);
        ctx.lineTo(x0, y0);
      }
    }
    ctx.stroke();
    ctx.restore();
  }

  _drawBones(ctx, skel, wt, ySign, tag, visibleBoneKeys, boneColorByKey, highlightedBoneKey) {
    ctx.save();
    let hlInfo = null;

    for (const bone of skel.bones) {
      const key = `${tag}:${bone.data.name}`;
      const isHl = key === highlightedBoneKey;
      if (!isHl && !visibleBoneKeys?.has(key)) continue;

      const [x, y] = this._project(wt, bone.worldX, bone.worldY, ySign);
      const color = isHl ? '#00f5ff' : (boneColorByKey?.get(key) || '#ffd166');

      // Draw line from parent to this bone, or along bone length vector
      ctx.strokeStyle = color;
      ctx.lineWidth = isHl ? 2.5 : 1.3;
      if (bone.parent) {
        const [px, py] = this._project(wt, bone.parent.worldX, bone.parent.worldY, ySign);
        ctx.beginPath();
        ctx.moveTo(px, py);
        ctx.lineTo(x, y);
        ctx.stroke();
      }
      if (bone.data.length > 0) {
        const tipX = bone.data.length * bone.a + bone.worldX;
        const tipY = bone.data.length * bone.c + bone.worldY;
        const [tx, ty] = this._project(wt, tipX, tipY, ySign);
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(tx, ty);
        ctx.stroke();
      }

      // Joint dot
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(x, y, isHl ? 4.5 : 2.3, 0, Math.PI * 2);
      ctx.fill();

      if (isHl) hlInfo = { x, y, name: bone.data.name };
    }

    if (hlInfo) {
      ctx.font = '12px "Segoe UI", system-ui, sans-serif';
      const padX = 6;
      const tw = ctx.measureText(hlInfo.name).width;
      const bx = hlInfo.x + 8;
      const by = hlInfo.y - 20;
      ctx.fillStyle = 'rgba(15, 18, 24, 0.88)';
      ctx.strokeStyle = '#00f5ff';
      ctx.lineWidth = 1;
      ctx.fillRect(bx, by, tw + padX * 2, 20);
      ctx.strokeRect(bx, by, tw + padX * 2, 20);
      ctx.fillStyle = '#e6fbff';
      ctx.fillText(hlInfo.name, bx + padX, by + 14);
    }

    ctx.restore();
  }

  destroy() {
    try { this.canvas.remove(); } catch {}
  }
}
```

- [ ] **Step 2: Commit Task 2**

```bash
git add renderer/inspector-overlay.js
git commit -m "feat(inspector): add 2D canvas bone and mesh wireframe overlay"
```

---

### Task 3: Inspector Stylesheet & Core Controller

**Files:**
- Create: `renderer/inspector.css`
- Create: `renderer/inspector.js`

**Interfaces:**
- Consumes:
  - `CATEGORIES`, `groupBones`, `groupSlots`, `findHeadBone` from `./inspector-classify.js`
  - `InspectorOverlay` from `./inspector-overlay.js`
  - `bridge` object from `renderer/app.js`:
    - `app` (Pixi Application)
    - `getSpines()`: returns `{ char, scene, bg }`
    - `getLayers()`: returns `{ particleFg, particleBg, extraMesh, water }`
    - `getPostEnabled()` / `setPostEnabled(on)`
    - `getLobbyInfo()`: returns `{ key, displayName, list: Array<{ key, label }> }`
    - `loadLobby(key)`: async function switching to another lobby
    - `refitScene()`: calls `fitScene()`
    - `setOpenFlag(on)`: toggles `inspectorOpen` boolean inside `app.js`
- Produces in `renderer/inspector.js`:
  - `export function initInspector(bridge)` returning `{ open, close, toggle, isOpen, onLobbyLoaded }`

- [ ] **Step 1: Create `renderer/inspector.css`**

Write scoped dark-theme inspector CSS (`body.ba-inspector-open` + `.insp-*` classes):
- Top bar (`#inspectorTopBar`): fixed `top: 0; left: 0; right: 0; height: 40px; background: #17191f; border-bottom: 1px solid #2b2f3a; z-index: 9500;`
- Viewport resize: `body.ba-inspector-open #app { top: 40px; left: 0; right: 320px; bottom: 0; }`
- Hide normal HUD / letterbox when open: `body.ba-inspector-open #hud, body.ba-inspector-open #hudBottom, body.ba-inspector-open #lbTop, body.ba-inspector-open #lbBottom, body.ba-inspector-open #lbLeft, body.ba-inspector-open #lbRight, body.ba-inspector-open #subtitleBox, body.ba-inspector-open #chatBubble { display: none !important; }`
- 2D overlay canvas: `.insp-overlay { position: fixed; top: 40px; left: 0; pointer-events: none; z-index: 9400; display: none; } body.ba-inspector-open .insp-overlay { display: block; }`
- Right sidebar (`#inspectorSidebar`): fixed `top: 40px; right: 0; bottom: 0; width: 320px; background: #1a1c22; color: #e5e7eb; border-left: 1px solid #2b2f3a; overflow-y: auto; z-index: 9500; padding: 14px 14px 28px;`
- Pill toggle buttons (`.insp-btn`): 2-column grid, dark `#2b2f3a` when off, warm gold `#e8c65a` with `#181a20` text when `.on` (matching the reference screenshot), `.partial` with gold border for partial group visibility.
- Collapsible accordion for individual slots & bones with search input and compact scrollable list (`max-height: 220px`).

- [ ] **Step 2: Create `renderer/inspector.js`**

Implement `initInspector(bridge)` with:
- Dynamic DOM creation for `#inspectorTopBar` and `#inspectorSidebar` (appended to `document.body`) plus `new InspectorOverlay(document.body)`.
- State tracking:
  - `open`: boolean
  - `hiddenSlotKeys`: `Set<string>` + `origSlotAlpha`: `Map<string, number>`
  - `visibleBoneKeys`: `Set<string>` + `boneColorByKey`: `Map<string, string>` + `highlightedBoneKey`: `string | null`
  - `showMesh`: boolean, `dimImage`: boolean
  - `paused`: boolean, `speed`: number (`1`), `currentAnim`: string
  - `zoom`: number (`1`), `panX`: number (`0`), `panY`: number (`0`)
  - `savedState`: snapshot of layer visibilities, `postEnabled`, `timeScale`, `resizeTo` captured on `open()` and restored on `close()`.
- Pixi ticker hook (`UPDATE_PRIORITY.LOW + 2`):
  - Enforces `slot.color.a = 0` for any slot in `hiddenSlotKeys` (capturing original alpha before zeroing).
  - Calls `overlay.draw(...)` every frame while open.
- Camera controls on `#app` (only active when `open === true`):
  - Wheel zoom around cursor (`0.25` to `8.0`)
  - Left-button pointer drag pan
  - Double-click resets to `장면 전체` (`zoom = 1, panX = 0, panY = 0`)
  - Presets:
    - `장면 전체`: `setCamera(1, 0, 0)`
    - `캐릭터`: computes character `spine.getBounds()` at `zoom=1, pan=0`, frames with 8% padding
    - `머리 확대`: finds head bone via `findHeadBone(char.skeleton.bones)`, projects to screen at `zoom=1, pan=0`, zooms to `2.6×` centered on head (fallback: upper 28% of character bounds)
- Keyboard shortcuts:
  - `F8` or `Ctrl+Shift+D`: `toggle()` (ignoring inputs/textareas/selects)
  - `Escape`: if `open`, `close()` and `e.stopImmediatePropagation()`
- `onLobbyLoaded()`:
  - Re-scans active spines (`char`, `scene`, `bg`), re-runs `groupSlots` & `groupBones`, resets per-lobby slot/bone selections & camera, updates lobby dropdown, stats, animation dropdown, and viewer layer buttons.
- `close()`:
  - Restores all hidden slot alphas, restores Spine display alphas (`1`), clears overlay, restores `timeScale`, restores layer visibilities & `postEnabled`, resets `app.stage.scale(1,1)` & `position(0,0)`, restores `app.renderer.resizeTo = window`, removes `body.ba-inspector-open`, calls `app.resize()` + `bridge.refitScene()`.

- [ ] **Step 3: Commit Task 3**

```bash
git add renderer/inspector.css renderer/inspector.js
git commit -m "feat(inspector): add inspector UI panel, camera controls, and state controller"
```

---

### Task 4: Minimal Integration into `index.html` and `renderer/app.js`

**Files:**
- Modify: `index.html` (add `<link rel="stylesheet" href="./renderer/inspector.css">` in `<head>`, add `#btnCtlInspector` button inside `#hudCapsule`)
- Modify: `renderer/app.js`:
  - Import `initInspector` from `./inspector.js`
  - Add `inspector` entry to `CTL_I18N` and wire in `applyCtlI18n()`
  - Add `let inspectorOpen = false;` and early-return in `onPointerDown` / `onPointerMove` when `inspectorOpen`
  - Add `createInspectorBridge()` and call `inspectorApi = initInspector(createInspectorBridge())` after `app.init(...)`
  - Call `inspectorApi?.onLobbyLoaded()` at the end of `loadLobby()`
  - Wire `#btnCtlInspector` click to `inspectorApi?.toggle()`
  - Auto-open inspector after boot lobby load if `#inspector=1` or `?inspector=1` is present in URL

- [ ] **Step 1: Update `index.html`**
  - Add `<link rel="stylesheet" href="./renderer/inspector.css">` right after `<meta charset="UTF-8" />` (or in `<head>` before `<style>`).
  - Add `<button id="btnCtlInspector" class="ctl-btn cap-btn" title="인스펙터">` with a clean layers/sliders SVG icon and `<span class="tt" data-ck="inspector">인스펙터</span>` inside `#hudCapsule`.

- [ ] **Step 2: Update `renderer/app.js`**
  - Add `import { initInspector } from './inspector.js';` at top imports.
  - Add `inspector` to `CTL_I18N` (`zh-TW`: `'檢查器'`, `zh-CN`: `'检查器'`, `ja`: `'インスペクター'`, `en`: `'Inspector'`, `ko`: `'인스펙터'`) and `setLabel('inspector', btnCtlInspector)` in `applyCtlI18n()`.
  - Guard `onPointerDown` and `onPointerMove` with `if (inspectorOpen) return;`.
  - Add `createInspectorBridge()` returning the narrow interface defined in Task 3.
  - Initialize `inspectorApi = initInspector(createInspectorBridge())` once `app` is initialized and bind `btnCtlInspector`.
  - Notify `inspectorApi?.onLobbyLoaded()` at the end of `loadLobby()` (right after `currentLobby = name` and layers are set up).
  - Support `#inspector=1` / `?inspector=1` after initial lobby loads.

- [ ] **Step 3: Commit Task 4**

```bash
git add index.html renderer/app.js
git commit -m "feat(inspector): wire inspector mode into HUD, shortcuts, and app bridge"
```

---

### Task 5: Full Verification

**Files:**
- Test: `tests/inspector_classify_test.mjs`
- Run full test suite, lint, and production renderer build

- [ ] **Step 1: Run unit tests and lint**

Run: `npm run test:unit && npm run lint`
Expected: All tests pass (exit 0), `check_i18n.py` and `check_asset_core_parity.py` pass (exit 0).

- [ ] **Step 2: Run Vite renderer build**

Run: `npm run build:renderer`
Expected: Build succeeds cleanly with zero errors; `dist/` and `index.prod.html` generated.

- [ ] **Step 3: Check git status and diff**

Run: `git status --short && git log -n 6 --oneline`
Expected: Clean working tree (no untracked junk files, no accidental edits to unrelated files).
