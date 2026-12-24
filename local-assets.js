// local-assets.js: 로컬 모드 판정 (메인 프로세스용, electron 의존 없음)
// tools/local_assets/build.py 가 남기는 assets/.local.json 이 있으면 플레이어는
// 직접 변환한 에셋만 쓰고 원작자 서버에 접속하지 않는다.
'use strict';
const fs = require('fs');
const path = require('path');

// 표식 파일의 내용. 없거나 읽을 수 없으면 null(기존 클라우드 동작)이다.
function readLocal(assetsDir) {
  const file = path.join(assetsDir, '.local.json');
  try {
    const local = JSON.parse(fs.readFileSync(file, 'utf-8'));
    if (!local || typeof local !== 'object') throw new Error('객체가 아님');
    return local;
  } catch (e) {
    if (e.code !== 'ENOENT') console.warn(`[local] ${file} 을 읽지 못해 로컬 모드를 쓰지 않습니다:`, e.message);
    return null;
  }
}

// check-assets 응답. 내려받을 것이 없으므로 패키지 목록도 없다.
function localAssetInfo(local) {
  return {
    local: true,
    localVersion: local.rawVersion,
    convertedAt: local.convertedAt,
    warnings: local.warnings?.length || 0,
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

module.exports = { readLocal, localAssetInfo, lobbyReady };
