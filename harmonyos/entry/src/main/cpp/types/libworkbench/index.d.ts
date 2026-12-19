export interface AudioInfo {
  stamp: string;
  format: string;
  adamId: string;
  sampleRate: number;
  bits: number;
  channels: number;
  bitrate: number;
  durationMs: number;
  size: number;
  covers: number;
  fields: string[][];
}

export const versions: () => string;
export const encoders: () => Promise<number>;
export const downloadChild: (directory: number, path: string, relative: string) => number;
export const downloadStage: (directory: number, path: string, id: string, fd: number,
  bytes: number, action: string) => number;
export const fileStamp: (fd: number) => string;
export const directoryKey: (directory: number) => string;
// Caller closes the returned anonymous WAV descriptor, including on interrupted playback.
export const previewAlac: (source: number, cache: number, id: number, stamp: string) => Promise<number>;
export const inspect: (source: number) => Promise<AudioInfo>;
export const cover: (source: number) => Promise<ArrayBuffer>;
export interface JobOptions {
  stamp: string;
  mode: string;
  stem: string;
  compression: number;
  sampleRate: number;
  bitDepth: number;
  edits: string[];
  firstTick: number;
  endTick: number;
  picture: number;
  pictureStamp: string;
  delivery: boolean;
  artistFolder: string;
  albumFolder: string;
  sourcePath: string;
  destinationPath: string;
  libraryPath: string;
  libraryKey: string;
}

export const run: (source: number, cache: number, directory: number, id: number,
  options: JobOptions) => Promise<string>;
export const control: (id: number, action: string) => number;
