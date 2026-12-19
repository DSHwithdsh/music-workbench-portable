import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { readFileSync } from 'node:fs';
const require = createRequire(import.meta.url);
const [dist, golden] = process.argv.slice(2);
const { candidateRank, DownloadLayout, storedLayout, encodeProofs, decodeProofs, downloadFields } =
  require(resolve(dist, 'DownloadPlan.js'));
const song = { artist: 'Straße 合成', title: 'MUSIC Café', adamId: '101', album: '歌', albumArtist: '组合' };
assert.equal(storedLayout('unknown', false), 'artist_album');
assert.equal(storedLayout('', true), 'flat');
assert.equal(storedLayout('flat_album', true), 'flat_album');
assert.throws(() => new DownloadLayout(song, 'unknown'));
assert.equal(new DownloadLayout(song, 'artist_album').prefix, '组合/歌/');
assert.equal(new DownloadLayout(song, 'flat_album').prefix, '组合 - 歌/');
assert.equal(new DownloadLayout(song, 'flat').prefix, '');
assert.equal(downloadFields(song)[3], '组合');
const deep = new DownloadLayout({...song, albumArtist:'😀'.repeat(300), album:'..'}, 'artist_album');
assert.equal(Buffer.byteLength(deep.first),180);
assert.ok(!deep.second.startsWith('.'));
const sample = {key:'a'.repeat(64),sha:'b'.repeat(64),suffix:4,bytes:12000003000};
const records = encodeProofs(Array(100).fill(sample));
assert.ok(records.length <= 7900 && decodeProofs(records).length >= 50);
assert.deepEqual(decodeProofs(encodeProofs([sample])), [sample]);
for (const bytes of [43, -1, 0, 17179869185, 100.5]) assert.deepEqual(decodeProofs(encodeProofs([{...sample,bytes}])), []);
assert.equal(candidateRank(song,'101','',''),2);
assert.equal(candidateRank(song,'','STRASSE 合成', '  Music café '),1);
assert.equal(candidateRank({...song, artist:''},'','','Music café'),0);
if (golden) {
  for (const [platform, cases] of Object.entries(JSON.parse(readFileSync(golden,'utf8')))) {
    for (const [mode, albumArtist, artist, album, path] of cases.folders) {
      assert.equal(new DownloadLayout({albumArtist, artist, album}, mode).prefix + '曲目.flac',path);
    }
    for (const [id,artist,title,accepted] of cases.found) {
      assert.equal(candidateRank(song,id,artist,title) > 0,accepted);
    }
    console.log('PASS', platform,cases.folders.length,'download paths,', cases.found.length,'duplicate candidates');
  }
}
console.log('PASS album artist, filename limits, upgrade defaults and download receipt sizes');
