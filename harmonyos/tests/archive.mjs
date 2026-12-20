// Golden paths and identifiers are synthetic. No file in the samples is opened by path.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import { readFileSync } from 'node:fs';

const [dist, examples] = process.argv.slice(2);
const require = createRequire(import.meta.url);
const { archivePaths, archiveSelection, archiveSong, archiveQuery, archiveCounts } = require(resolve(dist, 'Archive.js'));
const { Track } = require(resolve(dist, 'Library.js'));
const { servicePage, references } = require(resolve(dist, 'Catalog.js'));
const { defaultChoice } = require(resolve(dist, 'DownloadPlan.js'));

const checksum = '7b'.repeat(32);
const file = { path: 'D:\\音乐 Out\\歌手\\专辑 #1 & 100%\\潮汐.flac', sha256: checksum };
const link = 'https://music.apple.com/cn/album/test/420?i=902&l=zh';
const task = { status: '完成', url: link, verified: [file] };
const receipt = (changes = {}) => JSON.stringify({ downloads: [{ ...task, ...changes }] });
const select = changes => archiveSelection(receipt(changes)).entries[0];
assert.deepEqual(select().paths, ['歌手/专辑 #1 & 100%/潮汐.flac', '专辑 #1 & 100%/潮汐.flac', '潮汐.flac']);
assert.equal(select().album, '420');
assert.equal(select().song, '902');
assert.equal(select({ url: 'https://music.apple.com/cn/album/title/420' }).song, '');
assert.equal(select({ url: 'https://music.apple.com/cn/playlist/pl.demo' }).playlist, 'pl.demo');
assert.equal(select({ status: '已跳过' }).sha, checksum);
assert.deepEqual(archivePaths('/Volumes/旧盘/1.wav', false), ['旧盘/1.wav', '1.wav']);
assert.deepEqual(archivePaths('专辑/歌曲.m4a', true), ['专辑/歌曲.m4a']);
for (const path of [
  '', '..', 'C:\\x.wav', '\\\\server\\share\\y.wav', 'D:\\Music\\a.wav:s', 'file:///mnt/music/a.wav',
  '/Music/./fake.wav', '/Music/.hidden/a.wav', '/tmp/../a.flac', '/music//a.flac', '/music/backup.zip',
  '/music/tag-backups/a.wav', '/tmp/bad\x00/x.wav', '/music/space\\a.wav', '/music/a.mp4', '/music/a.m4p'
]) {
  assert.deepEqual(archivePaths(path, false), [], path);
  assert.deepEqual(archivePaths(path, true), [], path);
}
for (const url of [
  'http://music.apple.com/cn/song/1', 'https://music.apple.com.invalid/cn/album/4',
  'https://user@music.apple.com/cn/song/2', link + '&i=434', 'https://music.apple.com/cn/album/5?i=',
  'https://music.apple.com/cn/album/a%2fb/5', 'https://music.apple.com/cn/artist/3',
  'https://music.apple.com/us/song/1?i=2'
]) assert.throws(() => select({ url }));
for (const status of ['已取消', '失败', '下载中']) assert.throws(() => select({ status }));
for (const verified of [[], null, [{ path: file.path }], [{ ...file, sha256: '' }], [null]]) {
  assert.throws(() => select({ verified }));
}
const portable = { path: '目录/潮汐.flac', allowExport: true, sha256: checksum, adamId: '902',
  collectionId: '420', artistId: '8', country: 'cn', playlistId: 'pl.list' };
const catalog = item => JSON.stringify({version:1, items:[{...portable, ...item}]});
for (const item of [
  { path: '../x.wav' }, { path: '/folder/file.wav' }, { object:'file.wav' }, { allowExport:false },
  { allowExport:1 }, { sha256:'none' }, { adamId:77 }, { country:'not-country' }, { playlistId:'file' }
]) assert.throws(() => archiveSelection(catalog(item)));
const entry = archiveSelection(catalog({})).entries[0];
const track = new Track('', '潮汐.flac', '隐藏的文件夹', { stamp:'test', fields:[[],['艺人'],[],['A'],['2/18'],['1'],[],[],[]],
  size:2000044, sampleRate:48000, bits:24, format:'FLAC', adamId:'902' });
const song = archiveSong(entry, track, 'a'.repeat(32));
assert.throws(() => archiveSelection(catalog({durationMs:-1})));
const timed = archiveSelection(catalog({durationMs:192000})).entries[0];
assert.equal(archiveSong(timed, track, 'a'.repeat(32)).durationMs, 192000);
assert.equal(song.title,'潮汐');
assert.equal(song.album,'');
assert.equal(song.track,2);
assert.equal(song.artist,'艺人');
assert.throws(() => archiveSong({ ...entry, song:'901' },track,'b'.repeat(32)));
const other = { ...song, asset_id:'b'.repeat(32), adamId:'901', title:'晨光', track:1 };
const all = [song, other, {...song, asset_id:'c'.repeat(32), format:'AAC'}];
const refs = references('https://music.apple.com/cn/album/420 https://music.apple.com/cn/song/12');
assert.deepEqual(archiveCounts(all,refs), [2,0]);
const page = archiveQuery(all, '',refs,'','',0);
assert.deepEqual(servicePage(JSON.stringify(page),0,refs),page);
assert.equal(page.items[0].adamId,'901');
assert.equal(page.total,3);
assert.equal(page.unmatched,1);
assert.equal(defaultChoice(page.items).length,2);
assert.equal(archiveQuery(all,'A',[],'artist','FLAC',0).total,2);
assert.equal(archiveQuery(all,'潮汐',[],'song','AAC',0).total,1);
assert.equal(archiveQuery(all,'潮汐',[],'album','',0).total,0);
assert.equal(archiveQuery(Array(78).fill(song),'',[],'','',50).items.length,28);
if (examples) {
  for (const platform of ['windows','macos']) {
    const content = readFileSync(resolve(examples,platform+'-0.4.1.json'),'utf8');
    const selected = archiveSelection(content);
    assert.deepEqual(selected.entries.map(r => r.song), ['901','902']);
    assert.equal(selected.omitted,1);
    assert.ok(selected.entries[0].paths.includes('合成 #1 & 100%/晨光.wav'));
    assert.ok(!JSON.stringify(selected).includes('ignored-staging'));
  }
}
console.log('Offline task reports, portable manifests, Apple identifiers and local catalogue queries passed');
