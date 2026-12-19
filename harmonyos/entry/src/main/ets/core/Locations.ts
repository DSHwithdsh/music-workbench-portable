// A selected URI is a route, not an identity. Keep file system identifiers as
// strings so 64-bit values survive crossings through ArkTS and Preferences.
export class LibraryRoot {
  readonly uri: string;
  readonly key: string;

  constructor(uri: string, key: string) {
    this.uri = uri;
    this.key = key;
  }

  matches(other: LibraryRoot): boolean {
    return this.uri === other.uri && this.key === other.key;
  }
}

export function savedLibrary(text: string): LibraryRoot | undefined {
  if (!text || text.length > 16384) return undefined;
  try {
    const value = JSON.parse(text) as LibraryRoot;
    if (!value || typeof value.uri !== 'string' || !value.uri.startsWith('file://') ||
      /[\0\r\n]/.test(value.uri) || typeof value.key !== 'string' || !/^\d+\/\d+$/.test(value.key)) return undefined;
    return new LibraryRoot(value.uri, value.key);
  } catch (_) {
    return undefined;
  }
}

export function replaceRoot(items: LibraryRoot[], selected: LibraryRoot): LibraryRoot[] {
  return items.filter((item: LibraryRoot) => item.uri !== selected.uri).concat([selected]);
}
