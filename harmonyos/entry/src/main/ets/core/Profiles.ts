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

  accepts(info: Details, sampleRate: number = 0, bitDepth: number = 0): boolean {
    if (!info.stamp || (info.channels !== 1 && info.channels !== 2)) return false;
    if (!['WAV', 'FLAC', 'ALAC'].includes(info.format) || ![8, 16, 24, 32].includes(info.bits)) return false;
    if (!RATES.includes(sampleRate) || !DEPTHS.includes(bitDepth)) return false;
    const bits = bitDepth || info.bits;
    const rate = sampleRate || info.sampleRate;
    const changed = bits !== info.bits || rate !== info.sampleRate;
    const supportedRate = info.sampleRate >= 8000 && info.sampleRate <= 192000;
    if (changed && !supportedRate) return false;
    if (info.format === 'ALAC' && (!supportedRate || ![16, 24].includes(info.bits))) return false;
    if (!changed && this.id.toUpperCase() === info.format) return false;
    if (this.id === 'alac') return supportedRate && (bits === 16 || bits === 24);
    if (!this.capability) return rate > 0;
    return bits === 16 && (rate === 44100 || rate === 48000);
  }
}

export const RATES: number[] = [0, 44100, 48000];
export const DEPTHS: number[] = [0, 16, 24];

export function optionValue(value: number): string {
  return value ? value.toString() : 'original';
}

export function readOption(value: Object, allowed: number[]): number {
  return allowed.find((number: number) => optionValue(number) === value) ?? 0;
}

export function describeDsp(rate: number, bits: number): string {
  return (rate ? (rate / 1000).toString() + ' kHz' : '原采样率') + ' · ' +
    (bits ? bits.toString() + ' 位' : '原位深');
}

export interface SavedPreset {
  name: string;
  profile: string;
  sampleRate: number;
  bitDepth: number;
  compression: number;
}

export function validName(name: string): boolean {
  return name.trim().length > 0 && name.length <= 24 && !/[\x00-\x1f\x7f]/.test(name);
}

export function restorePresets(text: string): SavedPreset[] {
  const result: SavedPreset[] = [];
  if (text.length > 16384) return result;
  try {
    const values = JSON.parse(text) as SavedPreset[];
    if (!Array.isArray(values)) return result;
    for (const p of values) {
      if (result.length >= 32) break;
      if (!p || typeof p.name !== 'string' || !validName(p.name) || !RATES.includes(p.sampleRate) ||
        !DEPTHS.includes(p.bitDepth) || preset(p.profile).id !== p.profile ||
        (preset(p.profile).capability && p.bitDepth === 24) ||
        !Number.isInteger(p.compression) || p.compression < 0 || p.compression > 8 ||
        result.some((other: SavedPreset) => other.name === p.name.trim())) continue;
      result.push({ name: p.name.trim(), profile: p.profile, sampleRate: p.sampleRate, bitDepth: p.bitDepth,
        compression: p.compression });
    }
  } catch (_) {
    return [];
  }
  return result;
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
