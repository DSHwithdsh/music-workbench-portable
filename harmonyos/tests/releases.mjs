import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
const [dist,publicPage] = process.argv.slice(2);
const { HarmonyReleases, releasePage, releaseList, newer, RELEASE_PAGE_SIZE } =
  createRequire(import.meta.url)(resolve(dist, 'Releases.js'));
const url = 'https://github.com/DSHwithdsh/music-workbench-portable/releases/tag/';
const row = (tag, change={}) => ({tag_name:tag, html_url:url+tag.replace('+','%2B'),
  published_at:'2026-01-10T00:00:00Z', draft:false, prerelease:false, ...change});
assert.equal(releaseList(2),'https://api.github.com/repos/DSHwithdsh/music-workbench-portable/releases?per_page=50&page=2');
assert.throws(()=>releaseList(-1));
assert.equal(releasePage('v0.2.0+harmonyos'),url+'v0.2.0%2Bharmonyos');
assert.equal(releasePage('v0.2.0+macos'),'');
assert.ok(newer('0.10.1','0.9.20'));
assert.ok(newer('10.0.0','9.9.9'));
assert.ok(!newer('0.2.5','0.2.5'));
assert.ok(!newer('0.1.2-rc.1','0.1.1'));
const valid = 'v0.11.0+harmonyos';
const list = new HarmonyReleases();
const exclude = [
  ...['v0.4.1+windows','v0.4.1+macos','v1.0.0','v1.1.0+linux','v1.2.0+harmonyos-dev','v0.3.4',
    'v0.4.1+HARMONYOS', 'v0.2.01+harmonyos','v0.2.0+harmonyos?url=other','v2.0.0%2Bharmonyos'].map(s=>row(s)),
  row(valid,{draft:true}),row(valid,{prerelease:true}),row(valid,{published_at:null}),
  row(valid,{html_url:'https://example.invalid/'}),row(valid,{html_url:url+'v0.11.0+windows'}),
  row(valid,{html_url:url+'v0.11.0%252Bharmonyos'}),row(valid,{published_at:'invalid'}),null,42
];
assert.equal(list.add(JSON.stringify(exclude)),false);
assert.equal(list.summary('0.1.0'),'暂未发布鸿蒙 PC 正式版');
assert.equal(list.add(JSON.stringify(Array(RELEASE_PAGE_SIZE).fill(row('v0.9.1+harmonyos')))),true);
assert.equal(list.add(JSON.stringify([row(valid,{html_url:url+valid}),row('v0.10.1+harmonyos')])),false);
assert.equal(list.tag,valid);
assert.equal(list.summary('0.11.0'),'当前已是最新鸿蒙 PC 版本');
assert.equal(list.notice('0.1.0',valid,true),false);
assert.equal(list.notice('0.1.0',valid,false),true);
assert.equal(list.notice('0.1.0','v0.9.0+harmonyos',true),true);
assert.equal(list.notice('0.12.0','',false),false);
assert.throws(()=>list.add('{"message":"service unavailable"}'));
assert.throws(()=>list.add('['));
assert.throws(()=>list.add(JSON.stringify(Array(RELEASE_PAGE_SIZE+1).fill(null))));
if (publicPage) {
  const live = new HarmonyReleases();
  const raw = readFileSync(publicPage,'utf8');
  console.log('Public release page',JSON.parse(raw).length,'rows, more',live.add(raw),live.summary('0.1.0'));
}
console.log('Platform filter, numeric order, pagination, published status, ignored release and manual override passed');
