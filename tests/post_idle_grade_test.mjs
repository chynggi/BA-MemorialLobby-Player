// 후처리가 실제 게임 화면과 맞는지 지키는 회귀 시험(자산·electron 불필요).
// 근거: docs/urp_2021_3_ref/Color.hlsl 의 LogC 상수와 실기 프레임 5장의 정합 측정(CH0318, CH0123, Shun, Aru).
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert';

const root = path.resolve(import.meta.dirname, '..');
const src = fs.readFileSync(path.join(root, 'renderer/app.js'), 'utf8').replace(/\r\n/g, '\n');
const cut = (a, b) => {
  const s = src.indexOf(a), e = src.indexOf(b, s);
  assert(s > 0 && e > s, `못 찾음: ${a}`);
  return src.slice(s, e);
};

const SLOTS = {
  aru_home: { C: { w: 0.096, keys: [[4, 0], [5, 1], [14.5, 0.3], [15.1333, 0]], eEV: 5.5 } },
  koharu_home: { C: { w: 0.04, keys: [[0, 1], [2, 0.04]], eEV: 5.5 } },
  ch0217_home: { C: { w: 0, keys: [[0, 1], [2, 0.05]], eEV: 5.5 } },
  ch0318_home: { C: { w: 0.018, eEV: 3, con: 68.1 } },
};
const make = (lobby, mode = 'mild') => new Function('POST_SLOTS', 'POST_COMPONENTS', 'postComponentsFor', 'POST_MODE', 'currentLobby', 'flashCurves', 'clamp', 'cubicAt', `
  ${cut('// idle 靜態 _C 增益', '// 曝光增益是否走真正的線性路徑')}
  ${cut('const postSlotsFor = (lobby) =>', '// URP Panini：viewExtents')}
  ${cut('function baPostCpu(rgb, cfg)', '\n}\n')}\n}
  return { baPostCpu, effectivePostCfg, whiteFlashExpGain };
`)(SLOTS, {}, () => null, mode, lobby, () => null, (v, a, b) => Math.min(Math.max(v, a), b), () => 0);
const near = (a, b, eps, msg) => assert(Math.abs(a - b) <= eps, `${msg}: ${a} != ${b}`);

// 1. 설정이 중립이면 입력이 그대로 나온다. 예전 식은 sRGB 23 이하를 모두 검정으로 만들었다
const { baPostCpu } = make('x_home');
for (let v = 0; v <= 255; v++) near(baPostCpu([v / 255, v / 255, v / 255], {})[0], v, 0.51, `중립 ${v}`);

// 2. 대비의 기준점: 선형 (10^((0.4135884-d)/c)-b)/a 는 대비를 바꿔도 움직이지 않는다
const C = 0.244161, D = 0.386036, A = 5.555556, B = 0.047996;
const pivot = (Math.pow(10, (0.4135884 - D) / C) - B) / A;
const enc = 1.055 * Math.pow(pivot, 1 / 2.4) - 0.055;
near(baPostCpu([enc, enc, enc], { c: 1.5 })[1], enc * 255, 0.51, '대비 기준점');

// 3. 셰이더와 CPU 판이 같은 상수를 쓴다
for (const [name, text] of [['POST_FRAG', cut('const float MIDGRAY = 0.4135884;', 'let baPostFilter = null;')], ['baPostCpu', cut('function baPostCpu', '\n}\n')]]) {
  for (const k of ['0.244161', '0.386036', '5.555556', '0.047996']) assert(text.includes(k), `${name} 에 ${k} 가 있어야 한다`);
  for (const k of ['0.241514', '0.584878']) assert(!text.includes(k), `${name} 에 틀린 상수 ${k}`);
}

// 4. 오프닝 곡선이 정적 가중치보다 낮게 끝나면 idle 도 그 값이다(Aru). 나머지는 정적 가중치 그대로
for (const [lobby, w, ev] of [['aru_home', 0, 5.5], ['koharu_home', 0.04, 5.5], ['ch0217_home', 0, 5.5], ['ch0318_home', 0.018, 3]]) {
  near(make(lobby).whiteFlashExpGain(-1), 2 ** (ev * w), 1e-9, `${lobby} idle 노출`);
  near(make(lobby).effectivePostCfg(lobby, {}).e, 2 ** (ev * w), 1e-9, `${lobby} cfg.e`);
}
near(make('ch0318_home').effectivePostCfg('ch0318_home', { c: 1.681 }).c, 1 + 0.681 * 0.018, 1e-9, 'CH0318 대비');
// 오프닝 섬광은 그대로다
near(make('aru_home').whiteFlashExpGain(5), 2 ** 5.5, 1e-6, 'Aru 섬광');
near(make('aru_home', 'faithful').whiteFlashExpGain(5), 2 ** 5.5, 1e-6, 'Aru 섬광(faithful)');

// 5. 렌즈 왜곡은 볼륨 가중치만큼만: 자료에 가중치가 없으면 0
assert(/const lensW = lens\?\.w \?\? 0;/.test(src), '렌즈 가중치');

// 6. LGG 가 있다는 이유로 plain 이 되지 않는다. 사용자가 판정한 두 로비만 plain
const rule = new Function('name', 'RENDER_MODE_URL', 'MODE_OVERRIDE', 'LIGHT_TIER_CACHE', 'baPostCfgFor', 'IDLE_COV',
  `return ${cut('(() => {\n    if (RENDER_MODE_URL', 'VC_G2L_ACTIVE = HDR_MODE').trim().replace(/;$/, '')}`);
const mode = (name, tier, cfg, url = null) => rule(name, url, {}, { [name]: tier }, () => cfg, {});
assert.equal(mode('Aru_home', 'T1', { g: [1, 1, 1] }), 'v2');
assert.equal(mode('Shiroko_home', 'T3', {}), 'plain');
assert.equal(mode('CH0230_home', 'T1', { gm: [1, 1, 1] }), 'plain');
assert.equal(mode('CH0284_home', 'T1', { g: [1, 1, 1] }), 'plain');
assert.equal(mode('Aru_home', 'T1', {}, 'plain'), 'plain');

// 7. v2 는 선형 RT 위에서 필터를 돌리고 나중에 sRGB 로 바꾼다. 필터가 또 변환하면 감마가 두 번 풀린다
assert(/u\.uLinear = VC_G2L_ACTIVE \? 1 : 0;/.test(src), 'v2 는 선형 입력임을 필터에 알려야 한다');
assert(/uLinear > 0\.5 \? max\(rgb, 0\.0\)/.test(src) && /uLinear > 0\.5 \? clamp\(lin, 0\.0, 1\.0\)/.test(src), '필터가 선형 입출력을 다뤄야 한다');

// 8. 필터 중간 텍스처: 8비트에 선형 값을 담으면 어두운 색이 계단이 된다. 확장이 있을 때만 16비트 실수로 바꾼다
const pool = (hdr, exts) => {
  const p = { textureOptions: { keep: 1 } };
  new Function('HDR_MODE', 'TexturePool', 'gl', `${cut('function useFloatFilterTextures(gl)', '\n}\n')}\n}\nuseFloatFilterTextures(gl);`)(hdr, p, exts && { getExtension: (n) => (exts.includes(n) ? {} : null) });
  return p.textureOptions;
};
assert.deepEqual(pool(true, ['EXT_color_buffer_float']), { keep: 1, format: 'rgba16float' });
assert.deepEqual(pool(true, ['EXT_color_buffer_half_float']), { keep: 1, format: 'rgba16float' });
assert.deepEqual(pool(true, []), { keep: 1 });
assert.deepEqual(pool(true, null), { keep: 1 });
assert.deepEqual(pool(false, ['EXT_color_buffer_float']), { keep: 1 });
// 설치된 Pixi 가 이 옵션을 실제로 쓰는지: 판이 바뀌어 무시되면 여기서 드러난다
const { TexturePoolClass } = await import('../node_modules/pixi.js/lib/rendering/renderers/shared/texture/TexturePool.mjs');
const real = new TexturePoolClass();
real.textureOptions = { ...real.textureOptions, format: 'rgba16float' };
assert.equal(real.getOptimalTexture(8, 8).source.format, 'rgba16float');
// 실수 텍스처는 1 을 넘는 값을 담으므로 필터 입력에서 8비트 때와 같이 자른다
assert(/vec3 rgb = clamp\(sampleWarp\(vTextureCoord\), 0\.0, 1\.0\);/.test(src) && /c\.a = min\(c\.a, 1\.0\);/.test(src), '필터 입력 자르기');
console.log('post_idle_grade_test: PASS');
