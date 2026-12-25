import { UPDATE_PRIORITY } from 'pixi.js';
import {
  CATEGORIES,
  groupBones,
  groupSlots,
  findHeadBone,
} from './inspector-classify.js';
import { InspectorOverlay } from './inspector-overlay.js';

const CAT_BY_ID = new Map(CATEGORIES.map((c) => [c.id, c]));
const TAG_LABEL = { char: '캐릭터', scene: '씬', bg: '배경' };
const SPEEDS = [0.25, 0.5, 1, 1.5, 2];

function ancestorBoneNames(bone) {
  const out = [];
  let cur = bone?.parent;
  while (cur) {
    if (cur.data?.name) out.push(cur.data.name);
    cur = cur.parent;
  }
  return out;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function initInspector(bridge) {
  let open = false;
  let tickerAdded = false;

  // Per-lobby scan data
  let activeSpines = []; // Array<{ tag, spine }>
  let allSlots = [];     // Array<{ key, name, boneName, ancestorNames, blendMode, spineTag, slot }>
  let allBones = [];     // Array<{ key, name, ancestorNames, spineTag, bone }>
  let slotGroups = new Map();
  let boneGroups = new Map();
  let boneColorByKey = new Map();

  // Interactive toggle state
  const hiddenSlotKeys = new Set();
  const origSlotAlpha = new Map(); // key -> { slot, alpha }
  const visibleBoneKeys = new Set();
  const activeBoneGroupIds = new Set();
  let highlightedBoneKey = null;
  let showMesh = false;
  let dimImage = false;
  let paused = false;
  let speed = 1;
  let activeCameraPreset = 'full'; // 'full' | 'char' | 'head' | 'custom'
  let zoom = 1;
  let panX = 0;
  let panY = 0;

  // Snapshot of normal viewer state captured when entering Inspector Mode
  let savedState = null;

  // ---- Build DOM ----
  const topBar = el('div', 'insp-topbar');
  topBar.id = 'inspectorTopBar';

  const topLeft = el('div', 'insp-topbar-left');
  const lobbySelect = el('select', 'insp-lobby-select');
  lobbySelect.setAttribute('aria-label', '로비 선택');
  const keyBadge = el('span', 'insp-key-badge');
  topLeft.append(lobbySelect, keyBadge);

  const topRight = el('div', 'insp-topbar-right');
  const btnReset = el('button', 'insp-top-btn', '초기화');
  btnReset.type = 'button';
  const btnClose = el('button', 'insp-top-btn accent', '닫기');
  btnClose.type = 'button';
  topRight.append(btnReset, btnClose);
  topBar.append(topLeft, topRight);

  const sidebar = el('aside', 'insp-sidebar');
  sidebar.id = 'inspectorSidebar';

  const header = el('div', 'insp-header');
  const titleEl = el('div', 'insp-title', '인스펙터');
  const statsEl = el('div', 'insp-stats', '뼈 0개 · 슬롯 0개');
  header.append(titleEl, statsEl);

  // Section 1: 화면 (Camera)
  const secCam = el('section', 'insp-section');
  const camHead = el('div', 'insp-sec-head');
  camHead.append(el('span', 'insp-sec-title', '화면'));
  const zoomBadge = el('span', 'insp-zoom-badge', '100%');
  camHead.append(zoomBadge);
  const camGrid = el('div', 'insp-grid');
  const btnCamFull = el('button', 'insp-btn on', '장면 전체');
  const btnCamChar = el('button', 'insp-btn', '캐릭터');
  const btnCamHead = el('button', 'insp-btn', '머리 확대');
  [btnCamFull, btnCamChar, btnCamHead].forEach((b) => { b.type = 'button'; });
  camGrid.append(btnCamFull, btnCamChar, btnCamHead);
  secCam.append(camHead, camGrid);

  // Section 2: 겹 켜고 끄기 (Slots)
  const secSlots = el('section', 'insp-section');
  const slotsHead = el('div', 'insp-sec-head');
  slotsHead.append(el('span', 'insp-sec-title', '겹 켜고 끄기'));
  const slotsActs = el('div', 'insp-sec-actions');
  const btnSlotsAllOn = el('button', 'insp-mini-link', '전체 켜기');
  const btnSlotsAllOff = el('button', 'insp-mini-link', '전체 끄기');
  btnSlotsAllOn.type = 'button';
  btnSlotsAllOff.type = 'button';
  slotsActs.append(btnSlotsAllOn, btnSlotsAllOff);
  slotsHead.append(slotsActs);
  const slotGroupGrid = el('div', 'insp-grid');

  const slotDetails = el('details', 'insp-details');
  slotDetails.append(el('summary', '', '개별 슬롯 목록'));
  const slotDetailsBody = el('div', 'insp-details-body');
  const slotSearch = el('input', 'insp-search');
  slotSearch.type = 'search';
  slotSearch.placeholder = '슬롯 이름 검색...';
  const slotListEl = el('div', 'insp-list');
  slotDetailsBody.append(slotSearch, slotListEl);
  slotDetails.append(slotDetailsBody);
  secSlots.append(slotsHead, slotGroupGrid, slotDetails);

  // Section 3: 뼈 보기 (Bones)
  const secBones = el('section', 'insp-section');
  const bonesHead = el('div', 'insp-sec-head');
  bonesHead.append(el('span', 'insp-sec-title', '뼈 보기'));
  const boneGroupGrid = el('div', 'insp-grid');

  const boneDetails = el('details', 'insp-details');
  boneDetails.append(el('summary', '', '개별 뼈 목록'));
  const boneDetailsBody = el('div', 'insp-details-body');
  const boneSearch = el('input', 'insp-search');
  boneSearch.type = 'search';
  boneSearch.placeholder = '뼈 이름 검색...';
  const boneListEl = el('div', 'insp-list');
  boneDetailsBody.append(boneSearch, boneListEl);
  boneDetails.append(boneDetailsBody);
  secBones.append(bonesHead, boneGroupGrid, boneDetails);

  // Section 4: 구조 (Structure)
  const secStruct = el('section', 'insp-section');
  const structHead = el('div', 'insp-sec-head');
  structHead.append(el('span', 'insp-sec-title', '구조'));
  const structGrid = el('div', 'insp-grid');
  const btnMesh = el('button', 'insp-btn', '메시 보기');
  const btnDim = el('button', 'insp-btn', '그림 흐리게');
  btnMesh.type = 'button';
  btnDim.type = 'button';
  structGrid.append(btnMesh, btnDim);
  secStruct.append(structHead, structGrid);

  // Section 5: 뷰어 레이어 (Viewer Pipeline Layers)
  const secLayers = el('section', 'insp-section');
  const layersHead = el('div', 'insp-sec-head');
  layersHead.append(el('span', 'insp-sec-title', '뷰어 레이어'));
  const layerGrid = el('div', 'insp-grid');
  secLayers.append(layersHead, layerGrid);

  // Section 6: 재생 (Playback)
  const secPlay = el('section', 'insp-section');
  const playHead = el('div', 'insp-sec-head');
  playHead.append(el('span', 'insp-sec-title', '재생'));
  const playRow = el('div', 'insp-row');
  const btnPause = el('button', 'insp-btn', '일시정지');
  btnPause.type = 'button';
  const speedSelect = el('select', 'insp-select');
  speedSelect.setAttribute('aria-label', '재생 배속');
  for (const s of SPEEDS) {
    const opt = el('option', '', `${s}배`);
    opt.value = String(s);
    if (s === 1) opt.selected = true;
    speedSelect.append(opt);
  }
  playRow.append(btnPause, speedSelect);
  secPlay.append(playHead, playRow);

  // Section 7: 모션 (Animation)
  const secAnim = el('section', 'insp-section');
  const animHead = el('div', 'insp-sec-head');
  animHead.append(el('span', 'insp-sec-title', '모션'));
  const animSelect = el('select', 'insp-select');
  animSelect.setAttribute('aria-label', '모션 선택');
  secAnim.append(animHead, animSelect);

  sidebar.append(header, secCam, secSlots, secBones, secStruct, secLayers, secPlay, secAnim);
  document.body.append(topBar, sidebar);

  const overlay = new InspectorOverlay(document.body);

  // ---- Helpers ----
  function collectSpines() {
    const sp = bridge.getSpines();
    const list = [];
    if (sp.char) list.push({ tag: 'char', spine: sp.char });
    if (sp.scene) list.push({ tag: 'scene', spine: sp.scene });
    if (sp.bg) list.push({ tag: 'bg', spine: sp.bg });
    return list;
  }

  function applyTimeScale() {
    const ts = paused ? 0 : speed;
    for (const { spine } of activeSpines) {
      if (spine?.state) spine.state.timeScale = ts;
    }
    btnPause.textContent = paused ? '재생' : '일시정지';
    btnPause.classList.toggle('on', paused);
  }

  function applyDimImage() {
    const alpha = dimImage ? 0.25 : 1;
    for (const { spine } of activeSpines) {
      if (spine) spine.alpha = alpha;
    }
    btnDim.classList.toggle('on', dimImage);
  }

  function applyCamera() {
    const stage = bridge.app?.stage;
    if (stage) {
      stage.scale.set(zoom, zoom);
      stage.position.set(panX, panY);
    }
    zoomBadge.textContent = `${Math.round(zoom * 100)}%`;
    btnCamFull.classList.toggle('on', activeCameraPreset === 'full');
    btnCamChar.classList.toggle('on', activeCameraPreset === 'char');
    btnCamHead.classList.toggle('on', activeCameraPreset === 'head');
  }

  function setCameraPreset(preset) {
    const appEl = document.getElementById('app');
    const vw = appEl?.clientWidth || window.innerWidth;
    const vh = appEl?.clientHeight || window.innerHeight;
    activeCameraPreset = preset;

    if (preset === 'full') {
      zoom = 1;
      panX = 0;
      panY = 0;
      applyCamera();
      return;
    }

    const primary = bridge.getSpines().char || activeSpines[0]?.spine;
    if (!primary) {
      zoom = 1;
      panX = 0;
      panY = 0;
      applyCamera();
      return;
    }

    // Reset stage temporarily to measure unzoomed screen coordinates
    const stage = bridge.app?.stage;
    if (stage) {
      stage.scale.set(1, 1);
      stage.position.set(0, 0);
      primary.updateTransform?.();
    }

    if (preset === 'char') {
      const b = primary.getBounds();
      if (b && b.width > 10 && b.height > 10) {
        const pad = 0.88;
        const z = Math.min((vw * pad) / b.width, (vh * pad) / b.height);
        zoom = Math.max(0.25, Math.min(8, z));
        const cx = b.x + b.width * 0.5;
        const cy = b.y + b.height * 0.5;
        panX = vw * 0.5 - cx * zoom;
        panY = vh * 0.5 - cy * zoom;
      } else {
        zoom = 1;
        panX = 0;
        panY = 0;
      }
      applyCamera();
      return;
    }

    if (preset === 'head') {
      const headBone = findHeadBone(primary.skeleton?.bones || []);
      let tx = vw * 0.5;
      let ty = vh * 0.35;
      if (headBone && primary.worldTransform) {
        const wt = primary.worldTransform;
        tx = wt.a * headBone.worldX + wt.c * headBone.worldY + wt.tx;
        ty = wt.b * headBone.worldX + wt.d * headBone.worldY + wt.ty;
      } else {
        const b = primary.getBounds();
        if (b && b.width > 10 && b.height > 10) {
          tx = b.x + b.width * 0.5;
          ty = b.y + b.height * 0.28;
        }
      }
      zoom = 2.6;
      panX = vw * 0.5 - tx * zoom;
      panY = vh * 0.5 - ty * zoom;
      applyCamera();
    }
  }

  function restoreAllHiddenSlots() {
    for (const [, rec] of origSlotAlpha) {
      try {
        if (rec.slot?.color) rec.slot.color.a = rec.alpha;
      } catch {}
    }
    origSlotAlpha.clear();
    hiddenSlotKeys.clear();
  }

  function unhideSlotKey(key) {
    hiddenSlotKeys.delete(key);
    const rec = origSlotAlpha.get(key);
    if (rec) {
      try {
        if (rec.slot?.color) rec.slot.color.a = rec.alpha;
      } catch {}
      origSlotAlpha.delete(key);
    }
  }

  function hideSlotItem(item) {
    if (!origSlotAlpha.has(item.key)) {
      origSlotAlpha.set(item.key, { slot: item.slot, alpha: item.slot?.color?.a ?? 1 });
    }
    hiddenSlotKeys.add(item.key);
    if (item.slot?.color) item.slot.color.a = 0;
  }

  // Runs every frame after Spine animation updates and before render
  function onTick() {
    if (!open) return;
    for (const item of allSlots) {
      if (hiddenSlotKeys.has(item.key)) {
        if (!origSlotAlpha.has(item.key)) {
          origSlotAlpha.set(item.key, { slot: item.slot, alpha: item.slot?.color?.a ?? 1 });
        }
        if (item.slot?.color) item.slot.color.a = 0;
      }
    }
    const appEl = document.getElementById('app');
    if (appEl) overlay.resize(appEl.clientWidth, appEl.clientHeight);
    overlay.draw({
      spines: activeSpines,
      visibleBoneKeys,
      boneColorByKey,
      highlightedBoneKey,
      showMesh,
      hiddenSlotKeys,
    });
  }

  // ---- UI Rendering ----
  function renderSlotGroupButtons() {
    slotGroupGrid.innerHTML = '';
    for (const [catId, items] of slotGroups) {
      const cat = CAT_BY_ID.get(catId);
      let hiddenCount = 0;
      for (const it of items) {
        if (hiddenSlotKeys.has(it.key)) hiddenCount++;
      }
      const btn = el('button', 'insp-btn', cat ? cat.label : catId);
      btn.type = 'button';
      btn.title = `${cat?.label || catId} (${items.length - hiddenCount}/${items.length})`;
      if (hiddenCount === 0) btn.classList.add('on');
      else if (hiddenCount < items.length) btn.classList.add('partial');

      btn.addEventListener('click', () => {
        if (hiddenCount === 0) {
          for (const it of items) hideSlotItem(it);
        } else {
          for (const it of items) unhideSlotKey(it.key);
        }
        renderSlotGroupButtons();
        renderSlotList();
      });
      slotGroupGrid.append(btn);
    }
  }

  function renderSlotList() {
    const q = slotSearch.value.trim().toLowerCase();
    slotListEl.innerHTML = '';
    let shown = 0;
    for (const it of allSlots) {
      if (q && !it.name.toLowerCase().includes(q)) continue;
      shown++;
      const row = el('label', 'insp-item');
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = !hiddenSlotKeys.has(it.key);
      cb.addEventListener('change', () => {
        if (cb.checked) unhideSlotKey(it.key);
        else hideSlotItem(it);
        renderSlotGroupButtons();
      });
      const nm = el('span', 'insp-item-name', it.name);
      nm.title = it.name;
      const tag = el('span', 'insp-item-tag', TAG_LABEL[it.spineTag] || it.spineTag);
      row.append(cb, nm, tag);
      slotListEl.append(row);
    }
    if (shown === 0) slotListEl.append(el('div', 'insp-empty', '일치하는 슬롯 없음'));
  }

  function rebuildVisibleBoneKeys() {
    visibleBoneKeys.clear();
    for (const catId of activeBoneGroupIds) {
      const items = boneGroups.get(catId);
      if (!items) continue;
      for (const it of items) visibleBoneKeys.add(it.key);
    }
  }

  function renderBoneGroupButtons() {
    boneGroupGrid.innerHTML = '';
    const allGroupIds = [...boneGroups.keys()];
    const allOn = allGroupIds.length > 0 && activeBoneGroupIds.size === allGroupIds.length;
    const allOff = activeBoneGroupIds.size === 0 && !highlightedBoneKey;

    const btnOff = el('button', 'insp-btn', '끄기');
    btnOff.type = 'button';
    if (allOff) btnOff.classList.add('on');
    btnOff.addEventListener('click', () => {
      activeBoneGroupIds.clear();
      highlightedBoneKey = null;
      rebuildVisibleBoneKeys();
      renderBoneGroupButtons();
      renderBoneList();
    });

    const btnAll = el('button', 'insp-btn', `전체 ${allBones.length}`);
    btnAll.type = 'button';
    if (allOn) btnAll.classList.add('on');
    btnAll.addEventListener('click', () => {
      activeBoneGroupIds.clear();
      for (const id of allGroupIds) activeBoneGroupIds.add(id);
      rebuildVisibleBoneKeys();
      renderBoneGroupButtons();
    });

    boneGroupGrid.append(btnOff, btnAll);

    for (const [catId, items] of boneGroups) {
      const cat = CAT_BY_ID.get(catId);
      const btn = el('button', 'insp-btn', `${cat ? cat.label : catId} ${items.length}`);
      btn.type = 'button';
      if (activeBoneGroupIds.has(catId)) btn.classList.add('on');
      btn.addEventListener('click', () => {
        if (activeBoneGroupIds.has(catId)) activeBoneGroupIds.delete(catId);
        else activeBoneGroupIds.add(catId);
        rebuildVisibleBoneKeys();
        renderBoneGroupButtons();
      });
      boneGroupGrid.append(btn);
    }
  }

  function renderBoneList() {
    const q = boneSearch.value.trim().toLowerCase();
    boneListEl.innerHTML = '';
    let shown = 0;
    for (const it of allBones) {
      if (q && !it.name.toLowerCase().includes(q)) continue;
      shown++;
      const row = el('div', 'insp-item');
      if (highlightedBoneKey === it.key) row.classList.add('hl');
      const nm = el('span', 'insp-item-name', it.name);
      nm.title = it.name;
      const tag = el('span', 'insp-item-tag', TAG_LABEL[it.spineTag] || it.spineTag);
      row.append(nm, tag);
      row.addEventListener('click', () => {
        highlightedBoneKey = highlightedBoneKey === it.key ? null : it.key;
        renderBoneGroupButtons();
        renderBoneList();
      });
      boneListEl.append(row);
    }
    if (shown === 0) boneListEl.append(el('div', 'insp-empty', '일치하는 뼈 없음'));
  }

  function renderViewerLayers() {
    layerGrid.innerHTML = '';
    const sp = bridge.getSpines();
    const ly = bridge.getLayers();

    const defs = [
      {
        label: '캐릭터 Spine',
        exists: !!sp.char,
        get: () => !!sp.char?.visible,
        set: (v) => { if (sp.char) sp.char.visible = v; },
      },
      {
        label: '씬 Spine',
        exists: !!sp.scene,
        get: () => !!sp.scene?.visible,
        set: (v) => { if (sp.scene) sp.scene.visible = v; },
      },
      {
        label: '배경 Spine',
        exists: !!sp.bg,
        get: () => !!sp.bg?.visible,
        set: (v) => { if (sp.bg) sp.bg.visible = v; },
      },
      {
        label: '파티클',
        exists: !!(ly.particleFg || ly.particleBg),
        get: () => !!(ly.particleFg?.visible || ly.particleBg?.visible),
        set: (v) => {
          if (ly.particleFg) ly.particleFg.visible = v;
          if (ly.particleBg) ly.particleBg.visible = v;
        },
      },
      {
        label: '추가 메시',
        exists: !!ly.extraMesh,
        get: () => !!ly.extraMesh?.visible,
        set: (v) => { if (ly.extraMesh) ly.extraMesh.visible = v; },
      },
      {
        label: '후처리',
        exists: true,
        get: () => bridge.getPostEnabled(),
        set: (v) => bridge.setPostEnabled(v),
      },
      {
        label: '물 효과',
        exists: !!ly.water,
        get: () => !!ly.water?.visible,
        set: (v) => { if (ly.water) ly.water.visible = v; },
      },
    ];

    for (const d of defs) {
      const btn = el('button', 'insp-btn', d.label);
      btn.type = 'button';
      if (!d.exists) {
        btn.disabled = true;
      } else {
        if (d.get()) btn.classList.add('on');
        btn.addEventListener('click', () => {
          const next = !d.get();
          d.set(next);
          btn.classList.toggle('on', next);
        });
      }
      layerGrid.append(btn);
    }
  }

  function renderAnimations() {
    animSelect.innerHTML = '';
    const primary = bridge.getSpines().char || activeSpines[0]?.spine;
    const anims = primary?.skeleton?.data?.animations || [];
    const current = primary?.state?.getCurrent?.(0)?.animation?.name || '';
    if (!anims.length) {
      const opt = el('option', '', '(모션 없음)');
      opt.value = '';
      animSelect.append(opt);
      animSelect.disabled = true;
      return;
    }
    animSelect.disabled = false;
    for (const a of anims) {
      const opt = el('option', '', a.name);
      opt.value = a.name;
      if (a.name === current) opt.selected = true;
      animSelect.append(opt);
    }
  }

  function syncLobbySelector() {
    const info = bridge.getLobbyInfo();
    titleEl.textContent = info.displayName || info.key || '인스펙터';
    keyBadge.textContent = info.key ? `(${info.key})` : '';
    lobbySelect.innerHTML = '';
    for (const item of info.list || []) {
      const opt = el('option', '', item.label);
      opt.value = item.key;
      if (item.key === info.key) opt.selected = true;
      lobbySelect.append(opt);
    }
  }

  function scanLobby() {
    restoreAllHiddenSlots();
    activeBoneGroupIds.clear();
    visibleBoneKeys.clear();
    highlightedBoneKey = null;
    boneColorByKey.clear();

    activeSpines = collectSpines();
    allSlots = [];
    allBones = [];

    for (const { tag, spine } of activeSpines) {
      const skel = spine?.skeleton;
      if (!skel) continue;
      for (const bone of skel.bones || []) {
        const name = bone.data?.name || '';
        allBones.push({
          key: `${tag}:${name}`,
          name,
          ancestorNames: ancestorBoneNames(bone),
          spineTag: tag,
          bone,
        });
      }
      for (const slot of skel.slots || []) {
        const name = slot.data?.name || '';
        const boneName = slot.bone?.data?.name || '';
        const blendMode = slot.data?.blendMode ?? 0;
        allSlots.push({
          key: `${tag}:${name}`,
          name,
          boneName,
          ancestorNames: ancestorBoneNames(slot.bone),
          blendMode,
          spineTag: tag,
          slot,
        });
      }
    }

    slotGroups = groupSlots(allSlots);
    boneGroups = groupBones(allBones);

    for (const [catId, items] of boneGroups) {
      const color = CAT_BY_ID.get(catId)?.color || '#ffd166';
      for (const it of items) boneColorByKey.set(it.key, color);
    }

    syncLobbySelector();
    statsEl.textContent = `뼈 ${allBones.length}개 · 슬롯 ${allSlots.length}개`;
    renderSlotGroupButtons();
    renderSlotList();
    renderBoneGroupButtons();
    renderBoneList();
    renderViewerLayers();
    renderAnimations();
    applyDimImage();
    applyTimeScale();
    btnMesh.classList.toggle('on', showMesh);
  }

  function resetAllInspectorControls() {
    restoreAllHiddenSlots();
    activeBoneGroupIds.clear();
    visibleBoneKeys.clear();
    highlightedBoneKey = null;
    showMesh = false;
    dimImage = false;
    paused = false;
    speed = 1;
    speedSelect.value = '1';
    btnMesh.classList.remove('on');
    applyDimImage();
    applyTimeScale();
    if (savedState) {
      restoreSavedLayers(savedState);
    }
    setCameraPreset('full');
    renderSlotGroupButtons();
    renderSlotList();
    renderBoneGroupButtons();
    renderBoneList();
    renderViewerLayers();
    overlay.clear();
  }

  function captureSavedState() {
    const sp = bridge.getSpines();
    const ly = bridge.getLayers();
    return {
      charVis: sp.char ? sp.char.visible : true,
      sceneVis: sp.scene ? sp.scene.visible : true,
      bgVis: sp.bg ? sp.bg.visible : true,
      particleFgVis: ly.particleFg ? ly.particleFg.visible : true,
      particleBgVis: ly.particleBg ? ly.particleBg.visible : true,
      extraMeshVis: ly.extraMesh ? ly.extraMesh.visible : true,
      waterVis: ly.water ? ly.water.visible : true,
      postOn: bridge.getPostEnabled(),
      resizeTo: bridge.app?.renderer?.resizeTo ?? window,
    };
  }

  function restoreSavedLayers(snap) {
    const sp = bridge.getSpines();
    const ly = bridge.getLayers();
    if (sp.char) sp.char.visible = snap.charVis;
    if (sp.scene) sp.scene.visible = snap.sceneVis;
    if (sp.bg) sp.bg.visible = snap.bgVis;
    if (ly.particleFg) ly.particleFg.visible = snap.particleFgVis;
    if (ly.particleBg) ly.particleBg.visible = snap.particleBgVis;
    if (ly.extraMesh) ly.extraMesh.visible = snap.extraMeshVis;
    if (ly.water) ly.water.visible = snap.waterVis;
    if (bridge.getPostEnabled() !== snap.postOn) {
      bridge.setPostEnabled(snap.postOn);
    }
  }

  function openInspector() {
    if (open) return;
    open = true;
    bridge.setOpenFlag(true);
    savedState = captureSavedState();

    document.body.classList.add('ba-inspector-open');
    const appEl = document.getElementById('app');
    if (bridge.app?.renderer && appEl) {
      bridge.app.renderer.resizeTo = appEl;
      bridge.app.resize();
    }
    bridge.refitScene();

    if (!tickerAdded && bridge.app?.ticker) {
      bridge.app.ticker.add(onTick, null, UPDATE_PRIORITY.LOW + 2);
      tickerAdded = true;
    }

    zoom = 1;
    panX = 0;
    panY = 0;
    activeCameraPreset = 'full';
    scanLobby();
    applyCamera();
  }

  function closeInspector() {
    if (!open) return;
    open = false;
    bridge.setOpenFlag(false);

    if (tickerAdded && bridge.app?.ticker) {
      bridge.app.ticker.remove(onTick);
      tickerAdded = false;
    }

    restoreAllHiddenSlots();
    dimImage = false;
    showMesh = false;
    paused = false;
    speed = 1;
    speedSelect.value = '1';
    for (const { spine } of activeSpines) {
      if (spine) spine.alpha = 1;
      if (spine?.state) spine.state.timeScale = 1;
    }
    overlay.clear();

    if (savedState) {
      restoreSavedLayers(savedState);
    }

    const stage = bridge.app?.stage;
    if (stage) {
      stage.scale.set(1, 1);
      stage.position.set(0, 0);
    }

    document.body.classList.remove('ba-inspector-open');
    if (bridge.app?.renderer) {
      bridge.app.renderer.resizeTo = savedState?.resizeTo ?? window;
      bridge.app.resize();
    }
    savedState = null;
    bridge.refitScene();
  }

  function toggleInspector() {
    if (open) closeInspector();
    else openInspector();
  }

  function onLobbyLoaded() {
    if (!open) return;
    savedState = captureSavedState();
    zoom = 1;
    panX = 0;
    panY = 0;
    activeCameraPreset = 'full';
    bridge.refitScene();
    scanLobby();
    applyCamera();
  }

  // ---- Wire UI Events ----
  btnClose.addEventListener('click', closeInspector);
  btnReset.addEventListener('click', resetAllInspectorControls);

  lobbySelect.addEventListener('change', () => {
    const next = lobbySelect.value;
    if (next) bridge.loadLobby(next);
  });

  btnCamFull.addEventListener('click', () => setCameraPreset('full'));
  btnCamChar.addEventListener('click', () => setCameraPreset('char'));
  btnCamHead.addEventListener('click', () => setCameraPreset('head'));

  btnSlotsAllOn.addEventListener('click', () => {
    restoreAllHiddenSlots();
    renderSlotGroupButtons();
    renderSlotList();
  });

  btnSlotsAllOff.addEventListener('click', () => {
    for (const it of allSlots) hideSlotItem(it);
    renderSlotGroupButtons();
    renderSlotList();
  });

  slotSearch.addEventListener('input', renderSlotList);
  boneSearch.addEventListener('input', renderBoneList);

  btnMesh.addEventListener('click', () => {
    showMesh = !showMesh;
    btnMesh.classList.toggle('on', showMesh);
  });

  btnDim.addEventListener('click', () => {
    dimImage = !dimImage;
    applyDimImage();
  });

  btnPause.addEventListener('click', () => {
    paused = !paused;
    applyTimeScale();
  });

  speedSelect.addEventListener('change', () => {
    speed = Number(speedSelect.value) || 1;
    if (paused) paused = false;
    applyTimeScale();
  });

  animSelect.addEventListener('change', () => {
    const name = animSelect.value;
    const primary = bridge.getSpines().char || activeSpines[0]?.spine;
    if (name && primary?.state) {
      try {
        primary.state.setAnimation(0, name, true);
      } catch {}
    }
  });

  // ---- Viewport Wheel Zoom & Drag Pan ----
  const appEl = document.getElementById('app');
  let dragging = false;
  let dragLastX = 0;
  let dragLastY = 0;

  if (appEl) {
    appEl.addEventListener('wheel', (e) => {
      if (!open) return;
      e.preventDefault();
      const rect = appEl.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
      const nextZoom = Math.max(0.25, Math.min(8, zoom * factor));
      const ratio = nextZoom / zoom;
      panX = mx - (mx - panX) * ratio;
      panY = my - (my - panY) * ratio;
      zoom = nextZoom;
      activeCameraPreset = 'custom';
      applyCamera();
    }, { passive: false });

    appEl.addEventListener('pointerdown', (e) => {
      if (!open || e.button !== 0) return;
      dragging = true;
      dragLastX = e.clientX;
      dragLastY = e.clientY;
      appEl.classList.add('insp-dragging');
      try { appEl.setPointerCapture(e.pointerId); } catch {}
    });

    appEl.addEventListener('pointermove', (e) => {
      if (!open || !dragging) return;
      panX += e.clientX - dragLastX;
      panY += e.clientY - dragLastY;
      dragLastX = e.clientX;
      dragLastY = e.clientY;
      activeCameraPreset = 'custom';
      applyCamera();
    });

    const endDrag = (e) => {
      if (!dragging) return;
      dragging = false;
      appEl.classList.remove('insp-dragging');
      try { appEl.releasePointerCapture(e.pointerId); } catch {}
    };
    appEl.addEventListener('pointerup', endDrag);
    appEl.addEventListener('pointercancel', endDrag);

    appEl.addEventListener('dblclick', () => {
      if (!open) return;
      setCameraPreset('full');
    });
  }

  // ---- Global Keyboard Shortcuts ----
  window.addEventListener('keydown', (e) => {
    const tag = (e.target?.tagName || '').toLowerCase();
    const inInput = tag === 'input' || tag === 'textarea' || tag === 'select' || e.target?.isContentEditable;

    if (e.key === 'Escape' && open) {
      e.preventDefault();
      e.stopImmediatePropagation();
      closeInspector();
      return;
    }

    if (inInput) return;

    if (e.key === 'F8' || (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'd')) {
      e.preventDefault();
      toggleInspector();
    }
  }, true);

  window.addEventListener('resize', () => {
    if (!open) return;
    if (appEl) overlay.resize(appEl.clientWidth, appEl.clientHeight);
  });

  return {
    open: openInspector,
    close: closeInspector,
    toggle: toggleInspector,
    isOpen: () => open,
    onLobbyLoaded,
  };
}
