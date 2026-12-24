// Windows 의 vite 는 기본으로 출력에 색 코드를 넣는다("Local" 과 ":" 사이에도 들어간다). NO_COLOR 를 주면 넣지 않는다.
// 색 코드가 있어도 준비 신호를 읽어야 한다. 못 읽으면 npm start 마다 창이 20초 늦게 뜬다.
import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { EventEmitter } from 'node:events';
import { fileURLToPath } from 'node:url';

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const src = fs.readFileSync(path.join(root, 'main.js'), 'utf8').replaceAll('\r\n', '\n');
const start = src.indexOf('async function startVite()');
const body = src.slice(start, src.indexOf('\n}\n', start) + 2);
assert.ok(start > 0 && body.length > 100, 'startVite 를 찾지 못함');

const ESC = '\x1b[';
const lines = {
  '색 없음': '  ➜  Local:   http://127.0.0.1:5173/\n',
  'Windows 의 색 출력': `  ${ESC}32m➜${ESC}39m  ${ESC}1mLocal${ESC}22m:   ${ESC}36mhttp://127.0.0.1:${ESC}1m5173${ESC}22m/${ESC}39m\n`,
};
let fail = 0;
for (const [name, line] of Object.entries(lines)) {
  const child = Object.assign(new EventEmitter(), { stdout: new EventEmitter(), stderr: new EventEmitter() });
  let probes = 0;
  const startVite = new Function('probeDevUrl', 'spawn', 'findNode', 'path', '__dirname', 'console', 'quitting',
    `let vite = null;\n${body}\nreturn startVite;`)(
    async () => probes++ > 0,      // 처음에는 서버가 없고, 띄운 뒤에는 있다
    () => { setTimeout(() => child.stdout.emit('data', Buffer.from(line)), 10); return child; },
    () => 'node', path, root, { log() {}, error() {} }, false);
  const ready = await Promise.race([startVite().then(() => true), new Promise((r) => setTimeout(() => r(false), 500))]);
  console.log(`${ready ? 'ok' : 'FAIL'} ${name}`);
  if (!ready) fail++;
}
process.exit(fail ? 1 : 0);
