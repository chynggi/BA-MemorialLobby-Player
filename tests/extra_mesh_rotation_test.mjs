// 추가 메시의 rot(도, y 위쪽 기준)를 holder 의 회전으로 옮기는지 본다. rot 이 없는 자료는 회전하지 않는다.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert';

const app = fs.readFileSync(path.resolve(import.meta.dirname, '..', 'renderer/app.js'), 'utf8');
const src = /function placeExtraMesh\([\s\S]*?\n}/.exec(app)?.[0];
assert(src, 'placeExtraMesh 가 있어야 한다');
const place = new Function(`${src}; return placeExtraMesh;`)();
const holder = () => ({ position: { set(x, y) { this.x = x; this.y = y; } }, rotation: 0 });
const ref = { x: 10, y: -20 };

const h = holder();
place(h, { pos: [100, 50], rot: 90 }, ref);
assert.deepEqual([h.position.x, h.position.y], [90, -30]);      // 층 뼈의 기본 자세를 뺀다
assert(Math.abs(h.rotation + Math.PI / 2) < 1e-9);

const s = holder();
place(s, { pos: [100, 50] }, null);
assert.deepEqual([s.position.x, s.position.y, s.rotation], [100, -50, 0]);
assert.equal(app.match(/placeExtraMesh\(holder, rec, (boneRef|null)\);/g).length, 4, '두 그리기 경로가 모두 써야 한다');
console.log('extra_mesh_rotation_test: PASS');
