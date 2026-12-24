// local-assets.js: 로컬 모드 판정 (메인 프로세스용, electron 의존 없음)
// tools/local_assets/build.py 가 남기는 assets/.local.json 이 있으면 플레이어는
// 직접 변환한 에셋만 쓰고 원작자 서버에 접속하지 않는다.
'use strict';
const fs = require('fs');
const path = require('path');

// tables.py 가 kr_voice_missing 알림에 적는 말. 콜라보 학생("일본어 음성만 제공")과 구별한다.
const NOT_IN_GLOBAL = '아직 글로벌 서버 데이터에 없음';

// 표식 파일의 내용. 파일이 없을 때만 null(기존 클라우드 동작)이다.
// 있는데 읽지 못하면(깨짐, 잠김, 권한) 내용을 모르는 로컬 모드 {} 로 둔다. 클라우드로 돌아가면 변환한 에셋을 덮어쓴다.
function readLocal(assetsDir) {
  const file = path.join(assetsDir, '.local.json');
  try {
    const local = JSON.parse(fs.readFileSync(file, 'utf-8'));
    if (!local || typeof local !== 'object' || Array.isArray(local)) throw new Error('객체가 아님');
    return local;
  } catch (e) {
    if (e.code === 'ENOENT') return null;
    console.warn(`[local] ${file} 을 읽지 못했습니다. 로컬 모드는 유지합니다:`, e.message);
    return {};
  }
}

// check-assets 응답. 내려받을 것이 없으므로 패키지 목록도 없다.
function localAssetInfo(local) {
  return {
    local: true,
    localVersion: local.rawVersion ?? null,   // 표식을 읽지 못했으면 null
    convertedAt: local.convertedAt ?? null,
    warnings: local.warnings?.length || 0,
    // 일본 서버에만 있는 로비("일섭 한정 캐릭터 표시" 를 끄면 숨긴다)
    jpOnly: (local.warnings || []).filter((w) => w.code === 'kr_voice_missing' && w.detail?.endsWith(NOT_IN_GLOBAL)).map((w) => w.lobby),
    hasAssets: true,
    remoteVersion: null,
    needsDownload: false,
    needsDownloadPacks: [],
    bootPacks: [],
    needsBootDownload: false,
    packages: null,
    lobbies: null,
    installed: {},
  };
}

// 로비 본체의 skel, atlas, png 가 모두 있는가. png 이름은 atlas 가 있는 폴더 기준이다.
function lobbyReady(assetsDir, lobby) {
  try {
    const index = JSON.parse(fs.readFileSync(path.join(assetsDir, 'data', 'lobby_index.json'), 'utf-8'));
    if (!Object.hasOwn(index, lobby)) return false;
    const { skel, atlas, png } = index[lobby];
    const files = [skel, atlas, ...png.map((name) => path.join(path.dirname(atlas), name))];
    return files.every((rel) => fs.statSync(path.join(assetsDir, 'spine', lobby, rel)).isFile());
  } catch { return false; }
}

module.exports = { readLocal, localAssetInfo, lobbyReady, NOT_IN_GLOBAL };
