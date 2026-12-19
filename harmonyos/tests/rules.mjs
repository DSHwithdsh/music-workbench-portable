// Run with Node on tsc output, never on platform service modules.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { readFileSync } from 'node:fs';
const require = createRequire(import.meta.url);
const [directory, parity] = process.argv.slice(2);
const library = require(resolve(directory, 'Library.js'));
const { stampFor, shift } = require(resolve(directory, 'Lyrics.js'));
const { LibraryRoot, replaceRoot, savedLibrary } = require(resolve(directory, 'Locations.js'));
const firstRoot = new LibraryRoot('file://docs/Music%20%231', '9007199254740993/18446744073709551615');
const swappedRoot = new LibraryRoot(firstRoot.uri, '9007199254740993/18446744073709551614');
const alt = new LibraryRoot('file://docs/音乐库', '24/5');
assert.ok(savedLibrary(JSON.stringify(firstRoot)).matches(firstRoot));
assert.ok(!swappedRoot.matches(firstRoot));
assert.ok(!alt.matches(firstRoot));
assert.deepEqual(replaceRoot([firstRoot, alt], swappedRoot), [alt, swappedRoot]);
for (const value of ['{', '', '[]', 'true', 'null', JSON.stringify({ uri: 'https://example.com', key: '1/2' }),
                     JSON.stringify({ uri: 'file://docs/music', key: 1 }), JSON.stringify({ uri: 'file://docs/x', key: '1x2' })]) {
  assert.equal(savedLibrary(value), undefined);
}
console.log('PASS default library identity · different media at the same URI · damaged settings');
const { Statistics } = require(resolve(directory, 'Statistics.js'));
const { Track, albums, filterTracks, transcodeStem, quality, parseLinks, harmonyVersion } = library;

function item(title, artist, album, track, disc = '1', format = 'FLAC') {
  return new Track('file://docs/example/' + title, title + '.flac', '文件夹', {
    fields: [[title], [artist, '乙'], [album], ['测试组合'], [track], [disc], [], [], ['歌词']],
    size: 100, stamp: 'stamp', format, sampleRate: 48000, bits: 16, channels: 2,
    durationMs: 13000, bitrate: 1000, covers: 1
  });
}
const t = [item('Za', '甲', '演奏会', '2/17', '2'), item('夜曲', '甲', '演奏会', '3/17'),
           item('开场', '甲', '演奏会', '2'), item('日出', '丙', '小集', '1', '1', 'AAC')];
const { restoreJournal, matchJournal } = require(resolve(directory, 'Recovery.js'));
const { preset, presets, optionValue, readOption, DEPTHS, RATES, restorePresets, describeDsp } = require(resolve(directory, 'Profiles.js'));
assert.deepEqual(presets(0).map(p => p.id), ['flac', 'wav', 'alac']);
assert.equal(preset('bad').id, 'flac');
assert.equal(presets(1).some(p => p.id === 'mp3_320'), false);
assert.equal(presets(2).some(p => p.id === 'aac_256'), false);
const pcm = { ...t[0].info, format: 'WAV', sampleRate: 44100 };
const record = { stamp: '48/555/999/233/123', libraryKey: '48/998', destinationKey: '92/131',
  profile: 'flac', sampleRate: 44100, bitDepth: 16, compression: 5 };
assert.deepEqual(restoreJournal(JSON.stringify([{ ...record, file: 'ignored' }, null, { ...record, sampleRate: 1 },
  { ...record, profile: 'tags' }, { ...record, stamp: 'path' }, { ...record, compression: 10 }])), [record]);
assert.deepEqual(restoreJournal('['), []);
assert.deepEqual(restoreJournal('{}'), []);
assert.deepEqual(restoreJournal(JSON.stringify([{ ...record, libraryKey: undefined },
  { ...record, libraryKey: '1/2/3' }, { ...record, destinationKey: '' }, { ...record, profile: 'aac_256', bitDepth: 24 },
  { ...record, profile: 'cue-wav' }, { ...record, profile: 'archive' }])), []);
const recoveryFile = new Track('file://example', '声源.wav', '', { ...pcm, stamp: record.stamp });
assert.equal(matchJournal([record], [recoveryFile], 3)[0].source, undefined);
recoveryFile.libraryKey = record.libraryKey;
assert.equal(matchJournal([record], [recoveryFile], 3)[0].source, recoveryFile);
assert.equal(matchJournal([{ ...record, profile: 'mp3_320' }], [recoveryFile], 1)[0].source, undefined);
const linked = new Track('file://another', '链接.wav', '', { ...pcm, stamp: record.stamp });
linked.libraryKey = '9/10';
const matches = matchJournal([record, { ...record, libraryKey: '9/10' }, { ...record, libraryKey: '' }],
  [recoveryFile, linked], 3);
assert.deepEqual(matches.map(r => r.source), [recoveryFile, linked, recoveryFile]);
recoveryFile.info.stamp += '9';
assert.equal(matchJournal([record], [recoveryFile], 3)[0].source, undefined);
console.log('PASS interrupted conversions · stored fields · stale source · wrong library · codec availability');
for (const p of presets(3)) {
  assert.equal(p.accepts(t[0].info), p.id !== 'flac');
  assert.equal(p.accepts(pcm), p.id !== 'wav');
  assert.equal(p.accepts({ ...pcm, channels: 6 }), false);
  assert.equal(p.accepts({ ...pcm, stamp: '' }), false);
  assert.equal(p.accepts(t[3].info), false);
  assert.equal(p.accepts({ ...pcm, bits: 24, sampleRate: 96000 }), p.id === 'flac' || p.id === 'alac');
  assert.equal(p.accepts({ ...pcm, bits: 24 }), p.id === 'flac' || p.id === 'alac');
  assert.equal(p.accepts({ ...pcm, bits: 32 }), p.id === 'flac');
  assert.equal(p.accepts({ ...pcm, format: 'ALAC' }), p.id !== 'alac');
  assert.equal(p.accepts({ ...pcm, bits: 24, sampleRate: 96000 }, 48000, 16), true);
  assert.equal(p.accepts({ ...pcm, bits: 24, sampleRate: 96000 }, 0, 16), !p.capability);
  assert.equal(p.accepts({ ...pcm, bits: 24, sampleRate: 96000 }, 48000, 24), !p.capability);
  assert.equal(p.accepts(pcm, 8000, 16), false);
  assert.equal(p.accepts(pcm, 48000, 12), false);
  assert.equal(p.accepts({ ...pcm, bits: 32, format: 'ALAC' }, 48000, 16), false);
}
for (const list of [DEPTHS, RATES]) {
  for (const value of list) assert.equal(readOption(optionValue(value), list), value);
  for (const bad of [true, null, 'abcd', -1, '44000', '16.00', '']) assert.equal(readOption(bad, list), 0);
}
assert.equal(describeDsp(44100, 16), '44.1 kHz · 16 位');
const saved = { name: '随身', profile: 'aac_256', bitDepth: 16, sampleRate: 48000, compression: 4 };
assert.deepEqual(restorePresets('{'), []);
assert.deepEqual(restorePresets('{}'), []);
assert.deepEqual(restorePresets(JSON.stringify([null, saved, { ...saved, name: ' 随身 ' },
  { ...saved, name: '不可用', bitDepth: 24 }, { ...saved, name: '无效', profile: 'abc' },
  { ...saved, name: '一'.repeat(25) }, { ...saved, name: '错误', compression: -1 }])), [saved]);
assert.equal(restorePresets(JSON.stringify(Array.from({ length: 40 }, (_, i) =>
  ({ ...saved, name: String(i) })))).length, 32);
assert.deepEqual(filterTracks(t, '演奏 甲 乙', '', 2).map(s => s.title), ['开场', '夜曲', 'Za']);
assert.equal(filterTracks(t, 'ZA 测试').length, 1);
assert.equal(filterTracks(t, '日出', 'FLAC').length, 0);
assert.equal(filterTracks(t, '丙', 'AAC')[0], t[3]);
assert.deepEqual(t.map(s => s.title), ['Za', '夜曲', '开场', '日出']);
assert.equal(t[1].field(1), '甲 / 乙');
assert.equal(t[1].canSplit, true);
assert.equal(t[3].canEdit, true);
assert.equal(t[3].canSplit, false);
assert.equal(t[3].tagSuffix, 'm4a');
assert.equal(item('山', '甲', '集', '1', '1', 'ALAC').tagSuffix, 'm4a');
assert.equal(item('山', '甲', '集', '1', '1', 'MP3').tagSuffix, 'mp3');
assert.equal(albums(t).length, 2);
assert.equal(albums(t)[0].count, 3);
const stats = new Statistics(t);
assert.equal(stats.artists, 3);
assert.equal(stats.albums, 2);
assert.equal(stats.size, 400);
assert.equal(stats.durationMs, 52000);
assert.equal(stats.lyrics, 4);
assert.equal(stats.pictures, 4);
assert.deepEqual(stats.types.map(a => [a.name, a.count]), [['FLAC', 3], ['AAC', 1]]);
assert.equal(library.duration(3723123), '1:02:03');
assert.equal(library.duration(61990), '1:01');
assert.equal(library.audioName('歌.M4A'), true);
assert.equal(library.audioName('._歌.flac'), false);
assert.equal(library.audioName('a.wav.bak'), false);
assert.equal(quality(t[0].info), 'Lossless');
assert.equal(quality({ format: 'ALAC', sampleRate: 44100, bits: 24 }), 'Hi-Res Lossless');
assert.equal(quality({ format: 'AAC', sampleRate: 96000, bits: 24 }), 'AAC');

for (const [title, original, expected] of [
  ['01', '01 - song.wav', '01'], ['', '01 - song.wav', 'song'], ['', '01 试音.wav', '试音'],
  ['', '1984.wav', '1984'], ['A/B: C?* ', '', 'A_B_ C__'], ['CON.txt', '', '_CON.txt'],
  ['LPT²', '', '_LPT²'], ['.hidden', '', '_.hidden'], ['..', '', '_'], ['  ', '音乐#1 %.wav', '音乐#1 %'],
  ['😀'.repeat(100), '', '😀'.repeat(45)], ['楚'.repeat(150), '', '楚'.repeat(60)], ['a'.repeat(151), '', 'a'.repeat(150)]
]) assert.equal(transcodeStem(title, original), expected);
assert.equal(stampFor('00:01:23.05'), '[01:23.05]');
assert.equal(stampFor('4.50s'), '[00:04.50]');
assert.equal(stampFor('bad'), '');
assert.equal(shift('[00:01.20]甲\n[00:59.997]乙', 100), '[00:01.30]甲\n[01:00.097]乙');
assert.equal(shift('[00:00.02]a', -100), '[00:00.00]a');
assert.equal(shift('plain lyrics', 100), 'plain lyrics');

const link = 'https://music.apple.com/cn/album/test/100?i=99&l=zh';
const result = parseLinks('[试听](' + link + ') https://music.apple.com/cn/song/99 ' +
  'https://music.apple.com/us/playlist/test/pl.ab-1 https://music.apple.com/cn/artist/2 ' +
  'https://music.apple.com/us/album/100');
assert.deepEqual(result.map(i => i.kind), ['歌曲', '歌单', '艺人', '专辑']);
assert.equal(result[0].identifier, '99');
assert.equal(Object.hasOwn(result[0], 'url'), false);
for (const s of ['https://music.apple.com.example.org/cn/song/1', 'file:///dev/null', 'http://music.apple.com/cn/song/1',
                 'https://music.apple.com@other.invalid/cn/song/1', 'https://music.apple.com/cn/album/abc',
                 'https://music.apple.com/cn/song/123\\file', link + ' broken']) {
  assert.throws(() => parseLinks(s));
}
assert.equal(harmonyVersion('v0.1.0+harmonyos'), '0.1.0');
for (const tag of ['v1.2.3+windows', 'v0.4.1+macos', 'v3.0.0', 'v0.0.1-beta+harmonyos',
                   'v02.3.4+harmonyos', 'v0.1.0+harmonyos.1']) assert.equal(harmonyVersion(tag), '');
console.log('PASS library · albums · statistics · quality · names · lyrics · links · platform tags');
const { archivePlan, sameSizes, duplicateSets } = require(resolve(directory, 'Organize.js'));
const copies = [t[0], t[1], item('Za', '甲', '演奏会', '02')];
assert.deepEqual(archivePlan(copies).map(a => !!a.reason), [true, false, true]);
assert.equal(archivePlan(copies)[0].relative, '测试组合/演奏会/02 - Za.flac');
assert.equal(sameSizes(copies).length, 3);
assert.equal(sameSizes([t[0]]).length, 0);
assert.deepEqual(duplicateSets(copies, ['x', 'y', 'x'])[0].tracks, [copies[0], copies[2]]);
assert.equal(duplicateSets(copies, ['', 'x', '']).length, 0);
if (parity) {
  const reference = JSON.parse(readFileSync(parity, 'utf8'));
  for (const [name, data] of Object.entries(reference)) {
    for (const [title, path, expected] of data.names) assert.equal(transcodeStem(title, path), expected);
    for (const [format, sampleRate, bits, expected] of data.quality)
      assert.equal(quality({ format, sampleRate, bits }), expected);
    for (const [time, expected] of data.lyrics) assert.equal(stampFor(time), expected);
    for (const [title, artist, album, track, expected] of data.archive) {
      const song = item(title, artist, album, track);
      song.info.fields[3] = [artist];
      assert.equal(archivePlan([song])[0].relative, expected);
    }
    console.log('PASS', name, data.archive.length, 'archive names,', data.names.length, 'filenames,', data.quality.length, 'format badges,',
                data.lyrics.length, 'TTML timestamps');
  }
}
const { cueTime, parseCue } = require(resolve(directory, 'Cue.js'));
const sheet = ['REM GENRE "Piano"', 'REM DATE 2001', 'PERFORMER "乙"', 'TITLE "现场"', 'FILE "夜曲.flac" WAVE',
  'TRACK 01 AUDIO', ' TITLE "第一首"', 'INDEX 01 00:00:00', 'TRACK 02 AUDIO',
  'INDEX 00 00:02:00', 'INDEX 01 00:02:31', 'TRACK 09 AUDIO', 'INDEX 01 00:09:74'].join('\n');
const read = s => parseCue(t[1], 'file://docs/example/show.cue', s, 'show.cue');
const cue = read(sheet);
assert.equal(cue.title, '现场');
assert.equal(cue.parts.length, 3);
assert.equal(cue.parts[0].endTick, 181);
assert.equal(cue.parts[0].edits[1], ''); // Do not flatten the input's multi-valued artist.
assert.equal(cue.parts[0].edits[6], '2001');
assert.equal(cue.parts[1].firstTick, 181);
assert.equal(cue.parts[1].title, 'Track 02');
assert.equal(cueTime(cue.parts[2].firstTick), '00:09:74');
assert.equal(cue.parts[2].endTick, -1);
for (const bad of ['','INDEX 01 00:00:00',sheet.replace('夜曲.flac','../夜曲.flac'),
  sheet.replace('夜曲.flac','不同.flac'),sheet.replace('TRACK 02','TRACK 01'),sheet.replace('AUDIO','DATA'),
  sheet.replace('02:31','00:00'),sheet.replace('09:74','09:75'),sheet.replace('09:74','13:00'),
  sheet.replace('09:74','60:00'),sheet.replace('INDEX 01','INDEX 00'), sheet + '\nFILE "other.wav" WAVE',
  sheet + '\nINDEX 01 00:12:00']) assert.throws(() => read(bad));
console.log('PASS single-file CUE · INDEX 01 · gap boundaries · metadata and path checks');

const { shareSuffix, insideShareCard, TapPermit, TAP_LIFETIME_MS } = require(resolve(directory, 'Sharing.js'));
function shareItem(name = '01 - 乐曲 #1 & 100%.wav', format = 'WAV') {
  const value = new library.Track('file://docs/my-folder/' + encodeURIComponent(name), name, 'my-folder',
    { stamp: '2/574/162/1/765', format, size: 162 });
  value.libraryKey = '4/87';
  value.libraryUri = 'file://docs/my-folder';
  return value;
}
for (const [file, codec, expected] of [
  ['乐曲.WAV', 'WAV', '.wav'], ['一.flac', 'FLAC', '.flac'], ['一.m4a', 'ALAC', '.m4a'],
  ['二.M4A', 'AAC', '.m4a'], ['三.mp3', 'MP3', '.mp3'], ['一.mp4', 'ALAC', ''],
  ['一.flac', 'MP3', ''], ['../乐曲.WAV', 'WAV', ''], ['错\u202e.wav', 'WAV', '']
]) assert.equal(shareSuffix(shareItem(file, codec)), expected, file);
for (const mutation of [t => { t.uri = 'https://example.com/x.wav' }, t => { t.info.stamp = '' },
  t => { t.info.size = 0 }, t => { t.info.size = Infinity }, t => { t.name = '.wav' }]) {
  const track = shareItem();
  mutation(track);
  assert.equal(shareSuffix(track), '');
}
const shareBaseline = shareItem();
const permit = new TapPermit(shareBaseline, 12, 1234);
assert.ok(permit.take(shareBaseline, 12, 1234 + TAP_LIFETIME_MS - 1));
assert.ok(!permit.take(shareBaseline, 12, 1234));
for (const [win, time] of [[11, 1234], [12, 1233], [12, 1234 + TAP_LIFETIME_MS], [12, NaN]]) {
  assert.ok(!new TapPermit(shareBaseline, 12, 1234).take(shareBaseline, win, time));
}
for (const mutate of [t => { t.info.stamp += '2' }, t => { t.uri += '2' }, t => { t.libraryKey += '2' },
  t => { t.libraryUri += '2' }]) {
  const track = shareItem();
  mutate(track);
  assert.ok(!new TapPermit(shareBaseline, 12, 1234).take(track, 12, 1234));
}
assert.ok(insideShareCard(0, -30, 0, -30, 500, 240));
for (const [x, y] of [[-1, -30], [0, -31], [500, 0], [15, 210], [NaN, 0]]) {
  assert.ok(!insideShareCard(x, y, 0, -30, 500, 240));
}
assert.ok(!insideShareCard(1, 1, 0, 0, Infinity, 240));
console.log('PASS local audio share types · window, time, point, media and source checks · one use');

// Native drop dispatch and matching stay deterministic without device services.
const { DropPlan, Attachment, MatchSet, suggest } = require(resolve(directory, 'DropPlan.js'));
const { cueTrack } = require(resolve(directory, 'Cue.js'));
const tagsDrop = new DropPlan(3), convertDrop = new DropPlan(2), libraryDrop = new DropPlan(4);
for (const plan of [tagsDrop, convertDrop, libraryDrop]) {
  for (const name of ['夜曲.FLAC','夜曲.FLAC','夜曲.TTML','夜曲.lrc','夜曲.JPEG','夜曲.cue','unknown.zip']) {
    plan.add('file://docs/example/'+name, name);
  }
  plan.add('https://example.com/hi.mp3','hi.mp3');
  plan.add('file://docs/example.folder', 'example.folder', true);
  assert.deepEqual(plan.audio, ['file://docs/example/夜曲.FLAC']);
  assert.deepEqual(plan.folders, ['file://docs/example.folder']);
}
assert.equal(tagsDrop.extras.length, 3);
assert.equal(tagsDrop.cues.length, 0);
assert.equal(tagsDrop.skipped, 2);
assert.equal(convertDrop.extras.length, 0);
assert.equal(convertDrop.cues.length, 1);
assert.equal(libraryDrop.extras.length + libraryDrop.cues.length, 0);
assert.equal(cueTrack(sheet, t), t[1]);
assert.throws(() => cueTrack(sheet, [t[1],t[1]]));
assert.throws(() => cueTrack(sheet.replace('夜曲.flac','../夜曲.flac'), t));
assert.throws(() => cueTrack(sheet, [t[0]]));
const local = new Attachment('file://docs/example/夜曲.TTML', '夜曲.TTML');
const far = new Attachment('file://other/example/夜曲.lrc', '夜曲.lrc');
const bad = new Attachment('file://docs/example/另一首.lrc', '另一首.lrc');
const blank = new Track('file://docs/music/夜曲.mp3', '夜曲.mp3', 'music', {
  ...t[0].info, fields: Array.from({length:9}, () => []), covers:0, format:'MP3'
});
const both = new MatchSet([t[1], blank], [far,local,bad]);
assert.equal(both.unmatched, 2);
assert.deepEqual(both.rows[0].lyrics, [local]);
assert.deepEqual(both.rows[1].lyrics, []);
for (const extras of [[far,local],[local,far],[local,local,far]]) {
  assert.deepEqual(new MatchSet([t[1]],extras).rows[0].lyrics,[local]);
}
const conflicts = new MatchSet([t[1]],tagsDrop.extras);
assert.ok(conflicts.rows[0].conflicts);
assert.equal(conflicts.rows[0].pictures.length,1);
assert.equal(new MatchSet([blank],[bad]).unmatched,1);
assert.equal(new MatchSet([blank],[bad],true).rows[0].manual,true);
const lyric = '[ti:夜曲]\n[ar:甲]\n[al:演奏会]\n[01:00.00]第一句';
const none = library.emptyEdits();
assert.equal(suggest(t[1], [], none, [], lyric, 'a.lrc').count,0);
const suggestions = suggest(blank, [], none, [], lyric,'a.lrc');
assert.deepEqual(suggestions.values.slice(0,3),['夜曲','甲','演奏会']);
assert.equal(suggestions.values[8],lyric);
const hand = suggest(blank, [], ['手动'],[true,true],lyric, 'a.lrc');
assert.deepEqual(hand.values.slice(0,3),['','','演奏会']);
assert.equal(suggest(blank, [], none, [], lyric+'\n[ar:乙]','a.lrc').values[1],'');
const reference = item('夜曲','甲','演奏会','4/12');
reference.info.fields[1] = ['甲'];
assert.equal(suggest(blank,[reference],none,[],lyric,'f').values[4],'4/12');
assert.equal(suggest(blank,[reference,reference],none,[],lyric,'f').values[4],'');
reference.info.durationMs += 3001;
assert.equal(suggest(blank,[reference],none,[],lyric,'f').values[4],'');
console.log('Drag dispatch, Cue selection, local tag suggestions and sidecar conflicts passed');
