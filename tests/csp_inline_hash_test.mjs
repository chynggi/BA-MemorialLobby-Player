// csp_inline_hash_test.mjs: CSP 에 넣는 인라인 스크립트 해시가 브라우저의 계산과 같은가 (Node, 네트워크 없음)
//   node tests/csp_inline_hash_test.mjs
// HTML 파서는 CRLF 를 LF 로 바꾼 뒤 해시를 낸다. Windows 체크아웃(autocrlf)의 index.html 은 CRLF 라서
// 원문을 그대로 해시하면 인라인 스크립트가 모두 막힌다.
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { loadConfigFromFile } from 'vite';

const root = path.resolve(import.meta.dirname, '..');
const { config } = await loadConfigFromFile({ command: 'serve', mode: 'development' }, path.join(root, 'vite.config.js'), root, 'silent');
const inject = config.plugins.find((p) => p.name === 'inject-csp-hashes').transformIndexHtml.handler;

let pass = 0, fail = 0;
const eq = (got, want, msg) => {
  if (got === want) { pass++; console.log('  OK   ' + msg); }
  else { fail++; console.log(`  FAIL ${msg}\n       결과 ${got}\n       기대 ${want}`); }
};
const csp = (html) => inject(html).split('\n')[0].trim();

const body = '\n  const a = 1;\n  const b = 2;\n';
const page = `__CSP_SCRIPT_SRC__\n<script>${body}</script>\n<script src="x.js"></script>\n`;
const browser = (text) => `'sha256-${createHash('sha256').update(text, 'utf8').digest('base64')}'`;
eq(csp(page), browser(body), 'LF 원문: 스크립트 내용 그대로의 해시');
eq(csp(page), "'sha256-i54L6+zqPniV5H4dmpvTpY0dxhDgfy3PCdcYJo/EpiI='", 'LF 원문: 값이 예전과 같다(고정값)');
eq(csp(page.replaceAll('\n', '\r\n')), browser(body), 'CRLF 원문: LF 로 바꾼 내용의 해시');

const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8').replaceAll('\r\n', '\n');
const pick = (text) => inject(text).match(/script-src 'self' file: ([^;]*);/)[1];
eq(pick(html.replaceAll('\n', '\r\n')), pick(html), 'index.html: 줄바꿈이 달라도 해시 목록이 같다');
eq(pick(html).split(' ').length, 2, 'index.html: 인라인 스크립트는 두 개다');

console.log(`csp_inline_hash_test: ${pass} pass / ${fail} fail`);
process.exit(fail ? 1 : 0);
