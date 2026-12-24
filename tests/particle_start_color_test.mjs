// 입자 색 = 시작 색 × 수명 색(colorOverLifetime). 유니티는 두 색을 채널별로 곱한다.
// 실행: node tests/particle_start_color_test.mjs (게임 데이터 불필요)
import { readFileSync } from 'node:fs';
import assert from 'node:assert';

const APP = readFileSync(new URL('../renderer/app.js', import.meta.url), 'utf8').replaceAll('\r\n', '\n');
const cut = (from, to) => {
  const s = APP.indexOf(from), e = APP.indexOf(to, s);
  assert.ok(s >= 0 && e > s, `app.js에서 찾지 못함: ${from}`);
  return APP.slice(s, e);
};
// tickLobbyParticles가 실제로 쓰는 식을 그대로 잘라 실행한다.
const tick = cut('function tickLobbyParticles(', '\nfunction ');
const line = tick.match(/let rgb = colRgbAt\(d\.colorOverLifetime[^;]*;/)?.[0];
assert.ok(line, 'tickLobbyParticles에서 수명 색 식을 찾지 못함');
const colorAt = new Function('d', 't', 'p',
  `${cut('function gradRgbAt(', '\n// colorOverLifetime')}\n${cut('function colRgbAt(', '\n\n// ----')}\n${line}\nreturn rgb;`);

const near = (got, want, msg) => got.forEach((v, i) =>
  assert.ok(Math.abs(v - want[i]) < 1e-9, `${msg}: ${JSON.stringify(got)} != ${JSON.stringify(want)}`));
const grad = (a, b) => ({ rgb: [{ t: 0, rgb: a }, { t: 1, rgb: b }] });
const p = { rgb: [0.2, 0.5, 1], gradU: 0.5 };
const white = grad([1, 1, 1], [1, 1, 1]);

near(colorAt({ colorOverLifetime: { mode: 'gradient', max: white } }, 0.5, p), [0.2, 0.5, 1],
  '흰 수명 색은 시작 색을 바꾸지 않는다');
near(colorAt({ colorOverLifetime: { mode: 'gradient', max: grad([1, 1, 1], [0, 0.5, 1]) } }, 0.5, p), [0.1, 0.375, 1],
  '그라디언트는 시작 색에 곱한다');
near(colorAt({ colorOverLifetime: { mode: 'two-gradients', min: grad([0, 0, 0], [0, 0, 0]), max: white } }, 0.5, p),
  [0.1, 0.25, 0.5], '두 그라디언트 사이 값도 시작 색에 곱한다');
near(colorAt({}, 0.5, p), [0.2, 0.5, 1], '수명 색이 없으면 시작 색 그대로');
near(colorAt({ colorOverLifetime: { mode: 'gradient', max: { rgb: [] } } }, 0.5, p), [0.2, 0.5, 1],
  '색 키가 없으면 시작 색을 한 번만 쓴다');
console.log('RESULT: ALL PASS');
