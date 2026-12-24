// 로컬 모드 네트워크 프로브: 실제 main.js 를 열고 60초 남짓 동안 접속하려는 호스트를 모두 적는다.
// 원작자 서버(workers.dev) 요청이 한 번이라도 있으면 실패한다. 그 요청은 기록만 하고 밖으로 내보내지 않는다.
//
// 사용법: npx electron tests/local_mode_probe_main.js       (assets/.local.json 이 있어야 한다)
//   NO_LOCAL=1  대조군. 로컬 모드를 끈다. 요청이 잡혀 FAIL 이 나와야 정상이다.
//   BROKEN_LOCAL=1  .local.json 이 깨진 상태. 실제 파일은 두고 읽는 내용만 바꾼다. 요청 0회로 PASS 여야 한다.
//   HASH=...    여는 로비. 기본값 lobby=CH0358_home&autostart=1
//   WAIT_S=65   관찰 시간. 렌더러가 통계는 45초, 순위는 60초에 요청하므로 60보다 길어야 한다.
const { app, BrowserWindow, session } = require('electron');
const https = require('https');
const fs = require('fs');
const os = require('os');
const path = require('path');

const WAIT_S = Number(process.env.WAIT_S) || 65;
const AUTHOR = /(^|\.)workers\.dev$/;
process.env.HASH ||= 'lobby=CH0358_home&autostart=1';
const LOBBY = /lobby=([^&]+)/.exec(process.env.HASH)?.[1];

// 사용자의 프로필과 단일 실행 잠금을 건드리지 않는다. main.js 가 appData 아래에 userData 를 다시 정한다.
// 저장소 안에 두면 vite 가 프로필 파일을 감시하다 EBUSY 를 낸다.
const profile = path.join(os.tmpdir(), 'ba-local-probe');
fs.rmSync(profile, { recursive: true, force: true });
fs.mkdirSync(profile, { recursive: true });
app.setPath('appData', profile);
// 화면 밖의 창도 계속 그리게 하고, 소리는 끈다
app.commandLine.appendSwitch('disable-features', 'CalculateNativeWinOcclusion');
app.commandLine.appendSwitch('mute-audio');
app.on('browser-window-created', (_e, w) => { w.setPosition(-10000, 0); w.blur(); });

const hosts = new Map();       // "출처 호스트" → { count, url }
const author = [];
function record(from, url) {
  const u = new URL(url);
  if (!/^(https?|wss?):$/.test(u.protocol) || u.hostname === '127.0.0.1') return false;
  const key = `${from} ${u.hostname}`;
  if (!hosts.has(key)) hosts.set(key, { count: 0, url: u.origin + u.pathname });
  hosts.get(key).count++;
  if (!AUTHOR.test(u.hostname)) return false;
  author.push(`${from} ${u.origin}${u.pathname}`);
  return true;
}
for (const name of ['get', 'request']) {
  const orig = https[name];
  https[name] = (...args) => {
    const o = args[0];
    const url = typeof o === 'string' || o instanceof URL ? o : `https://${o.hostname || o.host}${o.path || '/'}`;
    if (record('main', url)) args[0] = 'https://127.0.0.1:9/';   // 닫힌 포트로 돌려 바로 실패하게 한다
    return orig.apply(https, args);
  };
}
app.whenReady().then(() => session.defaultSession.webRequest.onBeforeRequest(
  (details, done) => done({ cancel: record('renderer', details.url) })));

if (process.env.NO_LOCAL === '1') require('../local-assets.js').readLocal = () => null;

if (process.env.BROKEN_LOCAL === '1') {
  const read = fs.readFileSync;
  fs.readFileSync = (file, ...a) => (path.basename(String(file)) === '.local.json' ? '{"schema":1,' : read(file, ...a));
}

const seen = [];
const origLog = console.log.bind(console);
console.log = (...a) => { seen.push(a.join(' ')); origLog(...a); };

function finish(failures) {
  for (const f of failures) origLog('[local] - ' + f);
  origLog(failures.length ? '[local] FAIL' : '[local] PASS');
  // main.js 의 window-all-closed 가 vite 를 끈 다음에 끝낸다
  app.on('window-all-closed', () => app.exit(failures.length ? 1 : 0));
  for (const w of BrowserWindow.getAllWindows()) w.destroy();
}

require('../main.js');

app.once('web-contents-created', (_e, wc) => wc.once('did-finish-load', async () => {
  // 예전에 통계에 동의하고 보내지 못한 기록이 남은 사용자를 재현한다
  const state = await wc.executeJavaScript(`(() => {
    localStorage.setItem('ba_stats_optin', '1');
    localStorage.setItem('ba_install_id', 'probe');
    localStorage.setItem('ba_stats_pending', JSON.stringify({ dates: { '2000-01-01': { Hanako_home: { views: 1, seconds: 1 } } } }));
    return { localMode: window.ba?.localMode, lang: navigator.language };
  })()`);
  await new Promise((r) => setTimeout(r, WAIT_S * 1000));
  Object.assign(state, await wc.executeJavaScript(`({
    lastLobby: localStorage.getItem('ba_lastLobby'), uiLang: document.documentElement.lang,
  })`));
  origLog('[local] 상태:', JSON.stringify(state));
  origLog(`[local] ${WAIT_S}초 동안 접속하려 한 외부 호스트 ${hosts.size}곳`);
  for (const [key, v] of hosts) origLog(`[local]   ${key} ${v.count}회 (처음: ${v.url})`);

  const failures = [];
  if (state.localMode !== true) failures.push(`window.ba.localMode 가 ${state.localMode}`);
  if (author.length) failures.push(`원작자 서버 요청 ${author.length}회: ${[...new Set(author)].join(', ')}`);
  if (state.lastLobby !== LOBBY) failures.push(`${LOBBY} 를 불러오지 못함 (마지막 로비 ${state.lastLobby})`);
  const errors = seen.filter((l) => /Uncaught|TypeError|ReferenceError|Executing inline script violates/.test(l));
  for (const e of new Set(errors)) failures.push('콘솔 오류: ' + e.slice(0, 200));
  finish(failures);
}));
