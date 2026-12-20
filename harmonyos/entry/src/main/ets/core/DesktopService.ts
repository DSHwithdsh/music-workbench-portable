import { BLOCK_SIZE } from './Catalog';

export const LOCAL_SERVICE: string = '127.0.0.1:17890';

export function publicLinkBody(raw: string): string {
  if (raw.length <= 8192) {
    const text = raw.trim().replace(/[ \t\r\n]/g, '');
    const body = text.slice(5);
    if (text.startsWith('MWB2.') && body.length % 4 === 0 && /^[A-Za-z0-9+/]{32,8000}={0,2}$/.test(body)) return body;
  }
  throw new Error('请只粘贴终端中以 MWB2. 开头的一整行，不要复制指纹和配对码');
}

export interface Health {
  service: string;
  protocol: number;
  block: number;
  desktop_session?: boolean;
}

// Check the host before sending anything. General pairing also supports LAN services.
export function checkLocalEndpoint(endpoint: string): void {
  if (endpoint !== LOCAL_SERVICE) throw new Error('这份连接文件指向其他电脑。请退出本机设置，使用普通配对。');
}

export function serviceHealth(payload: string, endpoint: string, localOnly: boolean): Health {
  const info = JSON.parse(payload) as Health;
  if (!info || info.service !== 'musicworkbench-amdl' || info.protocol !== 2 || info.block !== BLOCK_SIZE ||
    (info.desktop_session !== undefined && typeof info.desktop_session !== 'boolean')) {
    throw new Error('此服务与当前版本不兼容，请检查开发包版本');
  }
  if (localOnly || info.desktop_session) checkLocalEndpoint(endpoint);
  if (localOnly && !info.desktop_session) throw new Error('服务已响应，但未使用本机模式。请用开发包中的 start.sh 启动。');
  return info;
}

export function freeSpaceHint(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '暂时无法读取应用缓存空间';
  if (bytes < 1073741824) return '应用缓存可用 ' + Math.floor(bytes / 1048576).toString() + ' MiB';
  return '应用缓存可用 ' + (bytes / 1073741824).toFixed(1) + ' GiB';
}
