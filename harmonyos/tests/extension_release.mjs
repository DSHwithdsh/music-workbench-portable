import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
const require = createRequire(import.meta.url);
const { PACKAGE_FILE, pluginRelease, findPlugin, assetLocation, checkAsset, checkSidecar } =
  require(resolve(process.argv[2], 'ExtensionRelease.js'));
const { expectedPackage, verifyPackage } = require(resolve(process.argv[2], 'Extension.js'));
const sha = b => createHash('sha256').update(b).digest('hex');
const bytes = process.argv[3] ? readFileSync(process.argv[3]) : Buffer.alloc(17463, 80);
const info = expectedPackage(JSON.stringify({
  bytes: bytes.length, sha256: sha(bytes), versionCode: 10000, versionName: '0.1.0'
}));
const sidecar = info.sha256 + '  ' + PACKAGE_FILE + '\n';
const tag = 'v0.1.0+harmonyos';
const encoded = encodeURIComponent(tag);
const project = 'DSHwithdsh/music-workbench-portable';
const repo = 'https://github.com/' + project + '/releases/';
const api = 'https://api.github.com/repos/' + project + '/releases/';
assert.equal(pluginRelease(info), api + 'tags/v0.1.0%2Bharmonyos');
for (const versionName of ['0.1.0+windows', '0.01.0', '0.1.0-dev']) {
  assert.throws(() => pluginRelease({ ...info, versionName }));
}
const entry = (id, file, body) => ({
  name: file, id, state: 'uploaded', size: body.length, digest: 'sha256:' + sha(body),
  url: api + 'assets/' + id, browser_download_url: repo + 'download/' + encoded + '/' + file
});
const plugin = entry(3, PACKAGE_FILE, bytes);
const hash = entry(2, PACKAGE_FILE + '.sha256', sidecar);
const valid = {
  tag_name: tag, html_url: repo + 'tag/' + encoded, published_at: '2026-01-02T12:00:00Z', prerelease: false,
  draft: false, assets: [entry(4, 'other.hsp', bytes), hash, plugin]
};
const parse = (overrides = {}) => findPlugin(JSON.stringify({ ...valid, ...overrides }), info);
const found = parse();
assert.deepEqual(found, {
  plugin: { url: plugin.url, size: bytes.length, sha256: info.sha256 },
  checksum: { url: hash.url, size: sidecar.length, sha256: sha(sidecar) }
});
assert.deepEqual(parse({html_url:repo+'tag/'+tag, assets:[hash,
  {...plugin, browser_download_url:repo+'download/'+tag+'/'+PACKAGE_FILE}]}), found);
for (const name of ['v0.1.0+windows', 'v0.1.0+macos', 'v0.1.0', 'v0.1.1+harmonyos']) {
  assert.throws(() => parse({tag_name:name, html_url:repo+'tag/'+name}));
}
for (const bad of [{draft:true}, {prerelease:true}, {published_at:'?'}, {html_url:'https://example.com/'},
  {assets:[]}, {assets:[plugin]}, {assets:[hash]}, {assets:[hash,hash,plugin]}, {assets:[hash,plugin,plugin]},
  {assets:[plugin,{...hash,id:plugin.id,url:plugin.url}]}, {assets:[plugin,{...hash,size:4097}]}, {assets:null}]) {
  assert.throws(() => parse(bad));
}
for (const bad of [{url:plugin.url+'?'}, {name:'other.hsp'}, {digest:null}, {digest:'sha256:'+sha('changed')},
  {size:info.bytes+1}, {size:info.bytes-1}, {state:'pending'}, {id:0}, {id:'3'}, {id:1.1}, {id:2**54},
  {browser_download_url:plugin.browser_download_url.replace('github.com','github.com.example.org')},
  {browser_download_url:plugin.browser_download_url.replace('harmonyos','windows')}]) {
  assert.throws(() => parse({assets:[hash,{...plugin,...bad}]}));
}
for (const bad of ['{', 'null', '[]']) assert.throws(() => findPlugin(bad, info));
const cdn = 'https://release-assets.githubusercontent.com/github-production-release-asset/1234/abcd-efgh?test=1&n=2';
assert.equal(assetLocation(302, cdn), cdn);
assert.equal(assetLocation(200, ''), '');
assert.throws(() => assetLocation(301, cdn));
assert.throws(() => assetLocation(307, cdn));
for (const url of ['', 'https://example.com/', cdn.replace('https:', 'http:'), cdn.replace('.com/', '.com.evil/'),
  cdn.replace('.com/', '.com@evil.example/'), cdn.replace('.com/', '.com:443/'), cdn.replace('1234/', '../'),
  cdn.replace('https://', 'https://user:pw@'), cdn + '#fragment', cdn + '\n', cdn + '\\', cdn + 'x'.repeat(9000)]) {
  assert.throws(() => assetLocation(302, url));
}
checkAsset(found.checksum, 200, 'identity', sidecar.length, sha(sidecar));
checkSidecar(sidecar, info);
checkSidecar('\ufeff'+sidecar, info);
for (const invalid of ['', sidecar+'extra', sidecar.replace(PACKAGE_FILE, 'other.hsp'), sidecar.replace(info.sha256, sha('changed'))]) {
  assert.throws(() => checkSidecar(invalid, info));
}
checkAsset(found.plugin, 200, '', info.bytes, sha(bytes));
verifyPackage(info, bytes.length, sha(bytes));
for (const args of [[302,'',info.bytes,sha(bytes)], [200,'gzip',info.bytes,sha(bytes)],
  [200,'',info.bytes-1,sha(bytes)], [200,'',info.bytes,sha('changed')]]) {
  assert.throws(() => checkAsset(found.plugin, ...args));
}
console.log('HarmonyOS extension release identity, paired assets, one CDN redirect and pinned payload passed');
