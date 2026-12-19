import { fileIo as fs } from '@kit.CoreFileKit';
import { media } from '@kit.MediaKit';
import { BusinessError, deviceInfo } from '@kit.BasicServicesKit';
import nativeAudio from 'libworkbench.so';
import { Track } from '../core/Library';
import { errorCode, openFolder, openTrack, releaseFile } from './Files';
import { Settings } from './Settings';

@ObservedV2
export class Playback {
  @Trace track?: Track;
  @Trace state: string = 'idle';
  @Trace position: number = 0;
  @Trace duration: number = 0;
  @Trace failure: string = '';
  cache: string = '';
  @Trace preparingPreview: boolean = false;
  private previewFd: number = -1;
  private previewId: number = 0;
  private usingPreview: boolean = false;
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
    // Native ALAC decoding starts at API 22. Below it, prepare can reject
    // before the player posts the unsupported-format callback.
    const preview = track.info.format === 'ALAC' && !!track.info.stamp && deviceInfo.sdkApiVersion < 22;
    await this.begin(track, preview);
  }

  private async decode(file: fs.File, track: Track, token: number): Promise<number> {
    const directory = await openFolder(this.cache);
    try {
      if (token !== this.generation) return -1;
      // Positive IDs belong to queued file writes. A switch cancels only this preview.
      this.previewId = -token;
      return await nativeAudio.previewAlac(file.fd, directory.fd, -token, track.info.stamp);
    } finally {
      if (this.previewId === -token) this.previewId = 0;
      await releaseFile(directory);
    }
  }

  private async begin(track: Track, preview: boolean): Promise<void> {
    const token = ++this.generation;
    // Publish the pending source before release yields. Disconnects must
    // cancel the new track even if the previous player's release is slow.
    const releasing = this.dispose();
    this.track = track;
    this.usingPreview = preview;
    this.preparingPreview = preview;
    this.duration = track.info.durationMs;
    this.failure = '';
    this.state = 'loading';
    await releasing;
    if (token !== this.generation) return;
    let file: fs.File | undefined = undefined;
    let temporary = -1;
    try {
      file = await openTrack(track.uri);
      if (token !== this.generation) return;
      if (track.info.stamp && nativeAudio.fileStamp(file.fd) !== track.info.stamp) {
        if (this.generation === token) {
          this.preparingPreview = false;
          this.track = undefined;
          this.state = 'idle';
          this.duration = 0;
          this.failure = '曲目文件已变化，请重新扫描';
          this.settings.log(this.failure);
        }
        return;
      }
      let length = track.info.size;
      if (preview) {
        this.settings.log('正在本地解码 ALAC 试听');
        temporary = await this.decode(file, track, token);
        if (token !== this.generation) return;
        length = (await fs.stat(temporary)).size;
        if (token !== this.generation) return;
      }
      let player: media.AVPlayer;
      if (canIUse('SystemCapability.Multimedia.Media.Core') && canIUse('SystemCapability.Multimedia.Media.AVPlayer')) {
        player = await media.createAVPlayer();
      } else {
        throw new Error('无法使用播放器');
      }
      if (token !== this.generation) {
        await player.release();
        return;
      }
      this.player = player;
      const descriptor = preview ? temporary : file.fd;
      if (preview) {
        this.previewFd = temporary;
        temporary = -1;
      } else {
        this.file = file;
        file = undefined;
      }
      player.on('stateChange', (state: media.AVPlayerState) => {
        if (token !== this.generation) return;
        this.state = state;
        if (state === 'initialized') {
          player.prepare().catch((error: BusinessError) => this.fail(token, error));
        } else if (state === 'prepared') {
          this.preparingPreview = false;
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
          if (this.previewFd >= 0) {
            // Free private PCM at EOF. Replaying will prepare a fresh file.
            ++this.generation;
            this.dispose();
            this.state = 'completed';
            this.duration = track.info.durationMs;
            this.position = this.duration;
          }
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
      player.fdSrc = { fd: descriptor, offset: 0, length: length };
    } catch (error) {
      this.fail(token, error as BusinessError);
    } finally {
      if (file) await releaseFile(file);
      if (temporary >= 0) await this.closePreview(temporary);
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
    if (error.code === 5400106 && !this.usingPreview && this.track?.info.format === 'ALAC' &&
      this.track.info.stamp && this.cache) {
      this.begin(this.track, true);
      return;
    }
    const wasPreview = this.usingPreview;
    ++this.generation;
    this.dispose();
    this.failure = (wasPreview ? 'ALAC 试听失败，请检查文件和暂存空间' : '试听失败，请检查授权或格式') + errorCode(error);
    this.settings.log(this.failure);
  }

  private async closePreview(fd: number): Promise<void> {
    try {
      await fs.close(fd);
    } catch (error) {
      this.settings.log('释放试听临时文件失败' + errorCode(error as BusinessError));
    }
  }

  private async dispose(): Promise<void> {
    if (this.previewId) {
      nativeAudio.control(this.previewId, 'cancel');
      this.previewId = 0;
    }
    const preview = this.previewFd;
    this.previewFd = -1;
    this.preparingPreview = false;
    this.usingPreview = false;
    const previous = this.player;
    const handle = this.file;
    this.player = undefined;
    this.file = undefined;
    this.position = 0;
    this.duration = 0;
    this.dragging = false;
    this.state = 'idle';
    if (previous) await previous.release().catch(() => {});
    if (handle) await releaseFile(handle);
    if (preview >= 0) await this.closePreview(preview);
  }
}
