// The destination comes from the user. A catalogue cannot set a server,
// credentials, query parameters or trust settings.
export function httpsBase(text: string): string {
  const wrong = '请输入完整的 HTTPS 目录地址，去掉账号、参数和片段';
  const raw = text.trim();
  const match = /^https:\/\/([a-z0-9.-]+)(?::([1-9][0-9]{0,4}))?(\/[^?#]*)?$/i.exec(raw);
  if (raw.length > 1024 || !match || (match[2] && Number(match[2]) > 65535)) throw new Error(wrong);
  const host = match[1].toLowerCase();
  const labels = host.split('.');
  if (host.length > 253 || labels.length < 2 || labels.some((s: string) =>
    !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(s))) throw new Error(wrong);
  if (!/^[a-z]/.test(labels[labels.length - 1]) && (labels.length !== 4 ||
    labels.some((s: string) => !/^(0|[1-9]\d{0,2})$/.test(s) || Number(s) > 255))) throw new Error(wrong);
  const path = (match[3] ?? '/').slice(1);
  const components = path.split('/');
  if (!components[components.length - 1]) components.pop();
  const base = 'https://' + host + (match[2] ? ':' + match[2] : '') + '/';
  try {
    return base + components.map((s: string) => {
      const segment = decodeURIComponent(s);
      if (!segment || segment === '.' || segment === '..' || /[\u0000-\u001f\u007f-\u009f/\\%?#]/.test(segment)) {
        throw new Error(wrong);
      }
      return encodeURIComponent(segment) + '/';
    }).join('');
  } catch (_) {
    throw new Error(wrong);
  }
}

// Validate the path one component at a time, before an HTTP client normalises it.
export function httpsFile(text: string, suffix: string): string {
  try {
    const raw = text.trim();
    if (!/^https:\/\/[^/?#]+\/.+$/i.test(raw) || raw.endsWith('/')) throw new Error();
    const url = httpsBase(raw).slice(0, -1);
    const leaf = url.slice(url.lastIndexOf('/') + 1);
    if (leaf.startsWith('.') || !leaf.toLowerCase().endsWith(suffix) || leaf.length > 768) throw new Error();
    return url;
  } catch (_) {
    throw new Error('请提供以 ' + suffix + ' 结尾的 HTTPS 文件直链，去掉账号、参数和片段');
  }
}
