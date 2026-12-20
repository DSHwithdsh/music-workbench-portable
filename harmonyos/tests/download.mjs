// Exercise the same pure code shipped in the HAP. Never send the synthetic identifiers to Apple.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { readFileSync } from 'node:fs';

const require = createRequire(import.meta.url);
const [dist, golden] = process.argv.slice(2);
const catalog = require(resolve(dist, 'Catalog.js'));
const plan = require(resolve(dist, 'DownloadPlan.js'));
const { checkLocalEndpoint, serviceHealth, freeSpaceHint, publicLinkBody, LOCAL_SERVICE } =
  require(resolve(dist, 'DesktopService.js'));
const publicLine = Buffer.from('{"protocol":2,"host":"127.0.0.1","ca":"demo","pin":"demo"}\n').toString('base64');
assert.equal(publicLinkBody(' MWB2.' + publicLine.slice(0, 60) + '\r\n' + publicLine.slice(60) + '\n'), publicLine);
for (const line of ['000000', 'MWB2.' + publicLine + ' 指纹', 'MWB2.' + 'X'.repeat(8192),
  'MWB2.' + publicLine.slice(0, -1), publicLine, 'https://example.invalid/a']) {
  assert.throws(() => publicLinkBody(line));
}
const health = { service: 'musicworkbench-amdl', protocol: 2, block: catalog.BLOCK_SIZE };
const managed = { ...health, desktop_session: true };
const remote = '192.168.1.88:17890';
checkLocalEndpoint(LOCAL_SERVICE);
for (const endpoint of [remote, '127.0.0.1:17891', 'localhost:17890', '127.0.0.1:17890.example.org']) {
  assert.throws(() => checkLocalEndpoint(endpoint));
}
assert.deepEqual(serviceHealth(JSON.stringify(health), remote, false), health);
assert.deepEqual(serviceHealth(JSON.stringify(managed), LOCAL_SERVICE, true), managed);
assert.throws(() => serviceHealth(JSON.stringify(managed), remote, false));
assert.throws(() => serviceHealth(JSON.stringify(health), LOCAL_SERVICE, true));
for (const bad of [null, { protocol: 3 }, { block: 1 }, { service: 'other' }, { desktop_session: 1 }]) {
  assert.throws(() => serviceHealth(JSON.stringify(bad === null ? null : { ...managed, ...bad }), LOCAL_SERVICE, true));
}
assert.match(freeSpaceHint(-1), /无法/);
assert.match(freeSpaceHint(1048575), /0 MiB/);
assert.match(freeSpaceHint(1610612736), /1\.5 GiB/);
const { appendDraft, references, shareURL, canonical, servicePage, privateHost, catalogueURL, storeRows,
  coverURL, albumSongs } = catalog;
const url = 'https://music.apple.com/us/album/test/500?i=901&l=fr#details';
const song = { country: 'us', id: '901', kind: 'song' };
const album = { country: 'us', id: '500', kind: 'album' };
const artist = { country: 'us', id: '700', kind: 'artist' };
const playlist = { country: 'us', id: 'pl.draft-1', kind: 'playlist' };
for (const ref of [album, song, artist, playlist]) {
  assert.deepEqual(references(shareURL(ref)), [ref]);
}
assert.deepEqual(references(url + '\n' + shareURL(song)), [song]);
assert.equal(canonical(references(url)[0]), 'us/song/901');
assert.deepEqual(references('[测试](' + url + ')'), [song]);
const previous = '未写完的输入\n' + url;
const newDraft = appendDraft(previous, [song, playlist, album, playlist]);
assert.equal(newDraft, previous + '\n' + shareURL(playlist) + '\n' + shareURL(album));
assert.deepEqual(references(shareURL(album) + ' ' + url), [album, song]);
assert.throws(() => references(newDraft));
assert.throws(() => references(shareURL(song) + '1'.repeat(21)));
assert.throws(() => references(Array.from({length: 51}, (_, i) => shareURL({...song, id: String(i + 1)})).join(' ')));
assert.throws(() => appendDraft('x'.repeat(16381), [album]));
for (const h of ['127.0.0.1','10.12.3.4','172.31.1.1','192.168.0.22']) assert.ok(privateHost(h));
for (const h of ['::1','127.1','127.0.0.2','127.0.0.1:123','10.1.02.3','localhost','172.32.0.1',
  '0.0.0.0','10.1.1.999','169.254.0.1','music.apple.com','192.168.2.3@bad']) assert.ok(!privateHost(h));
assert.equal(catalogueURL(' a+b & #1 ', 'cn', 2),
  'https://itunes.apple.com/search?term=a%2Bb%20%26%20%231&country=cn&media=music&entity=album&limit=50');
assert.equal(catalogueURL('', 'us', 0, artist), 'https://itunes.apple.com/lookup?id=700&country=us&entity=album&limit=200');
assert.throws(() => catalogueURL('x','us&media=other',0));
assert.throws(() => catalogueURL('', 'us',0,playlist));
const goodCover = 'https://is1-ssl.mzstatic.com/image/thumb/test-123_123/100x100bb.jpg';
assert.equal(coverURL(goodCover), goodCover);
for (const address of [goodCover.replace('https:', 'http:'), goodCover.replace('.com/', '.com.example.com/'),
  'https://127.0.0.1/image/art.jpg', goodCover + '?other=1']) assert.equal(coverURL(address), '');
const track = { wrapperType: 'track', kind: 'song', trackId: 901, collectionId: 500, artistId: 700,
  trackName: '月\u202e光', artistName: '合成音源', collectionName: '海', releaseDate: '2026-01-02',
  discNumber: 1, trackNumber: 1, trackTimeMillis: 11230, artworkUrl100: goodCover, previewUrl: 'file:///not-used' };
const list = storeRows(JSON.stringify({ results: [
  { ...track, trackId: 903, discNumber: 2 }, { ...track, trackId: 902, trackNumber: 3 },
  track, track, { ...track, kind: 'music-video' }, { ...track, trackId: 904, collectionId: 501 },
  { wrapperType: 'collection', collectionName: '海', collectionId: 500, trackCount: 3 },
  { wrapperType: 'artist', artistName: '合成音源', artistId: 700 }
] }), 'us');
assert.equal(list.length, 6);
assert.equal(list[0].title, '月光');
assert.equal(list[0].previewUrl, undefined);
assert.equal(list[0].year, '2026');
assert.deepEqual(list[0].albumRef(), album);
assert.deepEqual(albumSongs(list, album).map(t => t.ref.id), ['901','902','903']);
assert.throws(() => storeRows('{"results":null}', 'us'));

assert.deepEqual(catalog.availabilityCounts('{"counts":[3,0,1]}',3), [3,0,1]);
for (const bad of [null, [], [1], [1,2,-1],[10001,0,1],[1,0,0.5],[1,0,'1']]) {
  assert.throws(() => catalog.availabilityCounts(JSON.stringify({counts:bad}), 3));
}
const sample = { title: '晨光 #1 & 100%', artist: '合成', album: '海', asset_id: 'a'.repeat(32), adamId: '901',
  artistId: '700', collectionId: '500', playlistId: 'pl.draft-1', country: 'us', disc: 1, track: 1, format: 'WAV',
  sampleRate: 44100, bitDepth: 16, bytes: 5292044 };
assert.deepEqual(plan.downloadFields(sample), [sample.title, '合成', '海', '', '1', '1', '', '', '']);
const filter = (items, refs = [song], offset = 0) => servicePage(JSON.stringify({
  items, total: items.length + offset, offset, unmatched: 0 }), offset, refs);
for (const ref of [album, song, artist, playlist]) assert.deepEqual(filter([sample], [ref]).items, [sample]);
assert.equal(filter([]).total, 0);
const declared = { ...sample, durationMs:192000 };
assert.equal(filter([declared]).items[0].durationMs,192000);
for (const ms of [-1, 4.5, '180000', false, null, 2**53]) {
  assert.throws(() => filter([{...sample, durationMs:ms}]));
}
assert.equal(plan.expectedDuration(sample, [song], list), 11230);
assert.equal(plan.expectedDuration(sample, [album], list), 11230);
assert.equal(plan.expectedDuration(sample, [artist], list), 11230);
assert.equal(plan.expectedDuration(sample, [playlist], list), 0);
assert.equal(plan.expectedDuration(sample, [], list), 0);
assert.equal(plan.expectedDuration({...sample, adamId:''}, [album], list), 0);
assert.equal(plan.expectedDuration({...sample, country:'cn'}, [song], list), 0);
assert.equal(plan.expectedDuration({...sample, country:''}, [{...song,country:'cn'}], list), 0);
assert.equal(plan.expectedDuration(declared, [song], list), 192000);
assert.equal(plan.expectedDuration({...sample,durationMs:500}, [song], list), 11230);
assert.equal(plan.expectedDuration(declared, [], []), 192000);
for (const [actual, expected] of [[192000,192000], [190000,192000], [30000,30000], [800,800], [30000,0]]) {
  plan.checkTrackLength(actual, expected);
}
for (const actual of [NaN, Infinity, 0, -1, 30000, 90000, 189999]) {
  assert.throws(() => plan.checkTrackLength(actual,192000));
}
assert.throws(() => plan.checkTrackLength(30000,192000), /0:30.*3:12.*片段/);
for (const change of [{ asset_id:'../anything' }, { format:'OTHER' }, { adamId:'0001' }, { country:'cn' },
  { bytes: 0 }, { bytes:2**33+1 }, { bytes: 2.5 }, { disc:-1 }, { track:'1' }, { title:'\u202e' },
  { sampleRate:900000 }, { bitDepth:100 }, { artistId:'bad' }]) assert.throws(() => filter([{...sample,...change}]));
assert.throws(() => filter([sample,sample]));
assert.throws(() => filter([], [], -1));
assert.throws(() => servicePage('{"items":[],"total":1,"offset":0,"unmatched":0}', 0, []));
const later = { ...sample, asset_id:'b'.repeat(32), track:2, adamId:'902' };
const alt = { ...sample, asset_id:'c'.repeat(32), format:'ALAC' };
assert.deepEqual(plan.trackOrder([later, sample], [album]), [sample, later]);
assert.deepEqual(plan.trackOrder([sample,later], [{ ...song, id:'902' }, album]), [later, sample]);
assert.deepEqual(plan.defaultChoice([sample,later,alt]), [sample.asset_id, later.asset_id]);
const multi = plan.plans(sample,['original','wav','flac','aac_256']);
assert.deepEqual(multi.map(p => p.mode), ['receive','flac','aac_256']);
assert.equal(multi[2].name(2), '晨光 #1 & 100% (2).m4a');
assert.equal(multi[2].bits, 16);
assert.equal(multi[2].rate, 44100);
assert.equal(plan.plans(alt,['original'])[0].name(1), '晨光 #1 & 100%.m4a');
assert.deepEqual(plan.previewNames(alt, ['original', 'alac', 'flac', 'aac_256', 'aac_128']),
  ['晨光 #1 & 100%.m4a', '晨光 #1 & 100%.flac', '晨光 #1 & 100% (2).m4a', '晨光 #1 & 100% (3).m4a']);
assert.throws(() => plan.plans(sample, []));
assert.throws(() => plan.plans({...sample,format:'AAC'}, ['flac']));
assert.throws(() => plan.plans(sample, ['other']));
assert.throws(() => multi[0].name(-1));
const proof = { key: 'a'.repeat(64), sha: 'b'.repeat(64), suffix: 1000 };
assert.deepEqual(plan.decodeProofs(plan.encodeProofs([proof])), [proof]);
assert.deepEqual(plan.decodeProofs(plan.encodeProofs([{...proof,suffix:1001}])), []);
assert.equal(plan.decodeProofs(plan.encodeProofs(Array(68).fill(proof))).length, 56);
assert.deepEqual(plan.decodeProofs('bad\n' + 'a'.repeat(7900)), []);
if (golden) {
  const corpus = JSON.parse(readFileSync(golden,'utf8'));
  for (const [platform, rows] of Object.entries(corpus)) {
    for (const [input, expected] of rows) assert.deepEqual(references(input), expected);
    console.log('PASS', platform, rows.length, 'release download_item / parse_links cases');
  }
}
console.log('PASS catalogue, draft isolation, album order, matching, receipts and multi-output plans');
