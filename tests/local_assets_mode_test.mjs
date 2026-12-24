// local_assets_mode_test.mjs: 로컬 모드(assets/.local.json) 판정과 렌더러 분기 (Node, 네트워크 없음)
//   node tests/local_assets_mode_test.mjs
// 렌더러 함수는 app.js 에서 그대로 잘라 와 가짜 window/localStorage/fetch 로 실행한다.
// 실제 main.js 와 창을 여는 검사는 tests/local_mode_probe_main.js 가 맡는다.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';

const root = path.resolve(import.meta.dirname, '..');
const { readLocal, localAssetInfo, lobbyReady, NOT_IN_GLOBAL } = createRequire(import.meta.url)('../local-assets.js');
const appjs = fs.readFileSync(path.join(root, 'renderer/app.js'), 'utf8').replaceAll('\r\n', '\n');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');

let pass = 0, fail = 0;
const eq = (got, want, msg) => {
  const a = JSON.stringify(got), b = JSON.stringify(want);
  if (a === b) { pass++; console.log('  OK   ' + msg); }
  else { fail++; console.log(`  FAIL ${msg}\n       결과 ${a}\n       기대 ${b}`); }
};

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ba-local-'));
const put = (rel, text = 'x') => {
  const p = path.join(tmp, rel);
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, text);
  return p;
};

try {
  console.log('[1] readLocal');
  const warnings = [];
  const origWarn = console.warn;
  console.warn = (...a) => warnings.push(a.join(' '));
  try {
    eq(readLocal(tmp), null, '.local.json 이 없으면 null');
    eq(warnings.length, 0, '파일이 없는 것은 평소 상태이므로 경고하지 않는다');
    put('.local.json', '{"schema":1,');
    // 표식이 있는데 못 읽을 때 클라우드로 돌아가면 변환한 에셋을 덮어쓴다. 로컬 모드를 유지해야 한다
    eq([readLocal(tmp), warnings.length], [{}, 1], '깨진 JSON: 빈 객체(로컬 모드)와 경고');
    for (const text of ['null', '3', '[]', '']) {
      put('.local.json', text);
      warnings.length = 0;
      eq([readLocal(tmp), warnings.length], [{}, 1], `객체가 아닌 내용 ${JSON.stringify(text)}: 빈 객체와 경고`);
    }
    const read = fs.readFileSync;
    for (const code of ['EBUSY', 'EPERM', 'EACCES']) {
      fs.readFileSync = () => { throw Object.assign(new Error(code), { code }); };
      warnings.length = 0;
      try { eq([readLocal(tmp), warnings.length], [{}, 1], `${code}(잠김, 권한): 빈 객체와 경고`); }
      finally { fs.readFileSync = read; }
    }
  } finally { console.warn = origWarn; }

  const local = {
    schema: 1, rawVersion: '1.76.488433', convertedAt: '2026-12-24T14:40:18+09:00',
    lobbies: ['CH0358_home'], warnings: [{ lobby: '', code: 'a', detail: '' }, { lobby: 'CH0358_home', code: 'b', detail: '' }],
  };
  put('.local.json', JSON.stringify(local));
  eq(readLocal(tmp), local, '정상 파일은 내용을 그대로 돌려준다');

  console.log('[2] localAssetInfo');
  const info = localAssetInfo(local);
  for (const [k, v] of Object.entries({
    needsDownload: false, needsBootDownload: false, needsDownloadPacks: [], bootPacks: [],
    packages: null, lobbies: null, remoteVersion: null, local: true, localVersion: '1.76.488433',
    convertedAt: '2026-12-24T14:40:18+09:00', warnings: 2,
  })) eq(info[k], v, `${k} = ${JSON.stringify(v)}`);
  const unknown = localAssetInfo({});
  eq([unknown.local, unknown.localVersion, unknown.convertedAt, unknown.warnings, unknown.jpOnly, unknown.needsDownload], [true, null, null, 0, [], false],
    '읽지 못한 표식: 버전과 시각은 null, 나머지는 로컬 모드 그대로');
  const kr = (lobby, detail, code = 'kr_voice_missing') => ({ lobby, code, detail });
  eq(localAssetInfo({ warnings: [
    kr('CH0358_home', 'KR_CH0358.zip 없음: 아직 글로벌 서버 데이터에 없음'),
    kr('CH9999_home', 'KR_CH9999.zip 없음: 일본어 음성만 제공'),
    kr('Hanako_home', 'hanako_memoriallobby_1.ogg'),
    kr('', '글로벌판 원본(gl_raw_dir)을 지정하지 않아 한국어 음성이 없습니다'),
    kr('Aru_home', '아직 글로벌 서버 데이터에 없음', 'bgm_missing'),
    { lobby: 'Aru_home', code: 'kr_voice_missing' },
  ] }).jpOnly, ['CH0358_home'], 'jpOnly: 글로벌 서버에 아직 없는 로비만. 콜라보, 대사 몇 줄 누락, 다른 경고는 아니다');
  eq(fs.readFileSync(path.join(root, 'tools/local_assets/tables.py'), 'utf8').split(NOT_IN_GLOBAL).length, 2,
    'jpOnly 를 가르는 문구가 변환기(tables.py)에 그대로 있다');

  console.log('[3] lobbyReady');
  put('data/lobby_index.json', JSON.stringify({
    CH0358_home: { skel: './CH0358_home.skel', atlas: './CH0358_home.atlas', png: ['CH0358_home.png', 'CH0358_home_2.png'] },
    Aru_home: { skel: 'Aru_home/Aru_home.skel', atlas: 'Aru_home/Aru_home.atlas', png: ['Aru_home.png'] },
    OnlyScene_home: { scene: { skel: 'a.skel', atlas: 'a.atlas', png: ['a.png'] } },
  }));
  for (const f of ['CH0358_home.skel', 'CH0358_home.atlas', 'CH0358_home.png']) put(`spine/CH0358_home/${f}`);
  eq(lobbyReady(tmp, 'CH0358_home'), false, 'png 한 장이 없으면 false');
  const page2 = put('spine/CH0358_home/CH0358_home_2.png');
  eq(lobbyReady(tmp, 'CH0358_home'), true, 'skel, atlas, png 가 모두 있으면 true');
  fs.rmSync(page2); fs.mkdirSync(page2);
  eq(lobbyReady(tmp, 'CH0358_home'), false, '같은 이름의 폴더는 파일로 치지 않는다');
  for (const f of ['Aru_home.skel', 'Aru_home.atlas', 'Aru_home.png']) put(`spine/Aru_home/Aru_home/${f}`);
  eq(lobbyReady(tmp, 'Aru_home'), true, 'png 는 atlas 가 있는 폴더에서 찾는다 (Aru_home/Aru_home)');
  eq(lobbyReady(tmp, 'OnlyScene_home'), false, '본체 skel 이 없는 항목은 false');
  eq(lobbyReady(tmp, '../x'), false, '목록에 없는 이름(../x)은 false');
  eq(lobbyReady(tmp, 'constructor'), false, 'Object 의 기본 속성 이름은 로비가 아니다');
  fs.rmSync(path.join(tmp, 'data'), { recursive: true });
  eq(lobbyReady(tmp, 'CH0358_home'), false, 'lobby_index.json 이 없으면 false');
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}

// ---- app.js 함수를 이름으로 잘라 온다(최상위 함수는 줄 첫 칸의 } 로 끝난다) ----
const fn = (name) => {
  const m = appjs.match(new RegExp(`^(?:async )?function ${name}\\(`, 'm'));
  if (!m) throw new Error(`app.js 에서 ${name} 을 찾지 못함`);
  return appjs.slice(m.index, appjs.indexOf('\n}\n', m.index) + 2);
};
const LOCAL = { localMode: true }, CLOUD = { localMode: false };
function sandbox(names, { ba, saved = {}, ...extra }) {
  const store = { ...saved };
  const ctx = vm.createContext({
    window: { ba }, location: { hash: '', search: '' }, console,
    localStorage: { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } },
    ...extra,
  });
  vm.runInContext(names.map(fn).join('\n'), ctx);
  return ctx;
}

console.log('[4] 저장된 언어가 없을 때의 기본 언어');
{
  const lang = (ba, language, saved) => sandbox(['langParamToMode', 'fromUrlLang', 'detectUiLang'], {
    ba, saved, navigator: { language }, I18N_UI: { tw: 'zh-TW', jp: 'ja', cn: 'zh-CN', en: 'en', kr: 'ko' },
  }).detectUiLang();
  eq(['ko-KR', 'ja-JP', 'en-US', 'zh-TW', 'fr'].map((l) => lang(LOCAL, l)), ['kr', 'jp', 'jp', 'jp', 'jp'],
    '로컬 모드: ko 는 kr, ja 는 jp, 나머지는 jp');
  eq(['ko-KR', 'ja-JP', 'en-US', 'zh-TW', 'fr'].map((l) => lang(CLOUD, l)), ['kr', 'jp', 'en', 'tw', 'en'],
    '로컬 모드가 아니면 예전과 같다');
  eq(lang(LOCAL, 'ko-KR', { ba_lang: 'tw' }), 'tw', '저장된 선택이 항상 이긴다');
}

console.log('[5] 순위와 통계는 요청을 보내지 않는다');
{
  const run = async (ba) => {
    const calls = [];
    const yesterday = { dates: { '2000-01-01': { Hanako_home: { views: 1, seconds: 9 } } } };
    const ctx = sandbox(['statsEnabled', 'statsInstallId', 'statsLocalDate', 'statsLoadPending', 'statsSavePending',
      'statsShardUrl', 'statsMergeTops', 'statsFlush', 'statsFetchTop'], {
      ba,
      saved: { ba_stats_optin: '1', ba_install_id: 'id-test', ba_stats_pending: JSON.stringify(yesterday) },
      STATS_URL: 'https://stats.test', STATS_URLS: ['https://stats.test'], _statsTop: null,
      navigator: { sendBeacon: (u) => { calls.push('beacon ' + u); return true; } }, Blob,
      fetch: async (u) => { calls.push('fetch ' + u); return { ok: true, json: async () => ({ top: [] }) }; },
    });
    await ctx.statsFlush(false);
    ctx.localStorage.setItem('ba_stats_pending', JSON.stringify(yesterday));
    await ctx.statsFlush(true);
    const top = await ctx.statsFetchTop(30, true);
    return { calls, byLobby: top.byLobby, enabled: ctx.statsEnabled() };
  };
  eq(await run(LOCAL), { calls: [], byLobby: {}, enabled: false }, '로컬 모드: 동의한 기록이 있어도 0회');
  eq((await run(CLOUD)).calls.length, 3, '대조군: 로컬 모드가 아니면 fetch, beacon, 순위 요청이 모두 나간다');
}

console.log('[6] 글꼴');
{
  const run = async (ba) => {
    const files = [];
    const ctx = sandbox(['loadGameFonts'], {
      ba, assetUrl: (p) => p, document: { fonts: { add() {} } },
      FontFace: class { constructor(family, src) { files.push(src.match(/fonts\/([^']+)/)[1]); } async load() {} },
    });
    await ctx.loadGameFonts();
    return files.sort();
  };
  eq(await run(LOCAL), ['BA-GyeonggiTitle-Bold.ttf', 'BA-GyeonggiTitle-Medium.ttf', 'BA-NotoSans-Regular.ttf',
    'BA-NotoSansTC-Medium.otf', 'BA-ShinMGoUpr-DeBold.otf', 'BA-ShinMGoUpr-Medium.otf'],
  '로컬 모드: 변환한 인게임 글꼴을 읽고 만들지 않는 맑은 고딕, NotoSansKR 은 요청하지 않는다');
  eq(await run(CLOUD), ['BA-MalgunGothic.ttf', 'BA-NotoSans-Regular.ttf', 'BA-NotoSansKR-Regular.otf', 'BA-NotoSansTC-Medium.otf'],
    '로컬 모드가 아니면 예전과 같은 네 파일');
  const ctx = sandbox(['uiFontFor', 'balloonFont'], { ba: LOCAL });
  const css = (lang) => html.match(new RegExp(`#chatDialog\\[data-lang="${lang}"\\] \\{ --chatFont: ([^;]+);`))[1];
  for (const [lang, font] of [['kr', "'BA GyeonggiTitle'"], ['jp', "'BA ShinMGoUpr'"]]) {
    for (const [where, stack] of [['화면', ctx.uiFontFor(lang)], ['내보내기 말풍선', ctx.balloonFont(lang)], ['말풍선 CSS', css(lang)]]) {
      const names = stack.split(',').map((s) => s.trim());
      eq(names.slice(0, 2), [font, "'BA MalgunGothic'"], `${lang} ${where}: ${font} 다음에 기존 대체 글꼴`);
    }
  }
}

console.log('[7] 로비 파일 확인과 이름표가 없는 새 로비');
{
  const asked = [];
  const ctx = sandbox(['ensureLobbyAssets'], {
    ba: { localMode: true, ensureLobby: async (p) => { asked.push(p.lobby); return { ok: p.lobby === 'A' }; } },
    _assetInfo: { packages: null, lobbies: null },
  });
  eq([await ctx.ensureLobbyAssets('A'), await ctx.ensureLobbyAssets('B')], [true, false], '메인의 확인 결과를 그대로 돌려준다');
  eq(asked, ['A', 'B'], '패키지 목록이 없어도 메인에 물어본다');

  const list = sandbox(['prettyName', 'lobbyGroupInfo', 'studentForLobby', 'langField', 'lobbyDisplayName', 'studentDisplay', 'buildSidebarGroups', 'i18nTag'], {
    ba: LOCAL, ORDER: ['CH0999_home'], LOBBY_INDEX: { CH0999_home: {} }, STUDENTS: {}, LOBBY_NAMES: {},
    langMode: 'kr', uiLang: 'kr', LANG_MODES: [['kr', '한', 'name_kr']], I18N_UI: { kr: 'ko' }, t: (k) => k,
    _lobbyNamesFor: 0, _lobbyNamesLower: null, _lobbyIndexLowerFor: null, _lobbyIndexLower: null,
  });
  eq(list.buildSidebarGroups().map((g) => [g.display, g.children.map((c) => c.key)]), [['CH0999', ['CH0999_home']]],
    '표에 없는 로비는 코드명으로 목록에 나온다');
}

console.log('[8] 설정 화면의 변환 정보');
{
  const dict = JSON.parse(fs.readFileSync(path.join(root, 'assets/ui/ui_i18n.json'), 'utf8')).ko;
  const show = (info) => sandbox(['localSummaryHtml', 'escapeHtml', 'i18nTag'], {
    uiLang: 'kr', I18N_UI: { kr: 'ko' }, t: (k, p = {}) => Object.entries(p).reduce((s, [n, v]) => s.replace(`{${n}}`, v), dict[k] ?? k),
  }).localSummaryHtml(info).split('<br>');
  eq(show({ localVersion: '1.76.488433', convertedAt: '2026-12-24T14:40:18+09:00', warnings: 2 }).map((s) => s.split(':')[0]),
    ['원본 버전', '변환 시각', '변환 알림'], '버전, 시각, 알림 수를 보여 준다');
  eq(show({ localVersion: null, convertedAt: null, warnings: 0 }), ['원본 버전: 알 수 없음', '변환 시각: 알 수 없음'],
    '모르는 값은 "알 수 없음" 이고, 셀 수 없는 알림 수는 적지 않는다');
}

console.log('[9] 일섭 한정 캐릭터 표시를 껐을 때');
{
  const keep = (assetInfo, ...keys) => sandbox(['groupHasKrVoice'], { _assetInfo: assetInfo, _krVoiceFor: null, _krVoiceCores: null })
    .groupHasKrVoice({ core: 'x', children: keys.map((key) => ({ key })) });
  const info = { packages: null, jpOnly: ['CH0358_home'] };
  eq(keep(info, 'CH0358_home'), false, '로컬 모드: 일본 서버에만 있는 학생은 숨긴다');
  eq(keep(info, 'CH9999_home'), true, '로컬 모드: 콜라보 학생은 남긴다');
  eq(keep(info, 'CH0358_home', 'Hanako_home'), true, '로컬 모드: 의상 중 하나라도 글로벌에 있으면 남긴다');
  eq([keep({ packages: { 'voice/KR_X': {} } }, 'a'), keep({ packages: { 'voice/JP_X': {} } }, 'a'), keep(null, 'a')], [true, false, true],
    '로컬 모드가 아니면 예전처럼 패키지 목록으로 정한다');
}

console.log(`local_assets_mode_test: ${pass} pass / ${fail} fail`);
process.exit(fail ? 1 : 0);
