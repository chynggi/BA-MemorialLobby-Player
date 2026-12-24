// local_mode_handlers_test.mjs: 로컬 모드에서 main.js 의 에셋 처리기가 디스크와 네트워크를 건드리지 않는가
//   node tests/local_mode_handlers_test.mjs
// 가짜 electron 으로 실제 main.js 를 불러 등록된 처리기를 직접 부른다. 에셋 폴더는 임시 폴더다.
// 클라우드로 쓰던 폴더에 변환했을 때처럼 .installed.json 에 core 가 남은 상태를 재현한다.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import https from 'node:https';
import Module, { createRequire } from 'node:module';

const root = path.resolve(import.meta.dirname, '..');
const require = createRequire(import.meta.url);
let pass = 0, fail = 0;
const eq = (got, want, msg) => {
  const a = JSON.stringify(got), b = JSON.stringify(want);
  if (a === b) { pass++; console.log('  OK   ' + msg); }
  else { fail++; console.log(`  FAIL ${msg}\n       결과 ${a}\n       기대 ${b}`); }
};

let userData, handlers, calls;
const electron = {
  app: {
    isPackaged: true, name: '', on() {}, quit() {}, setPath() {}, getPath: () => userData, getLocale: () => 'ko',
    requestSingleInstanceLock: () => true, whenReady: () => new Promise(() => {}), commandLine: { appendSwitch() {} },
  },
  ipcMain: { handle: (name, fn) => { handlers[name] = fn; }, on() {} },
  Menu: { setApplicationMenu() {}, buildFromTemplate() {} },
  protocol: { registerSchemesAsPrivileged() {} },
  BrowserWindow: class {}, dialog: {}, screen: {}, net: {}, shell: {}, powerMonitor: {}, Notification: class {}, Tray: class {}, nativeImage: {},
};
const load = Module._load;
Module._load = (name, ...rest) => (name === 'electron' ? electron : load(name, ...rest));
https.get = (url) => { calls.push(String(url)); throw new Error('시험: 네트워크 차단'); };

const FILES = {
  'data/lobby_index.json': JSON.stringify({ CH0358_home: { skel: 'a.skel', atlas: 'a.atlas', png: ['a.png'] } }),
  'data/lobby_bgm_mapping.csv': 'id,name,cid,x,bgm_filename\n1,Hanako,1,,Theme_01.ogg\n',
  '.installed.json': JSON.stringify({ core: 'x', 'lobby/Aru_home': 'x' }),
  'spine/CH0358_home/a.skel': 'skel', 'spine/CH0358_home/a.atlas': 'atlas', 'spine/CH0358_home/a.png': 'png',
  'spine/Aru_home/b.skel': 'skel', 'voice/JP_CH0358/v.ogg': 'ogg', 'bgm/Theme_99.ogg': 'ogg', 'students/a.webp': 'webp',
};
const temps = [];
function start(marker) {
  userData = fs.mkdtempSync(path.join(os.tmpdir(), 'ba-handlers-'));
  temps.push(userData);
  const files = marker === null ? FILES : { ...FILES, '.local.json': marker };
  for (const [rel, text] of Object.entries(files)) {
    const p = path.join(userData, 'assets', rel);
    fs.mkdirSync(path.dirname(p), { recursive: true });
    fs.writeFileSync(p, text);
  }
  handlers = {}; calls = [];
  for (const f of ['main.js', 'wallpaper.js', 'tray.js', 'main-i18n.js']) delete require.cache[path.join(root, f)];
  require('../main.js');
}
// 상대 경로 → 내용. 파일이 새로 생기거나 바뀌거나 지워지면 달라진다
const tree = (dir = path.join(userData, 'assets')) => Object.fromEntries(fs.readdirSync(dir, { recursive: true, withFileTypes: true })
  .filter((e) => e.isFile()).map((e) => path.join(e.parentPath, e.name)).sort()
  .map((p) => [path.relative(dir, p).replaceAll('\\', '/'), fs.readFileSync(p, 'utf8')]));

const packages = { core: { sha256: 'new' }, 'lobby/CH0358_home': { sha256: 'new' } };
const event = { sender: { id: 1, isDestroyed: () => true } };
const REQUESTS = {
  'check-assets': [{ voice: 'jp' }],
  'download-assets': [{ version: '1.0.0', packages }],
  'ensure-lobby': [{ lobby: 'CH0358_home', version: '1.0.0', packages, lobbies: {} }],
  'assets-repair': [['lobby/Aru_home']],
  'assets-clean-orphans': [],
  'assets-clean-bgm': [],
  'assets-manage-delete': [['lobby/Aru_home']],
  'assets-manage-list': [],
  'assets-verify': [],
  'lobby-list': [],
  'intro-media': [],
};
const REFUSED = { ok: false, error: 'local_mode' };

const warn = console.warn, error = console.error;
console.warn = console.error = () => {};
try {
  const good = JSON.stringify({ schema: 1, rawVersion: '1.76.488433', convertedAt: '2026-12-24T14:40:18+09:00', warnings: [] });
  for (const [name, marker] of [['정상 .local.json', good], ['깨진 .local.json', '{"schema":1,']]) {
    console.log(`[로컬] ${name}`);
    start(marker);
    const before = tree(), got = {};
    for (const [channel, args] of Object.entries(REQUESTS)) got[channel] = await handlers[channel](event, ...args).catch((e) => 'ERR ' + e.message);
    eq(calls, [], '네트워크 요청 0회');
    const after = tree();
    eq(Object.keys({ ...before, ...after }).filter((k) => before[k] !== after[k]), [], '에셋 폴더의 파일이 하나도 바뀌지 않는다');
    for (const channel of ['download-assets', 'assets-repair', 'assets-clean-orphans', 'assets-clean-bgm', 'assets-manage-delete']) {
      eq(got[channel], REFUSED, `${channel}: 거절한다`);
    }
    eq([got['check-assets'].local, got['ensure-lobby'].ok], [true, true], '로컬 정보와 로비 확인은 답한다');
  }

  console.log('[로컬] 표식을 다시 읽을 수 있게 되면');
  const marker = path.join(userData, 'assets', '.local.json');
  const version = async () => (await handlers['check-assets'](event)).localVersion;
  eq(await version(), null, '읽을 수 없는 동안에는 버전을 모른다');
  fs.writeFileSync(marker, good);
  eq(await version(), '1.76.488433', '새 내용을 쓴다');
  fs.writeFileSync(marker, '{');
  eq(await version(), '1.76.488433', '다시 읽을 수 없게 되면 마지막으로 읽은 내용을 유지한다');

  console.log('[대조군] .local.json 이 없으면 같은 요청이 실제로 지우고 접속한다');
  start(null);
  await handlers['check-assets'](event);
  eq(calls.length > 0, true, 'check-assets 는 서버에 묻는다');
  await handlers['assets-clean-orphans'](event);
  eq('spine/CH0358_home/a.skel' in tree(), false, 'assets-clean-orphans 는 목록에 없는 로비를 지운다');
  await handlers['assets-clean-bgm'](event);
  eq('bgm/Theme_99.ogg' in tree(), false, 'assets-clean-bgm 은 쓰지 않는 곡을 지운다');
  await handlers['assets-manage-delete'](event, ['lobby/Aru_home']);
  eq('spine/Aru_home/b.skel' in tree(), false, 'assets-manage-delete 는 로비를 지운다');
} finally {
  console.warn = warn; console.error = error;
  for (const t of temps) fs.rmSync(t, { recursive: true, force: true });
}
console.log(`local_mode_handlers_test: ${pass} pass / ${fail} fail`);
process.exit(fail ? 1 : 0);
