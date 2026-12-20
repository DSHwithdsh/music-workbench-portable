import { deviceInfo } from '@kit.BasicServicesKit';
import { http } from '@kit.NetworkKit';
import { rcp } from '@kit.RemoteCommunicationKit';

export class Reply {
  status: number;
  body: ArrayBuffer;
  range: string;
  tag: string;
  type: string;
  encoding: string;
  location: string;
  constructor(status: number, body: ArrayBuffer, range: string, tag: string, type: string, encoding: string, location: string = '') {
    this.status = status;
    this.body = body;
    this.range = range;
    this.tag = tag;
    this.type = type;
    this.encoding = encoding;
    this.location = location;
  }
}

function field(headers: Record<string, string>, name: string): string {
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === name && typeof headers[key] === 'string') return headers[key];
  }
  return '';
}
function single(value: string | string[] | undefined): string {
  return typeof value === 'string' ? value : (value && value.length === 1 ? value[0] : '');
}

// One client per source. A paired workbench supplies both CA and pin.
// An ordinary HTTPS source always uses the system trust store.
export class Https {
  private ca: string;
  private pin: string;
  private closed: boolean = false;
  private calls: Set<http.HttpRequest> = new Set<http.HttpRequest>();
  private legacy?: rcp.Session;

  constructor(ca: string = '', pin: string = '') {
    if (!!ca !== !!pin) throw new Error('请重新选择连接文件');
    this.ca = ca;
    this.pin = pin;
  }

  close(): void {
    this.closed = true;
    this.calls.forEach((req: http.HttpRequest) => { req.destroy(); });
    this.calls.clear();
    this.legacy?.close();
    this.legacy = undefined;
  }

  // maxRedirects first appeared in net.http at API 23. On older PCs RCP
  // explicitly disables redirects instead of silently dropping that option.
  private async viaRcp(url: string, post: boolean, headers: Record<string, string>, body: string, limit: number): Promise<Reply> {
    if (!canIUse('SystemCapability.Collaboration.RemoteCommunication')) {
      throw new Error('当前系统缺少安全连接组件，请升级系统');
    }
    try {
      if (!this.legacy) this.legacy = rcp.createSession();
      const config: rcp.Configuration = {
        transfer: { autoRedirect: false, timeout: { connectMs: 4000, transferMs: 16000 } },
        proxy: 'no-proxy',
        security: { remoteValidation: 'system' }
      };
      if (this.ca) {
        config.security = {
          remoteValidation: { content: this.ca },
          certificatePinning: { kind: 'public-key', publicKeyHash: this.pin, hashAlgorithm: 'SHA-256' }
        };
      }
      const fields: rcp.RequestHeaders = {};
      for (const key of Object.keys(headers)) fields[key] = headers[key];
      const req = new rcp.Request(url, post ? 'POST' : 'GET', fields, body || undefined, undefined, undefined, config);
      const data = new Uint8Array(limit);
      let used = 0;
      let overflow = false;
      req.destination = (part: ArrayBuffer): void => {
        if (overflow) return;
        if (part.byteLength > limit - used) {
          overflow = true;
          this.legacy?.cancel(req);
          return;
        }
        data.set(new Uint8Array(part), used);
        used += part.byteLength;
      };
      const reply = await this.legacy.fetch(req);
      if (overflow) throw new Error('响应过大');
      return new Reply(reply.statusCode, data.buffer.slice(0, used) as ArrayBuffer, single(reply.headers['content-range']),
        single(reply.headers['etag']), single(reply.headers['content-type']), single(reply.headers['content-encoding']),
        single(reply.headers['location']));
    } catch (error) {
      if (this.closed) throw new Error('连接已结束');
      throw error as Error;
    }
  }

  async send(url: string, post: boolean, headers: Record<string, string>, body: string, limit: number,
    inspectLocation: boolean = false): Promise<Reply> {
    if (this.closed || !url.startsWith('https://') || limit < 1 || limit > 2 * 1024 * 1024) {
      throw new Error('连接参数无效');
    }
    // On API 26 net.http with maxRedirects=0 throws 2300047 for a 302.
    // RCP with autoRedirect=false returns the unfollowed response to inspect.
    if (deviceInfo.sdkApiVersion < 23 || inspectLocation) return this.viaRcp(url, post, headers, body, limit);
    const options: http.HttpRequestOptions = {
      method: post ? http.RequestMethod.POST : http.RequestMethod.GET, header: headers,
      usingCache: false, usingProxy: false, usingProtocol: http.HttpProtocol.HTTP1_1,
      connectTimeout: 4000, readTimeout: 16000, maxLimit: limit, expectDataType: http.HttpDataType.ARRAY_BUFFER
    };
    if (deviceInfo.sdkApiVersion >= 23) options.maxRedirects = 0;
    if (this.ca) {
      options.caData = this.ca;
      options.certificatePinning = { publicKeyHash: this.pin, hashAlgorithm: 'SHA-256' };
    }
    if (body) options.extraData = body;
    const req = http.createHttp();
    this.calls.add(req);
    try {
      const response = await req.request(url, options);
      const names = response.header as Record<string, string>;
      const bytes = response.result instanceof ArrayBuffer ? response.result as ArrayBuffer : new ArrayBuffer(0);
      return new Reply(response.responseCode, bytes, field(names, 'content-range'), field(names, 'etag'),
        field(names, 'content-type'), field(names, 'content-encoding'));
    } catch (error) {
      if (this.closed) throw new Error('连接已结束');
      throw error as Error;
    } finally {
      if (this.calls.delete(req)) req.destroy();
    }
  }
}
