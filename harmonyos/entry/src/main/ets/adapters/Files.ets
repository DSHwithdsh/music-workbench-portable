import { common } from '@kit.AbilityKit';
import { fileIo as fs, fileShare, fileUri, picker } from '@kit.CoreFileKit';
import { unifiedDataChannel, uniformTypeDescriptor, uniformDataStruct } from '@kit.ArkData';
import { media } from '@kit.MediaKit';
import { image } from '@kit.ImageKit';
import { BusinessError } from '@kit.BasicServicesKit';
import nativeAudio from 'libworkbench.so';
import { audioName, Details, Track } from '../core/Library';

export function errorCode(error: BusinessError): string {
  return error.code ? '（' + error.code.toString() + '）' : '';
}

export async function choose(context: common.UIAbilityContext, folder: boolean,
  lyrics: boolean = false): Promise<string[]> {
  const dialog = new picker.DocumentViewPicker(context);
  const options = new picker.DocumentSelectOptions();
  options.maxSelectNumber = folder || lyrics ? 1 : 500;
  options.selectMode = folder ? picker.DocumentSelectMode.FOLDER : picker.DocumentSelectMode.FILE;
  if (!folder) {
    options.fileSuffixFilters = lyrics ? ['歌词|.lrc,.ttml'] :
      ['音频|.wav,.flac,.m4a,.mp4,.mp3,.aac,.opus,.wv', '所有文件|.*'];
  }
  return dialog.select(options);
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
  return fs.open(filePath(uri), fs.OpenMode.READ_ONLY | fs.OpenMode.DIR | fs.OpenMode.NOFOLLOW);
}

export async function authorizeOutput(uri: string, restore: boolean): Promise<boolean> {
  if (!uri.startsWith('file://')) return false;
  const policy = folderPolicy(uri);
  try {
    if (!restore) await fileShare.persistPermission(policy);
    await fileShare.activatePermission(policy);
    const directory = await openFolder(uri);
    await fs.close(directory);
    return true;
  } catch (_) {
    return false;
  }
}

export async function forgetOutput(uri: string): Promise<void> {
  if (!uri) return;
  await fileShare.revokePermission(folderPolicy(uri));
}

export async function openTrack(uri: string): Promise<fs.File> {
  return fs.open(uri, fs.OpenMode.READ_ONLY | fs.OpenMode.NOFOLLOW);
}

export function dropUris(event: DragEvent): string[] {
  const records = event.getData().getRecords();
  const values: string[] = [];
  for (const record of records) {
    if (record instanceof unifiedDataChannel.File) {
      values.push(record.uri);
    } else if (record.getType() === uniformTypeDescriptor.UniformDataType.FILE_URI) {
      const file = record.getEntry(uniformTypeDescriptor.UniformDataType.FILE_URI) as uniformDataStruct.FileUri;
      if (file && file.oriUri) values.push(file.oriUri);
    }
  }
  return values.filter((uri: string) => uri.startsWith('file://'));
}

// A bounded, interruptible walk over the granted directory. No traversal of links or backups.
export async function walk(uri: string, cancelled: () => boolean,
  visit: (uri: string) => Promise<void>): Promise<number> {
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
          await visit(fileUri.getUriFromPath(path));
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
  const stat = await fs.stat(file.fd);
  if (!canIUse('SystemCapability.Multimedia.Media.AVMetadataExtractor')) throw new Error('元数据不可用');
  const reader = await media.createAVMetadataExtractor();
  try {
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
  } finally {
    await reader.release();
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
    await fs.close(file);
  }
}

export async function readCover(track: Track): Promise<image.PixelMap | undefined> {
  if (!track.info.covers) return undefined;
  const file = await openTrack(track.uri);
  try {
    const bytes = await nativeAudio.cover(file.fd);
    if (!bytes.byteLength) return undefined;
    const source = image.createImageSource(bytes);
    try {
      return await source.createPixelMap({ desiredSize: { width: 240, height: 240 } });
    } finally {
      await source.release();
    }
  } finally {
    await fs.close(file);
  }
}

export async function readLyrics(uri: string): Promise<string> {
  const path = filePath(uri);
  const size = (await fs.stat(path)).size;
  if (size < 1 || size > 1048576) throw new Error('歌词文件需介于 1 字节和 1 MiB 之间');
  return (await fs.readText(path)).replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
}
