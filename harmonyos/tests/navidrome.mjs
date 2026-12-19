import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import { resolve } from 'node:path';

const require = createRequire(import.meta.url);
const { checkServer, endpoint, folders, PAGE_LENGTH, parseReply, playlists, postData, song, songs, validKey } =
  require(resolve(process.argv[2], 'NavProtocol.js'));

const key = 'nds_' + 'xY9'.repeat(7) + '0';
assert(validKey(key));
for (const input of ['', 'secret', key + 'x', key + '\n', key.slice(1), null, 1]) {
  assert.equal(validKey(input), false);
  assert.throws(() => postData(input, {}), /API/);
}
assert.equal(endpoint('getOpenSubsonicExtensions'), 'rest/getOpenSubsonicExtensions?f=json');
for (const op of ['search3', 'getMusicFolders', 'getPlaylist', 'getPlaylists', 'star', 'unstar', 'getStarred2',
  'getSong', 'setRating', 'ping', 'updatePlaylist']) assert.equal(endpoint(op), 'rest/' + op);
for (const op of ['download', 'stream', 'deletePlaylist', 'ping?u=x', '../admin', '']) {
  assert.throws(() => endpoint(op), /不支持/);
}
const query = '音符 + A & B? # 100%';
const form = new URLSearchParams(postData(key, { query, musicFolderId: '1', songOffset: '12' }));
assert.deepEqual(Object.fromEntries(form), { v: '1.16.1', c: 'MusicWorkbench', f: 'json', apiKey: key, query,
  musicFolderId: '1', songOffset: '12' });
for (const field of ['p', 'u', 't', 's', 'apiKey', 'v', 'c', 'url', 'path', 'songIndexToRemove']) {
  assert.throws(() => postData(key, { [field]: 'x' }), /请求/);
}
for (const value of ['first\r\nsecond', '\0', 2, 'x'.repeat(257)]) {
  assert.throws(() => postData(key, { query: value }), /请求/);
}

const server = { type: 'Navidrome', openSubsonic: true, status: 'ok', serverVersion: '0.65.0 (build)',
  openSubsonicExtensions: ['formPost', 'apiKeyAuthentication'].map(name => ({ name, versions: [1] })) };
const wrap = response => JSON.stringify({ 'subsonic-response': response });
assert.equal(checkServer(parseReply(wrap(server)), true), '0.65.0');
assert.equal(checkServer({ ...server, openSubsonicExtensions: [] }, false), '0.65.0');
for (const change of [{ type: 'other' }, { type: 60 }, { openSubsonic: false }, { openSubsonicExtensions: null },
  { openSubsonicExtensions: server.openSubsonicExtensions.slice(1) },
  { openSubsonicExtensions: server.openSubsonicExtensions.map(x => ({ ...x, versions: [2] })) }]) {
  assert.throws(() => checkServer({ ...server, ...change }, true), /服务器/);
}
for (const [code, message] of [[40, /登录/], [44, /登录/], [50, /权限/], [70, /未找到/], [0, /未能完成/]]) {
  assert.throws(() => parseReply(wrap({ status: 'failed', error: { code, message: key } })),
    e => message.test(e.message) && !e.message.includes(key));
}
for (const input of ['<html>', '{}', 'null', wrap({ status: 'incomplete' })]) {
  assert.throws(() => parseReply(input), /响应/);
}

const libs = (...musicFolder) => folders({ musicFolders: { musicFolder } });
assert.deepEqual(libs({ id: 1, name: ' 第一库\n' }, { id: '22', name: '第二库' }),
  [{ id: '1', name: '第一库' }, { id: '22', name: '第二库' }]);
assert.throws(() => libs(), /没有可访问/);
assert.throws(() => libs({ id: 1, name: 'A' }, { id: '1', name: 'B' }), /音乐库/);
assert.throws(() => libs({ id: 2.5, name: 'A' }), /音乐库/);
const raw = { id: 'a-b', title: '四个\u202e音符', artist: '合成测试', album: '样例', suffix: 'flac',
  duration: 2, userRating: 5, starred: '2026-12-19', path: '/unused', privateData: key };
const parsed = { id: 'a-b', title: '四个音符', artist: '合成测试', album: '样例', format: 'FLAC',
  seconds: 2, favorite: true, rating: 5 };
assert.deepEqual(song(raw), parsed);
assert.deepEqual(song({ ...raw, userRating: 0, starred: null }), { ...parsed, favorite: false, rating: 0 });
assert.equal(song({ ...raw, userRating: 6 }).rating, 0);
assert.throws(() => song({ ...raw, id: 'id&action' }), /编号/);
assert.throws(() => song({ ...raw, title: '' }), /歌曲/);
const results = n => songs({ searchResult3: { song: Array.from({ length: n }, (_, i) =>
  ({ ...raw, id: String(i) })) } }, 'tracks');
assert.equal(results(PAGE_LENGTH + 1).length, PAGE_LENGTH + 1);
assert.throws(() => results(PAGE_LENGTH + 2), /数量/);
assert.deepEqual(songs({ searchResult3: {} }, 'tracks'), []);
assert.deepEqual(songs({ starred2: { song: [raw] } }, 'favorites'), [parsed]);
assert.throws(() => songs({ starred2: {} }, 'tracks'), /曲目/);
assert.throws(() => songs({ starred2: {} }, 'other'), /未知/);

const list = { id: 'list-1', name: '合成歌单', songCount: 1, entry: [raw] };
assert.deepEqual(playlists({ playlists: {} }), []);
assert.deepEqual(playlists({ playlists: { playlist: [list] } }), [{ id: list.id, name: list.name, count: 1 }]);
assert.throws(() => playlists({ playlists: { playlist: [list, list] } }), /重复/);
assert.deepEqual(songs({ playlist: list }, 'playlist', list.id), [parsed]);
assert.deepEqual(songs({ playlist: { id: list.id, songCount: 0 } }, 'playlist', list.id), []);
assert.throws(() => songs({ playlist: list }, 'playlist', 'unrelated'), /刷新/);
assert.throws(() => songs({ playlist: { ...list, songCount: 2 } }, 'playlist', list.id), /刷新/);
console.log('Navidrome: discovery, forms, errors, folders, paging, favorites, ratings and playlist checks passed');
