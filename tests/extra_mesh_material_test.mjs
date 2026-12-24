// 추가 메시가 재질을 제대로 받는지 본다: 텍스처를 기다리고, 타일링을 넘기고, 셰이더가 pixi 의 출력 이름을 쓴다.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert';

const app = fs.readFileSync(path.resolve(import.meta.dirname, '..', 'renderer/app.js'), 'utf8');
const grab = (name) => new RegExp(`(async )?function ${name}\\([\\s\\S]*?\\n}`).exec(app)?.[0] || '';

// pixi 는 #version 이 없는 fragment 의 finalColor 만 gl_FragColor 로 바꾼다.
for (const name of ['EXTRA_MESH_FRAG', 'EXTRA_MESH_FRAG_ADD']) {
  const frag = new RegExp(`const ${name} = \`([\\s\\S]*?)\``).exec(app)[1];
  assert.deepEqual(frag.match(/^out vec4 (\w+);/m)?.[1], 'finalColor', name);
  assert(!/oColor/.test(frag), name);
}

// 메시 자신의 위치·회전은 uTransformMatrix 에 있다 (uWorldTransformMatrix 는 렌더 그룹의 것).
assert(/uProjectionMatrix \* uWorldTransformMatrix \* uTransformMatrix/.test(/const EXTRA_MESH_VERT = `([\s\S]*?)`/.exec(app)[1]));

// 프로그램은 만든 뒤에 골라야 한다: 먼저 고르면 첫 메시가 null 을 받는다.
const init = grab('initLobbyExtraMesh');
assert(!/let prog = EXTRA_MESH_PROGRAM;/.test(init));
assert(/prog = \(EXTRA_MESH_PROGRAM \|\|= /.test(init));

// pixi 의 MeshGeometry 는 인덱스를 형식 있는 배열로만 GPU 에 바르게 올린다.
const geometry = new Function('MeshGeometry', 'EXTRA_MESH_GEOM', `${grab('extraMeshGeometry')}; return extraMeshGeometry;`)(
  class { constructor(o) { Object.assign(this, o); } }, {});
assert(geometry({ quad: true, size: [2, 4] }).indices instanceof Uint32Array);

// particleTex 는 첫 호출에 null 을 주고 Promise 를 캐시에 둔다.
const cache = {};
const particleTex = (lobby, name) => {
  const key = `${lobby}/${name}`;
  if (!cache[key]) { cache[key] = Promise.resolve().then(() => (cache[key] = { tex: name })); return null; }
  return typeof cache[key].then === 'function' ? null : cache[key];
};
let bound = null;
let wrap = null;
const family = { textures: ['_Tex_Main', '_Tex_Mask', '_Tex_Distort'] };
const mount = new Function('particleTex', 'particleTexCache', 'dsfxBindingFor', 'DSFX_MODE', 'createDsfxQuad', 'applyDsfxWrap',
  `${grab('extraMeshTex')}\n${grab('extraMeshDsfxBinding')}\n${grab('mountExtraMeshDsfx')}\nreturn mountExtraMeshDsfx;`)(
  particleTex, cache, (def) => ({ family, material: def }), 'auto',
  (o) => { bound = o; return { scale: { set() {} }, shader: { resources: 'R' } }; },
  (res, names) => { wrap = [res, names]; });
await mount('Maki_home', { size: [1200, 1200] }, { texture_name: 'Cloud', path_id: '1' }, {
  shader: 'S', main_tex_st: { scale: [1.5, 1.5, 0], offset: [0.5, 0.5, 0] },
  mask: { name: 'Mask', scale: [2, 1, 0], offset: [0, 0.25, 0] }, distort: null,
});
assert.deepEqual(bound.textures, { _Tex_Main: { tex: 'Cloud' }, _Tex_Mask: { tex: 'Mask' }, _Tex_Distort: null });
assert.deepEqual(bound.material.matSlots._Tex_Main, { tex: 'Cloud', st: [1.5, 1.5, 0.5, 0.5] });
assert.deepEqual(bound.material.matSlots._Tex_Mask, { tex: 'Mask', st: [2, 1, 0, 0.25] });
assert.deepEqual(wrap, ['R', { _Texture: 'Cloud', _Tex_Main: 'Cloud', _Tex_Mask: 'Mask', _Tex_Distort: undefined }]);
assert.deepEqual(Object.keys(cache), ['maki_home/Cloud', 'maki_home/Mask']);    // 로비를 바꿀 때 소문자 키로 정리한다
console.log('extra_mesh_material_test: PASS');
