import { emptyEdits, Track, transcodeStem, two } from './Library';

class CueFields {
  title: string = '';
  performer: string = '';
  date: string = '';
  genre: string = '';

  setField(key: string, text: string): void {
    const value = text.replace(/^"|"$/g, '').trim();
    if (key === 'TITLE') this.title = value;
    if (key === 'PERFORMER') this.performer = value;
    if (key === 'DATE') this.date = value;
    if (key === 'GENRE') this.genre = value;
  }
}

export class CuePart extends CueFields {
  index: number;
  firstTick: number = -1;
  endTick: number = -1;
  edits: string[] = emptyEdits();

  constructor(index: number) {
    super();
    this.index = index;
  }

  get stem(): string { return transcodeStem(this.title, ''); }
}

export class CueSheet extends CueFields {
  source: Track;
  uri: string;
  text: string;
  parts: CuePart[] = [];

  constructor(source: Track, uri: string, text: string) {
    super();
    this.source = source;
    this.uri = uri;
    this.text = text;
  }
}

export function cueTime(ticks: number): string {
  return two(ticks / 4500) + ':' + two(ticks / 75 % 60) + ':' + two(ticks % 75);
}

// A dropped CUE may select only an unambiguous member of the explicit batch.
// The full parser below must still validate every directive. Never resolve FILE as a path.
export function cueTrack(text: string, tracks: Track[]): Track {
  const file = /^\s*FILE\s+(?:"([^"\r\n]+)"|([^"\r\n]+?))\s+\S+[ \t]*\r?$/im.exec(text);
  if (!file) throw new Error('CUE 未指定整轨文件');
  const name = (file[1] || file[2]).toLowerCase();
  const matches = tracks.filter((track: Track) => track.canSplit && track.name.toLowerCase() === name);
  if (matches.length > 1) throw new Error('有多个同名整轨，请只拖入对应的一个文件');
  if (!matches.length) throw new Error('CUE 与音频不符，请一起拖入对应的 WAV 或 FLAC');
  return matches[0];
}

// Adapted from freac_engine.parse_cue at the 0.4.1 tags. FILE is never opened.
// Only use the already authorized, explicitly selected track; reject references to other paths.
export function parseCue(source: Track, uri: string, text: string, fallback: string): CueSheet {
  if (!source.canEdit || !source.info.stamp) throw new Error('请先选择整轨 WAV 或 FLAC');
  const sheet = new CueSheet(source, uri, text);
  let reference = '';
  let current: CuePart | undefined = undefined;
  for (const line of text.replace(/^\uFEFF/, '').split(/\r\n?|\n/)) {
    if (/^\s*REM\s+/i.test(line) && !/^\s*REM\s+(DATE|GENRE)\s+/i.test(line)) continue;
    const match = /^\s*(?:REM\s+)?(DATE|GENRE|TITLE|PERFORMER|FILE|TRACK|INDEX)\s+(.+?)\s*$/i.exec(line);
    if (!match) continue;
    const key = match[1].toUpperCase();
    const value = match[2];
    if (key === 'FILE') {
      const file = /^(?:"([^"]+)"|([^"]+?))\s+\S+$/.exec(value);
      if (!file || reference || current) throw new Error('请选择引用单个音频文件的整轨 CUE');
      reference = file[1] || file[2];
      if (/[\/\\:\x00-\x1f]/.test(reference) || reference.toLowerCase() !== source.name.toLowerCase()) {
        throw new Error('CUE 引用与当前曲目不符，请选中同名整轨文件');
      }
    } else if (key === 'TRACK') {
      const track = /^(\d+)\s+AUDIO$/i.exec(value);
      const number = track ? Number(track[1]) : 0;
      if (!reference || number < 1 || number > 99 || (current && number <= current.index)) {
        throw new Error('CUE 音轨编号或类型无效');
      }
      current = new CuePart(number);
      sheet.parts.push(current);
    } else if (key === 'INDEX') {
      // As on Windows and macOS, keep INDEX 00 pregaps at the end of the preceding track.
      if (!/^01(?:\s|$)/.test(value)) continue;
      const index = /^01\s+(\d+):(\d{2}):(\d{2})$/.exec(value);
      if (!current || !index || Number(index[2]) >= 60 || Number(index[3]) >= 75 || current.firstTick >= 0) {
        throw new Error('CUE INDEX 01 无效');
      }
      const ticks = (Number(index[1]) * 60 + Number(index[2])) * 75 + Number(index[3]);
      if (!Number.isSafeInteger(ticks) || ticks > 2147483647) throw new Error('CUE 时间超出范围');
      current.firstTick = ticks;
    } else if (current) {
      current.setField(key, value);
    } else {
      sheet.setField(key, value);
    }
  }
  if (!sheet.parts.length || sheet.parts.some((p: CuePart) => p.firstTick < 0)) {
    throw new Error('CUE 缺少音轨或 INDEX 01');
  }
  sheet.title = sheet.title || fallback.replace(/\.cue$/i, '');
  for (let i = 0; i < sheet.parts.length; ++i) {
    const part = sheet.parts[i];
    if (i + 1 < sheet.parts.length) part.endTick = sheet.parts[i + 1].firstTick;
    if ((part.endTick !== -1 && part.endTick <= part.firstTick) || part.firstTick * 1000 >= source.info.durationMs * 75) {
      throw new Error('音轨起点应递增且小于整轨时长');
    }
    part.title = part.title || 'Track ' + two(part.index);
    part.performer = part.performer || sheet.performer;
    const edits = [part.title, part.performer, sheet.title, sheet.performer, part.index.toString(),
      '', part.date || sheet.date, part.genre || sheet.genre, ''];
    // Multi-value fields stay intact even if the sheet provides a single replacement.
    part.edits = edits.map((value: string, n: number) => source.info.fields[n].length > 1 ? '' : value);
  }
  return sheet;
}
