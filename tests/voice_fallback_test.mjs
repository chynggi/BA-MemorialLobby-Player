// 한국어 음성이 없는 대사: 변환기가 적어 둔 것은 처음부터 일본어 파일을 고르고, 영상 내보내기도 일본어로 대신한다.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert';

const app = fs.readFileSync(path.resolve(import.meta.dirname, '..', 'renderer/app.js'), 'utf8');
const grab = (name) => new RegExp(`(async )?function ${name}\\([\\s\\S]*?\\n}`).exec(app)[0];

const urls = (lang, missing) => new Function('voiceLang', 'krMissing', 'assetUrl', 'audioExt',
  `${grab('voiceUrl')}; return voiceUrl;`)(lang, new Set(missing), (u) => u, 'ogg');
assert.equal(urls('kr', [])('JP_X', 'x_1'), 'assets/voice/KR_X/x_1.ogg');
assert.equal(urls('kr', ['x_1'])('JP_X', 'x_1'), 'assets/voice/JP_X/x_1.ogg');
assert.equal(urls('kr', ['x_1'])('JP_X', 'x_2'), 'assets/voice/KR_X/x_2.ogg');
assert.equal(urls('jp', [])('JP_X', 'x_1'), 'assets/voice/JP_X/x_1.ogg');
assert(/krMissing = new Set\(sch\?\.krMissing/.test(app), '로비를 바꿀 때 목록도 바꾼다');

// 섞기: 목록에 없던 파일이 없어도 일본어로 한 번 더 찾는다
async function mix(lang, exists) {
  const asked = [], started = [];
  class Offline {
    constructor(ch, total) { this.total = total; }
    async decodeAudioData(b) { return b; }
    createBufferSource() { return { connect() {}, start(t) { started.push([this.buffer, t]); } }; }
    async startRendering() { return { length: 1, numberOfChannels: 1, getChannelData: () => new Float32Array(1) }; }
  }
  const fetchRetry = async (url) => {
    asked.push(url);
    if (!exists(url)) throw new Error('404');
    return { arrayBuffer: async () => url };
  };
  const fn = new Function('OfflineAudioContext', 'fetchRetry', 'voiceUrl', 'withAudioExt', 'assetUrl', 'voiceLang',
    'currentLobbyVoiceFolder', 'console', `${grab('mixVoicePcm')}; return mixVoicePcm;`)(
    Offline, fetchRetry, urls(lang, []), (u) => u, (u) => u, lang, 'JP_X', { warn() {} });
  await fn([{ start: 0.5, voiceId: 'X_1' }], 3);
  return { asked, started };
}
const jp = 'assets/voice/JP_X/x_1.ogg', kr = 'assets/voice/KR_X/x_1.ogg';
assert.deepEqual((await mix('kr', (u) => u === jp)).started, [[jp, 0.5]]);
assert.deepEqual((await mix('kr', () => true)), { asked: [kr], started: [[kr, 0.5]] });
assert.deepEqual((await mix('jp', () => false)), { asked: [jp], started: [] });
console.log('voice_fallback_test: PASS');
