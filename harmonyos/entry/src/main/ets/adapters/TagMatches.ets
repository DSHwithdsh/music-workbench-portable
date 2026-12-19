import { Attachment, MatchSet, Suggestion, suggest, TrackMatch } from '../core/DropPlan';
import { Track } from '../core/Library';
import { readSidecar } from './Files';
import { ttml } from './LyricReader';

@ObservedV2
export class TagMatches {
  @Trace batch: MatchSet = new MatchSet([], []);
  @Trace reviewing: boolean = false;
  @Trace busy: boolean = false;
  @Trace row?: TrackMatch;
  @Trace lyricIndex: number = -1;
  @Trace pictureIndex: number = -1;
  @Trace result: Suggestion = new Suggestion();
  @Trace picture?: Attachment;
  private request: number = 0;

  clear(): void {
    this.close();
    this.batch = new MatchSet([], []);
  }

  close(): void {
    ++this.request;
    this.reviewing = false;
    this.busy = false;
    this.row = undefined;
    this.picture = undefined;
    this.result = new Suggestion();
  }

  open(track: Track): void {
    this.close();
    const row = this.batch.byUri.get(track.uri) ?? new TrackMatch(track);
    this.row = row;
    this.lyricIndex = row.lyrics.length === 1 ? 0 : -1;
    this.pictureIndex = row.pictures.length === 1 ? 0 : -1;
    this.reviewing = true;
  }

  async refresh(tracks: Track[], drafts: string[], touched: boolean[], hasPicture: boolean): Promise<void> {
    const row = this.row;
    if (!row || !this.reviewing) return;
    const id = ++this.request;
    this.busy = true;
    this.result = new Suggestion();
    this.picture = undefined;
    const lyric = row.lyrics[this.lyricIndex];
    let text = '';
    let failed = false;
    if (lyric) {
      try {
        const original = await readSidecar(lyric.uri);
        text = /\.ttml$/i.test(lyric.name) ? ttml(original) : original;
        if (!text.trim()) failed = true;
      } catch (_) {
        failed = true;
      }
    }
    if (id !== this.request) return;
    const result = suggest(row.track, tracks, drafts, touched, text, lyric?.name ?? '');
    if (failed) result.notes.push('无法读取歌词，请检查授权及 UTF-8 文本格式');
    if (row.manual) result.notes.push('文件名不一致，请核对当前曲目后再采用');
    if (this.batch.unmatched > 0) result.notes.push('本批未采用 ' + this.batch.unmatched.toString() + ' 个重名或未匹配附件');
    if (row.conflicts) result.notes.push('同名候选有多个，未选择的类型不会写入编辑稿');
    const picture = row.pictures[this.pictureIndex];
    if (picture) {
      if (row.track.info.covers || hasPicture) result.notes.push('已有封面，已保留');
      else this.picture = picture;
    }
    this.result = result;
    this.busy = false;
  }
}
