import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const [dist, sample, generated] = process.argv.slice(2);
const require = createRequire(import.meta.url);
const { httpsBase, httpsFile } = require(resolve(dist, 'BaseUrl.js'));
const { availableRange, bearer, checkCatalogueReply, MAX_CATALOGUE_BYTES } = require(resolve(dist, 'Origin.js'));
const { archiveSelection, archiveQuery, archiveCounts, hostedCatalogue } = require(resolve(dist, 'Archive.js'));
const { references } = require(resolve(dist, 'Catalog.js'));

assert.equal(httpsBase(' https://MEDIA.example.com:9443/曲库 1/ '), 'https://media.example.com:9443/%E6%9B%B2%E5%BA%93%201/');
assert.equal(httpsBase('https://media.example.com/%E6%9B%B2%E5%BA%93%201'), 'https://media.example.com/%E6%9B%B2%E5%BA%93%201/');
assert.equal(httpsBase('https://127.0.0.1:17891'), 'https://127.0.0.1:17891/');
for (const bad of ['http://music.example.com/', 'https://a@media.example.com/', 'https://media.example.com?session=1',
  'https://media.example.com#note', 'https://media.example.com:0', 'https://media.example.com:65536',
  'https://bad..name/', 'https://-foo.test', 'https://1.256.2.3', 'https://0177.0.0.1', 'https://127.1',
  'https://media.example.com/a/../b', 'https://media.example.com//b', 'https://media.example.com/a/%2F',
  'https://media.example.com/a/%252F', 'https://media.example.com/a/%2e%2E', 'https://media.example.com/%',
  'https://media.example.com/%5C', 'https://media.example.com/a\\hi', 'https://media.example.com/a\nhi']) {
  assert.throws(() => httpsBase(bad), bad);
}
for (const ext of ['.json', '.hsp']) {
  assert.equal(httpsFile('https://files.example.org/文 件/Music' + ext, ext),
    'https://files.example.org/%E6%96%87%20%E4%BB%B6/Music' + ext);
  for (const path of ['.hidden', 'a/../b', '%2E%2e/a', '/audio', 'a%2Fb', 'a#b', 'a?b', '%252f', 'x\\\\y']) {
    assert.throws(() => httpsFile('https://files.example.org/' + path + ext, ext));
  }
  for (const url of ['http://files.example.org/a' + ext, 'https://u:p@files.example.org/a' + ext,
    'https://files.example.org', 'https://files.example.org/file.zip', 'https://files.example.org/a' + ext + '/']) {
    assert.throws(() => httpsFile(url, ext));
  }
}
assert.equal(bearer(''), '');
assert.equal(bearer('a+_-./Z~0='), 'a+_-./Z~0=');
for (const bad of ['a b', 'a\nb', 'Bearer abc', 'x'.repeat(4097), 'a\r\nAuthorization: other']) {
  assert.throws(() => bearer(bad));
}
const row = { object: '曲库/01 #1 & 100%.wav', allowExport: true, sha256: '3a'.repeat(32),
  title: '四个音符', artist:'合成', format: 'WAV', bytes: 352844, country: 'cn', adamId:'901', collectionId: '420' };
const content = (...items) => JSON.stringify({ version: 1, items });
const select = (...items) => archiveSelection(content(...items), true);
for (const media of ['text/plain; charset=utf-8','APPLICATION/JSON', 'application/octet-stream']) {
  checkCatalogueReply(200, media, '', MAX_CATALOGUE_BYTES);
}
for (const status of [204, 206, 301, 302, 307, 308, 400, 401, 403, 404, 410, 429, 500, 503]) {
  assert.throws(() => checkCatalogueReply(status, 'application/json', '', 512));
}
for (const [type, encoding, bytes] of [['text/html', '', 30], ['text/plain', 'gzip', 82],
  ['application/json', '', 1], ['text/plain', 'identity', MAX_CATALOGUE_BYTES + 1]]) {
  assert.throws(() => checkCatalogueReply(200, type, encoding, bytes));
}
assert.equal(hostedCatalogue(content(row)).hosted.length, 1);
assert.equal(hostedCatalogue(content({...row, durationMs:192000})).hosted[0].song.durationMs, 192000);
assert.throws(() => hostedCatalogue(content({...row, durationMs:'192000'})));
assert.throws(() => hostedCatalogue(content({ ...row, object: '', path: 'a.wav' })));
assert.throws(() => hostedCatalogue(content(row, { ...row, object: '../private' })));
assert.throws(() => hostedCatalogue('{"version":1,"downloads":[]}'));
assert.throws(() => hostedCatalogue('{'));

const chosen = select({ ...row, token:'must be ignored', url:'https://ignore.example.invalid/' }, {allowExport:false});
assert.equal(chosen.entries.length,0);
assert.equal(chosen.hosted.length,1);
assert.equal(chosen.omitted,1);
assert.equal(chosen.hosted[0].path,'%E6%9B%B2%E5%BA%93/01%20%231%20%26%20100%25.wav');
assert.equal(chosen.hosted[0].sha, row.sha256);
assert(!JSON.stringify(chosen).includes('ignore'));
const songs = chosen.hosted.map(x => x.song);
const refs = references('https://music.apple.com/cn/album/420 https://music.apple.com/us/song/901');
assert.deepEqual(archiveCounts(songs,refs),[1,0]);
assert.equal(archiveQuery(songs,'合成 四个',[], '', '', 0).total,1);
assert.equal(archiveQuery(songs,'',refs,'','WAV',0).unmatched,1);
assert.throws(() => archiveSelection(content(row)));
assert.throws(() => select(row,row));
assert.throws(() => select(row, {...row, object:'', path:'track.wav'}));
for (const change of [{ object:'../hi.wav' },{ object:'tag-backups/x' }, { object:'a%2Fz.wav' },
  { object:'https://bad.invalid' }, { object:'/a.wav' }, { object:'a\\b' }, { object:'a//b' },
  { object:'a\u0080b' },{ object:'a/%252f/b' }, { object:'a/\ud800' }, { object:'a/.b/c.wav' },
  { allowExport:false }, { allowExport:'true' }, { sha256:'f'.repeat(63) }, { path:'local.wav' },
  { bytes:0 }, { bytes: 8 * 1024 ** 3 + 1 }, { format:'unknown' }, { title:42 }, { artist:23 }, { track:1.5 },
  { disc:-1 }, { country:'cn/' }, { adamId:9007199254740993 }, { playlistId:'1' }, { bitDepth:99 }]) {
  assert.throws(() => select({...row, ...change}), JSON.stringify(change));
}
assert.equal(availableRange(206,'bytes 0-0/352844','',352844,0,0,1,true), true);
assert.equal(availableRange(206,'bytes 262144-352843/352844','identity',352844,262144,352843,90700,false),true);
for (const status of [403,404,410]) {
  assert.equal(availableRange(status,'','',352844,0,0,0,true),false);
  assert.throws(() => availableRange(status,'','',352844,0,0,0,false));
}
for (const status of [200,204,301,302,307,308,401,412,416,429,500,503]) {
  assert.throws(() => availableRange(status,'bytes 0-0/352844','',352844,0,0,1,true));
}
for (const [header,encoding,length] of [['bytes 0-0/352844','gzip',1], ['bytes 0-0/352844','',2],
  ['bytes 0-0/352844','',0], ['bytes 0-0/352843','',1], ['bytes 0-1/352844','',1]]) {
  assert.throws(() => availableRange(206,header,encoding,352844,0,0,length,true));
}
if (sample) {
  const catalogue = archiveSelection(readFileSync(sample,'utf8'),true);
  assert.equal(catalogue.hosted.length,1);
  assert.equal(catalogue.hosted[0].song.bytes,352844);
}
if (generated) {
  const catalogue = archiveSelection(readFileSync(generated,'utf8'),true);
  assert.deepEqual(catalogue.hosted.map(r => r.song.adamId),['901','902']);
}
console.log('Direct HTTPS catalogues, typed origin, file names, source selection and range checks passed');
