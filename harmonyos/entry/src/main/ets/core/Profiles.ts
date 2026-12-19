import { Details } from './Library';

// IDs are shared with the two 0.4.1 desktop releases. Never select a lossy
// preset as a fallback when a system encoder is absent.
export class Preset {
  id: string;
  title: string;
  capability: number;

  constructor(id: string, title: string, capability: number = 0) {
    this.id = id;
    this.title = title;
    this.capability = capability;
  }

  accepts(info: Details): boolean {
    if (!info.stamp || (info.channels !== 1 && info.channels !== 2)) return false;
    const appleLossless = (info.bits === 16 || info.bits === 24) &&
      info.sampleRate >= 8000 && info.sampleRate <= 192000;
    if (this.id === 'alac') return appleLossless && (info.format === 'WAV' || info.format === 'FLAC');
    if (this.id === 'flac') return info.format === 'WAV' || (info.format === 'ALAC' && appleLossless);
    if (this.id === 'wav') return info.format === 'FLAC' || (info.format === 'ALAC' && appleLossless);
    return (info.format === 'WAV' || info.format === 'FLAC') && info.bits === 16 &&
      (info.sampleRate === 44100 || info.sampleRate === 48000);
  }
}

const PROFILES: Preset[] = [
  new Preset('flac', 'FLAC · 无损'), new Preset('wav', 'WAV · PCM'), new Preset('alac', 'ALAC · M4A'),
  new Preset('aac_256', 'AAC-LC 256k', 1), new Preset('aac_128', 'AAC-LC 128k', 1),
  new Preset('aac_320', 'AAC-LC 320k', 1), new Preset('mp3_320', 'MP3 320k', 2)
];

export function presets(mask: number): Preset[] {
  return PROFILES.filter((p: Preset) => !p.capability || (mask & p.capability) !== 0);
}

export function preset(id: string): Preset {
  return PROFILES.find((p: Preset) => p.id === id) ?? PROFILES[0];
}
