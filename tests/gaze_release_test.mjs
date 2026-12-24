// 시선을 놓으면 뼈가 끌기의 원래 위치(OrigLocalPos)로 돌아가고 상호작용 잠금이 풀려야 한다.
// OrigLocalPos 가 골격의 기본 자세와 다른 로비(Zunko_home 은 (0,0), CH0186_home 은 2만큼)에서
// applyEyeFollow 가 기본 자세로 당기면 updateIkDrag 와 평형을 이뤄 ikDrag 가 끝나지 않고,
// 그 뒤로는 말하기도 쓰다듬기도 되지 않는다.
import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const src = fs.readFileSync(path.join(root, 'renderer', 'app.js'), 'utf8').replaceAll('\r\n', '\n');
const fn = (name) => {
  const start = src.indexOf(`\nfunction ${name}(`);
  assert.ok(start > 0, `${name} 을 찾지 못함`);
  return src.slice(start, src.indexOf('\n}\n', start) + 2);
};

// 놓은 순간부터 60fps 로 돌린다. 돌려주는 값: 끌기가 끝난 프레임, 그때의 위치, 10초 뒤의 위치
function release({ setup, rest, from, relSpd }) {
  let now = 1000;
  const bone = { x: from.x, y: from.y, data: setup, setToSetupPose() { this.x = setup.x; this.y = setup.y; } };
  const run = new Function('bone', 'rest', 'relSpd', 'performance', 'clamp', `
    const spine = {}, state = { busy: null }, mouse = {}, lookBone = bone, LOOK_SPEED = 6, LOOK_RADIUS_UNITS = 180;
    let lastEyeFollowT = 0, lastIkT = 0;
    let ikDrag = { bone, kind: 'look', local: true, restLocal: rest, eps2: 0.5, spd: 0.1, relSpd, pressing: false };
    ${fn('applyEyeFollow')} ${fn('updateIkDrag')}
    return () => { applyEyeFollow({ skeleton: {} }); updateIkDrag(); return !ikDrag; };`)(
    bone, rest, relSpd, { now: () => now }, (v, a, b) => Math.min(b, Math.max(a, v)));
  let endedAt = null, at = null;
  for (let i = 0; i < 600; i++) {
    now += 1000 / 60;
    if (run() && endedAt === null) { endedAt = i; at = { x: bone.x, y: bone.y }; }
  }
  return { endedAt, at, final: { x: bone.x, y: bone.y } };
}

let fail = 0;
const cases = {
  '기본 자세와 같은 로비 (CH0358_home)': { setup: { x: 38.213, y: -4.425 }, rest: { x: 38.213, y: -4.425 }, from: { x: -73.8, y: 162.4 }, relSpd: 0.05 },
  '원래 위치가 (0,0) 인 로비 (Zunko_home)': { setup: { x: 26.293, y: 13.525 }, rest: { x: 0, y: 0 }, from: { x: -37.6, y: 87.5 }, relSpd: 0.07 },
  '원래 위치가 조금 다른 로비 (CH0186_home)': { setup: { x: 41.27, y: 36.69 }, rest: { x: 39.25, y: 34.71 }, from: { x: -30, y: 90 }, relSpd: 0.07 },
};
for (const [name, c] of Object.entries(cases)) {
  const r = release(c);
  const near = (a, b, d) => a && Math.hypot(a.x - b.x, a.y - b.y) < d;
  const ok = r.endedAt !== null && r.endedAt < 120 && near(r.at, c.rest, 1) && near(r.final, c.setup, 0.05);
  console.log(`${ok ? 'ok' : 'FAIL'} ${name} ${JSON.stringify(r)}`);
  if (!ok) fail++;
}
process.exit(fail ? 1 : 0);
