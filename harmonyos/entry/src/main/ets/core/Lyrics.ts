import { two } from './Library';

export function stampFor(begin: string): string {
  if (!/^(?:\d{1,3}:){0,2}\d{1,5}(?:\.\d+)?s?$/.test(begin)) return '';
  let seconds = 0;
  for (const part of begin.replace(/s$/, '').split(':')) seconds = seconds * 60 + Number(part);
  // The two 0.4.1 Python clients use round-to-even for exactly half a centisecond.
  const value = seconds * 100;
  const lower = Math.floor(value);
  const centis = value - lower === 0.5 && lower % 2 === 0 ? lower : Math.round(value);
  return '[' + two(centis / 6000) + ':' + two(centis / 100 % 60) + '.' + two(centis % 100) + ']';
}

export function shift(text: string, delta: number): string {
  return text.replace(/\[(\d+):([0-5]\d)\.(\d{2,3})\]/g,
    (full: string, minute: string, second: string, fraction: string): string => {
      const ms = (Number(minute) * 60 + Number(second)) * 1000 + Number(fraction.padEnd(3, '0')) + delta;
      if (ms < 0) return '[00:00.00]';
      if (!Number.isSafeInteger(ms)) return full;
      const digits = (ms % 1000).toString().padStart(3, '0');
      return '[' + two(ms / 60000) + ':' + two(ms / 1000 % 60) + '.' +
        (fraction.length === 2 && ms % 10 === 0 ? digits.slice(0, 2) : digits) + ']';
    });
}
