import { fileIo as fs, hash } from '@kit.CoreFileKit';
import nativeAudio from 'libworkbench.so';
import { Track } from '../core/Library';
import { ArchiveItem, archivePlan, DuplicateSet, duplicateSets, sameSizes } from '../core/Organize';
import { filePath, openTrack, releaseFile } from './Files';

async function checksum(track: Track, stopped: () => boolean): Promise<string> {
  const file = await openTrack(track.uri);
  try {
    if (nativeAudio.fileStamp(file.fd) !== track.info.stamp) return '';
    const stream = hash.createHash('sha256');
    const block = new ArrayBuffer(262144);
    let done = 0;
    while (done < track.info.size) {
      if (stopped()) return '';
      const bytes = await fs.read(file.fd, block, { length: Math.min(track.info.size - done, block.byteLength) });
      if (bytes <= 0) return '';
      stream.update(bytes === block.byteLength ? block : block.slice(0, bytes));
      done += bytes;
    }
    if (nativeAudio.fileStamp(file.fd) !== track.info.stamp) return '';
    return stream.digest();
  } catch (_) {
    // A failed read is a skipped item, never a duplicate.
    return '';
  } finally {
    await releaseFile(file);
  }
}

@ObservedV2
export class Organizer {
  @Trace view: number = 0;
  @Trace busy: boolean = false;
  @Trace scanned: number = 0;
  @Trace total: number = 0;
  @Trace skipped: number = 0;
  @Trace plan: ArchiveItem[] = [];
  @Trace matches: DuplicateSet[] = [];
  @Trace output: string = '';
  @Trace key: string = '';
  private generation: number = 0;

  @Computed get ready(): ArchiveItem[] {
    return this.plan.filter((entry: ArchiveItem) => !entry.reason);
  }

  reset(): void {
    this.generation++;
    this.view = 0;
    this.busy = false;
    this.plan = [];
    this.matches = [];
    this.output = '';
    this.key = '';
    this.scanned = 0;
    this.skipped = 0;
    this.total = 0;
  }

  async preview(tracks: Track[], output: string, key: string): Promise<void> {
    this.reset();
    const current = this.generation;
    this.view = 1;
    this.total = tracks.length;
    this.output = output;
    this.key = key;
    this.busy = true;
    const plan = archivePlan(tracks);
    if (output) {
      // Advisory only. The native writer opens each subdirectory separately
      // with O_NOFOLLOW and takes the final name with O_EXCL.
      for (const entry of plan) {
        if (current !== this.generation) return;
        if (!entry.reason) {
          try {
            const stem = filePath(output) + '/' + entry.base;
            if (await fs.access(stem + '.' + entry.suffix)) entry.reason = '目标已存在';
            else if (await fs.access(stem + '.lrc') || await fs.access(stem + '.ttml') ||
              await fs.access(stem + '.LRC') || await fs.access(stem + '.TTML')) {
              entry.reason = '目标已有独立歌词';
            }
          } catch (_) {
            entry.reason = '无法检查目标位置';
          }
        }
        if (current !== this.generation) return;
        this.scanned++;
      }
    }
    if (current !== this.generation) return;
    this.plan = plan;
    this.busy = false;
  }

  async duplicates(tracks: Track[]): Promise<void> {
    this.reset();
    const current = this.generation;
    this.view = 2;
    this.busy = true;
    const candidates = sameSizes(tracks);
    this.skipped = tracks.filter((t: Track) => !t.info.stamp || !t.info.size).length;
    this.total = candidates.length;
    const values: string[] = [];
    for (const track of candidates) {
      let sum = '';
      try {
        sum = await checksum(track, () => current !== this.generation);
      } catch (_) {
        sum = '';
      }
      if (current !== this.generation) return;
      if (!sum) this.skipped++;
      values.push(sum);
      this.scanned++;
    }
    if (current !== this.generation) return;
    this.matches = duplicateSets(candidates, values);
    this.busy = false;
  }
}
