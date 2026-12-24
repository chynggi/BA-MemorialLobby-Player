// 동작 전환 시간: 로비별 게임 값(clip_graph)을 먼저 쓰고, 없을 때만 이름별 공통 값(clip_intro_mix)을 쓴다.
// 실행: node tests/clip_mix_test.mjs (게임 데이터 불필요)
import { readFileSync } from 'node:fs';
import assert from 'node:assert';

const APP = readFileSync(new URL('../renderer/app.js', import.meta.url), 'utf8').replaceAll('\r\n', '\n');
const cut = (from, to) => {
  const s = APP.indexOf(from), e = APP.indexOf(to, s);
  assert.ok(s >= 0 && e > s, `app.js에서 찾지 못함: ${from}`);
  return APP.slice(s, e);
};
const DEFAULT = 0.2;   // 런타임이 고른 기본 전환 시간
const state = {
  setAnimation: () => ({ mixDuration: DEFAULT }),
  addAnimation: () => ({ mixDuration: DEFAULT }),
};
const mix = (UseDefaultIntroMix, IntroMix) => ({ UseDefaultIntroMix, IntroMix });
const fn = new Function('spine', 'CLIP_GRAPH', 'CLIP_CONFIGS', 'currentLobby',
  `${cut('function clipIntroMix(', '// ---- per-skeleton mix')}
   ${cut('function mixForObj(', '\n// ---- per-lobby clip graph')}
   ${cut('function clipCfg(', '\n\n')}
   return { set: setAnimationWithClipMix, add: addAnimationWithClipMix, obj: setObjAnim };`)(
  { state },
  { A_home: { Talk: mix(false, 1), Zero: mix(false, 0), Look: mix(true, 0.7) }, B_home: { Talk: mix(false, 0.5) } },
  { Talk: mix(0, 0.3), Zero: mix(0, 0.3), Look: mix(0, 0.3), Only: mix(0, 0.4), Def: mix(1, 0.4) },
  'A_home');

for (const play of [fn.set, fn.add]) {
  const got = (name) => play(1, name, false).mixDuration;
  assert.equal(got('Talk'), 1, '이 로비의 값을 쓴다');
  assert.equal(got('Zero'), 0, '0초도 게임 값이다');
  assert.equal(got('Look'), DEFAULT, '이 로비가 기본값을 쓰라고 하면 공통 값으로 덮지 않는다');
  assert.equal(got('Only'), 0.4, '로비 값이 없으면 공통 값');
  assert.equal(got('Def'), DEFAULT, '공통 값도 기본값이면 그대로');
  assert.equal(got('None'), DEFAULT, '어디에도 없으면 그대로');
}
// clip_graph는 본체 것이다. 배경 골격의 같은 이름 클립에는 쓰지 않는다.
assert.equal(fn.obj({ state }, 0, 'Talk', false).mixDuration, 0.3, '배경은 공통 값을 유지한다');
console.log('RESULT: ALL PASS');
