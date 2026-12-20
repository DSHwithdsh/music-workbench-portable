import { hilog } from '@kit.PerformanceAnalysisKit';
import { util } from '@kit.ArkTS';
import { common } from '@kit.AbilityKit';
import { fileIo as fs, fileShare, fileUri, picker } from '@kit.CoreFileKit';
import { unifiedDataChannel, uniformTypeDescriptor, uniformDataStruct } from '@kit.ArkData';
import { media } from '@kit.MediaKit';
import { image } from '@kit.ImageKit';
import { BusinessError, deviceInfo } from '@kit.BasicServicesKit';
import nativeAudio from 'libworkbench.so';
import { audioName, Details, Track } from '../core/Library';

export function errorCode(error: BusinessError): string {
  return error.code ? '（' + error.code.toString() + '）' : '';
}

export async function choose(context: common.UIAbilityContext, folder: boolean,
  sidecar: string = '', multiFolder: boolean = false): Promise<string[]> {
  const dialog = new picker.DocumentViewPicker(context);
  const options = new picker.DocumentSelectOptions();
  options.maxSelectNumber = folder || sidecar.length > 0 ? 1 : 500;
  options.selectMode = folder ? picker.DocumentSelectMode.FOLDER : picker.DocumentSelectMode.FILE;
  if (folder && multiFolder && deviceInfo.sdkApiVersion >= 26 &&
    canIUse('SystemCapability.FileManagement.UserFileService.FolderSelection')) {
    if (deviceInfo.apiAvailable('26.0.0')) {
      options.allowsMulFolderSelection = true;
      hilog.info(0, 'MusicWorkbench', '系统文件夹多选已请求');
      options.maxSelectNumber = 500;
    }
  }
  if (!folder) {
    options.fileSuffixFilters = sidecar === 'plugin' ? ['Navidrome 扩展|.hsp'] :
      sidecar === 'report' ? ['任务报告或成品清单|.json'] : sidecar === 'amdl' ? ['连接文件|.json'] : sidecar === 'picture' ? ['封面|.png,.jpg,.jpeg'] : sidecar === 'cue' ? ['分轨表|.cue'] : sidecar === 'lyrics' ? ['歌词|.lrc,.ttml'] :
      ['音频|.wav,.flac,.m4a,.mp4,.mp3,.aac,.opus,.wv', '所有文件|.*'];
  }
  const selected = await dialog.select(options);
  if (folder) hilog.info(0, 'MusicWorkbench', '系统选择目录数 · %{public}d', selected.length);
  return selected;
}

export function filePath(uri: string): string {
  return uri.startsWith('file://') ? new fileUri.FileUri(uri).path : uri;
}

export function folderName(uri: string): string {
  if (!uri) return '';
  try {
    const parts = filePath(uri).replace(/\/+$/, '').split('/');
    return parts[parts.length - 1] || '已选择目录';
  } catch (_) {
    return '目录需重新选择';
  }
}

function folderPolicy(uri: string): fileShare.PolicyInfo[] {
  return [{ uri: uri, operationMode: fileShare.OperationMode.READ_MODE | fileShare.OperationMode.WRITE_MODE }];
}

export async function openFolder(uri: string): Promise<fs.File> {
  try {
    return await fs.open(filePath(uri), fs.OpenMode.READ_ONLY | fs.OpenMode.DIR | fs.OpenMode.NOFOLLOW);
  } catch (error) {
    throw new Error('无法打开目录，请重新授权' + errorCode(error as BusinessError));
  }
}

export async function releaseFile(file: fs.File): Promise<void> {
  try {
    await fs.close(file);
  } catch (error) {
    hilog.warn(0, 'MusicWorkbench', '关闭文件失败%{public}s', errorCode(error as BusinessError));
  }
}

export async function directoryKey(uri: string): Promise<string> {
  const directory = await openFolder(uri);
  try {
    return nativeAudio.directoryKey(directory.fd);
  } finally {
    await releaseFile(directory);
  }
}

// A stored preference, a persistent grant and permission to use a directory now are distinct.
// The API 26 PC image can report false even after persistPermission and activatePermission succeed.
export enum FolderState {
  Unavailable,
  Accessible,
  Persistent
}

export async function authorizeOutput(uri: string, key: string, restore: boolean, keepLibrary: boolean = false): Promise<FolderState> {
  if (!uri.startsWith('file://') || !key) return FolderState.Unavailable;
  const policy = folderPolicy(uri);
  let created = false;
  try {
    if (!restore) {
      await fileShare.persistPermission(policy);
      created = true;
    }
    await fileShare.activatePermission(policy);
    const grants = await fileShare.checkPersistentPermission(policy);
    const same = (await directoryKey(uri)) === key;
    if (!same || !await fs.access(filePath(uri), fs.AccessModeType.WRITE)) {
      throw new Error('输出目录不可写或已变化');
    }
    return grants[0] === true ? FolderState.Persistent : FolderState.Accessible;
  } catch (_) {
    if (created) await forgetOutput(uri, keepLibrary).catch(() => {});
    return FolderState.Unavailable;
  }
}

// Re-check the selected directory at every job boundary and when the app returns.
// A previously verified grant must stay verified. Some PC images report false
// even on first selection, so those require fresh activation plus current access.
export async function recheckOutput(uri: string, key: string, remembered: boolean, verified: boolean): Promise<void> {
  if (!uri || !key) throw new Error('需重新选择输出目录');
  if (remembered) {
    const policy = folderPolicy(uri);
    try {
      const now = await fileShare.checkPersistentPermission(policy);
      if (verified && !now[0]) throw new Error('授权状态已改变');
      await fileShare.activatePermission(policy);
    } catch (error) {
      const problem = error as BusinessError<fileShare.PolicyErrorResult[]>;
      const reasons = problem.data;
      if (problem.code === 13900001 && Array.isArray(reasons) && reasons.length && reasons[0]) {
        const code = reasons[0].code;
        if (code === fileShare.PolicyErrorCode.INVALID_PATH) throw new Error('输出目录不存在，请检查设备');
        if (code === fileShare.PolicyErrorCode.INVALID_MODE) throw new Error('输出目录的写入权限已变化');
        if (code === fileShare.PolicyErrorCode.PERMISSION_NOT_PERSISTED) throw new Error('输出目录授权已失效');
      }
      throw new Error('无法确认输出目录授权，请重新选择');
    }
  }
  let writable = false;
  try {
    writable = await fs.access(filePath(uri), fs.AccessModeType.WRITE);
  } catch (_) {
    throw new Error('无法访问输出目录，请检查设备和权限');
  }
  if (!writable) throw new Error('输出目录不可写或已断开');
  if ((await directoryKey(uri)) !== key) throw new Error('输出目录已变化，请重新选择');
}

export async function forgetOutput(uri: string, keepLibrary: boolean = false): Promise<void> {
  if (!uri) return;
  const policy = folderPolicy(uri);
  if (keepLibrary) policy[0].operationMode = fileShare.OperationMode.WRITE_MODE;
  try {
    await fileShare.deactivatePermission(policy).catch(() => {});
    await fileShare.revokePermission(policy);
  } catch (_) {
    throw new Error('未能撤销目录授权');
  }
}

export async function openTrack(uri: string): Promise<fs.File> {
  try {
    return await fs.open(uri, fs.OpenMode.READ_ONLY | fs.OpenMode.NOFOLLOW);
  } catch (error) {
    throw new Error('无法打开文件，请重新导入' + errorCode(error as BusinessError));
  }
}

// ArkUI text controls are drop targets themselves. Forward file records to the page without
// converting a local URI into literal field text. Keep normal plain text editing available.
export const INPUT_DROP_TYPES: uniformTypeDescriptor.UniformDataType[] = [
  uniformTypeDescriptor.UniformDataType.FILE_URI, uniformTypeDescriptor.UniformDataType.FILE,
  uniformTypeDescriptor.UniformDataType.FOLDER, uniformTypeDescriptor.UniformDataType.AUDIO,
  uniformTypeDescriptor.UniformDataType.IMAGE, uniformTypeDescriptor.UniformDataType.PLAIN_TEXT
];

export function dropUris(event: DragEvent): string[] {
  let records: unifiedDataChannel.UnifiedRecord[];
  try {
    records = event.getData().getRecords();
  } catch (_) {
    return [];
  }
  const values: string[] = [];
  for (const record of records) {
    // getType() may report general.audio even when the UDMF entry is a file URI.
    try {
      if (record.getTypes().includes(uniformTypeDescriptor.UniformDataType.FILE_URI)) {
        const file = record.getEntry(uniformTypeDescriptor.UniformDataType.FILE_URI) as uniformDataStruct.FileUri;
        if (file && file.oriUri) values.push(file.oriUri);
      } else if (record instanceof unifiedDataChannel.File && record.uri) {
        values.push(record.uri);
      }
    } catch (_) {
      continue;
    }
  }
  return values.filter((uri: string) => uri.startsWith('file://'));
}

// A bounded, interruptible walk over the granted directory. No traversal of links or backups.
export async function walk(uri: string, cancelled: () => boolean,
  visit: (uri: string, size: number) => Promise<void>, sidecar?: (uri: string, name: string) => void): Promise<number> {
  const folders: string[] = [filePath(uri)];
  let skipped = 0;
  while (folders.length && !cancelled()) {
    const folder = folders.pop() as string;
    let names: string[] = [];
    try {
      const info = await fs.lstat(folder);
      if (!info.isDirectory() || info.isSymbolicLink()) {
        skipped++;
        continue;
      }
      names = await fs.listFile(folder);
    } catch (_) {
      skipped++;
      continue;
    }
    const children: string[] = [];
    for (const name of names.sort()) {
      if (cancelled()) break;
      if (name.startsWith('.') || name === 'tag-backups' || name.includes('/')) continue;
      const path = folder + '/' + name;
      try {
        const stat = await fs.lstat(path);
        if (stat.isSymbolicLink()) continue;
        if (stat.isDirectory()) {
          children.push(path);
        } else if (stat.isFile() && audioName(name)) {
          await visit(fileUri.getUriFromPath(path), stat.size);
        } else if (stat.isFile() && sidecar && /\.(lrc|ttml|png|jpe?g)$/i.test(name)) {
          sidecar(fileUri.getUriFromPath(path), name);
        }
      } catch (_) {
        skipped++;
      }
    }
    for (let i = children.length - 1; i >= 0; --i) folders.push(children[i]);
  }
  return skipped;
}

async function systemInfo(file: fs.File): Promise<Details> {
  let reader: media.AVMetadataExtractor | undefined = undefined;
  try {
    if (canIUse('SystemCapability.Multimedia.Media.Core') &&
      canIUse('SystemCapability.Multimedia.Media.AVMetadataExtractor')) {
      reader = await media.createAVMetadataExtractor();
    } else {
      throw new Error('元数据不可用');
    }
    const stat = await fs.stat(file.fd);
    reader.fdSrc = { fd: file.fd, offset: 0, length: stat.size };
    const data = await reader.fetchMetadata();
    const durationMs = Number(data.duration ?? '0');
    if (data.hasAudio !== 'yes' || !Number.isFinite(durationMs) || durationMs <= 0) {
      throw new Error('不能识别音频流');
    }
    const name = file.name.toLowerCase();
    const format = name.endsWith('.aac') ? 'AAC' : (name.endsWith('.m4a') ? 'M4A' : '音频');
    const result: Details = {
      stamp: '', format: format, durationMs: durationMs, sampleRate: Number(data.sampleRate ?? '0'),
      size: stat.size, bits: 0, channels: 0, bitrate: 0, covers: 0,
      fields: [[data.title ?? ''], [data.artist ?? ''], [data.album ?? ''], [data.albumArtist ?? ''],
        [], [], [data.dateTime ?? ''], [data.genre ?? ''], []]
    };
    return result;
  } catch (error) {
    throw new Error('未能从系统解析音轨' + errorCode(error as BusinessError));
  } finally {
    try {
      await reader?.release();
    } catch (_) {
      hilog.warn(0, 'MusicWorkbench', '系统媒体读取器未能正常释放');
    }
  }
}

export async function readTrack(uri: string): Promise<Track> {
  const file = await openTrack(uri);
  try {
    if (!audioName(file.name)) throw new Error('文件扩展名不受支持');
    let info: Details;
    try {
      info = await nativeAudio.inspect(file.fd);
    } catch (_) {
      info = await systemInfo(file);
    }
    const folders = file.path.split('/');
    return new Track(uri, file.name, folders[folders.length - 2] ?? '', info);
  } finally {
    await releaseFile(file);
  }
}

export interface PictureRef {
  uri: string;
  stamp: string;
  size: string;
}

export interface PictureDraft {
  ref: PictureRef;
  preview: image.PixelMap;
}

async function thumbnail(bytes: ArrayBuffer, ref?: PictureRef): Promise<image.PixelMap> {
  const source = image.createImageSource(bytes);
  try {
    const info = await source.getImageInfo(0);
    const w = info.size.width;
    const h = info.size.height;
    if (w < 1 || h < 1 || w * h > 24000000 || w > 8192 || h > 8192) throw new Error('图片尺寸超限');
    if (ref) ref.size = w.toString() + ' × ' + h.toString();
    const scale = Math.min(1, 240 / Math.max(w, h));
    return await source.createPixelMap({ desiredSize: {
      width: Math.max(1, Math.round(w * scale)), height: Math.max(1, Math.round(h * scale))
    } });
  } finally {
    await source.release();
  }
}

export async function pickPicture(uri: string): Promise<PictureDraft> {
  const file = await openTrack(uri);
  try {
    const stamp = nativeAudio.fileStamp(file.fd);
    const length = (await fs.stat(file.fd)).size;
    if (length < 24 || length > 8388608) throw new Error('图片过大或不完整');
    const data = new ArrayBuffer(length);
    if (await fs.read(file.fd, data, { offset: 0, length: length }) !== length ||
      nativeAudio.fileStamp(file.fd) !== stamp) throw new Error('图片已改变');
    const bytes = new Uint8Array(data);
    if (!(bytes[0] === 0xFF && bytes[1] === 0xD8 && bytes[2] === 0xFF) &&
      !(bytes[0] === 137 && bytes[1] === 80 && bytes[2] === 78 && bytes[3] === 71)) {
      throw new Error('图片类型不支持');
    }
    const ref: PictureRef = { uri: uri, stamp: stamp, size: '' };
    const preview = await thumbnail(data, ref);
    return { ref: ref, preview: preview };
  } catch (error) {
    const code = (error as BusinessError).code;
    if (code) throw new Error('无法读取图片，请检查文件和权限');
    throw error as Error;
  } finally {
    await releaseFile(file);
  }
}

export async function readCover(track: Track): Promise<image.PixelMap | undefined> {
  if (!track.info.covers) return undefined;
  const file = await openTrack(track.uri);
  try {
    if (track.info.stamp && nativeAudio.fileStamp(file.fd) !== track.info.stamp) {
      throw new Error('曲目已经变化，请重新扫描');
    }
    const bytes = await nativeAudio.cover(file.fd);
    if (!bytes.byteLength) return undefined;
    return await thumbnail(bytes);
  } finally {
    await releaseFile(file);
  }
}

export async function readSidecar(uri: string, cue: boolean = false): Promise<string> {
  const file = await openTrack(uri);
  try {
    const size = (await fs.stat(file.fd)).size;
    if (size < 1 || size > 1048576) throw new Error('文件大小不合适');
    const bytes = new ArrayBuffer(size);
    if (await fs.read(file.fd, bytes, { offset: 0, length: size }) !== size) throw new Error('读取不完整');
    const encodings: string[] = cue ? ['utf-8', 'gbk', 'windows-1252'] : ['utf-8'];
    let text = '';
    for (const encoding of encodings) {
      try {
        text = util.TextDecoder.create(encoding, { fatal: true }).decodeToString(new Uint8Array(bytes));
        break;
      } catch (_) {
        continue;
      }
    }
    if (text.includes('\u0000') || !text.trim()) throw new Error('文本格式不支持');
    return text.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
  } catch (_) {
    throw new Error(cue ? '无法读取分轨表，请选择 1 MiB 内的 CUE' : '请选择 1 MiB 内有效的 UTF-8 歌词');
  } finally {
    await releaseFile(file);
  }
}
