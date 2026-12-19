import { fileIo as fs } from '@kit.CoreFileKit';
import { media } from '@kit.MediaKit';
import { BusinessError } from '@kit.BasicServicesKit';
import nativeAudio from 'libworkbench.so';
import { Track } from '../core/Library';
import { errorCode, openTrack } from './Files';
import { Settings } from './Settings';

@ObservedV2
export class Playback {
  @Trace track?: Track;
  @Trace state: string = 'idle';
  @Trace position: number = 0;
  @Trace duration: number = 0;
  @Trace failure: string = '';
  private player?: media.AVPlayer;
  private file?: fs.File;
  private generation: number = 0;
  private settings: Settings;
  private dragging: boolean = false;

  constructor(settings: Settings) {
    this.settings = settings;
  }

  async toggle(track: Track): Promise<void> {
    const current = this.player;
    const id = this.generation;
    if (current && this.track?.uri === track.uri) {
      try {
        if (current.state === 'playing') {
          await current.pause();
        } else if (current.state === 'paused' || current.state === 'completed') {
          await current.play();
        }
      } catch (error) {
        this.fail(id, error as BusinessError);
      }
      return;
    }
    const token = ++this.generation;
    await this.dispose();
    if (token !== this.generation) return;
    this.track = track;
    this.duration = track.info.durationMs;
    this.failure = '';
    this.state = 'loading';
    let file: fs.File | undefined = undefined;
    try {
      file = await openTrack(track.uri);
      if (track.info.stamp && nativeAudio.fileStamp(file.fd) !== track.info.stamp) {
        await fs.close(file).catch(() => {});
        if (this.generation === token) {
          this.track = undefined;
          this.state = 'idle';
          this.duration = 0;
          this.failure = '曲目文件已变化，请重新扫描';
          this.settings.log(this.failure);
        }
        return;
      }
      let player: media.AVPlayer;
      if (canIUse('SystemCapability.Multimedia.Media.Core') && canIUse('SystemCapability.Multimedia.Media.AVPlayer')) {
        player = await media.createAVPlayer();
      } else {
        throw new Error('无法使用播放器');
      }
      if (token !== this.generation) {
        await player.release();
        await fs.close(file);
        return;
      }
      this.player = player;
      this.file = file;
      file = undefined;
      player.on('stateChange', (state: media.AVPlayerState) => {
        if (token !== this.generation) return;
        this.state = state;
        if (state === 'initialized') {
          player.prepare().catch((error: BusinessError) => this.fail(token, error));
        } else if (state === 'prepared') {
          this.duration = player.duration > 0 ? player.duration : track.info.durationMs;
          try {
            player.setVolume(this.settings.volume / 100);
            player.play().catch((error: BusinessError) => this.fail(token, error));
          } catch (error) {
            this.fail(token, error as BusinessError);
          }
        } else if (state === 'playing') {
          this.settings.log('正在试听 · ' + track.info.format);
        } else if (state === 'paused') {
          this.settings.log('已暂停试听');
        } else if (state === 'completed') {
          this.position = this.duration;
          this.settings.log('本曲试听结束');
        }
      });
      player.on('timeUpdate', (time: number) => {
        if (token === this.generation && !this.dragging) this.position = Math.max(0, time);
      });
      player.on('durationUpdate', (ms: number) => {
        if (token === this.generation && ms > 0) this.duration = ms;
      });
      player.on('seekDone', (time: number) => {
        if (token === this.generation) {
          this.position = Math.max(0, time);
          this.settings.log('已定位至 ' + Math.floor(time / 1000).toString() + ' 秒');
        }
      });
      player.on('error', (error: BusinessError) => this.fail(token, error));
      player.fdSrc = { fd: this.file.fd, offset: 0, length: track.info.size };
    } catch (error) {
      if (file) await fs.close(file).catch(() => {});
      this.fail(token, error as BusinessError);
    }
  }

  seek(position: number, commit: boolean): void {
    this.position = position;
    this.dragging = !commit;
    if (!commit) return;
    try {
      if (!this.player || this.duration <= 0) return;
      if (canIUse('SystemCapability.Multimedia.Media.Core')) {
        this.player?.seek(Math.min(Math.round(position), this.duration - 1), media.SeekMode.SEEK_CLOSEST);
      }
    } catch (_) {
      this.settings.log('当前格式无法定位');
    }
  }

  volume(value: number): void {
    this.settings.volume = Math.round(value);
    this.settings.saveSoon();
    if (this.state === 'playing' || this.state === 'paused') {
      try {
        this.player?.setVolume(this.settings.volume / 100);
      } catch (_) {
        this.settings.log('本次调整音量失败');
      }
    }
  }

  stop(): void {
    ++this.generation;
    this.dispose();
    this.failure = '';
    this.track = undefined;
  }

  private fail(token: number, error: BusinessError): void {
    if (token !== this.generation) return;
    ++this.generation;
    this.dispose();
    this.failure = '试听失败，请检查授权或格式' + errorCode(error);
    this.settings.log(this.failure);
  }

  private async dispose(): Promise<void> {
    const previous = this.player;
    const handle = this.file;
    this.player = undefined;
    this.file = undefined;
    this.position = 0;
    this.duration = 0;
    this.dragging = false;
    this.state = 'idle';
    if (previous) await previous.release().catch(() => {});
    if (handle) await fs.close(handle).catch(() => {});
  }
}
