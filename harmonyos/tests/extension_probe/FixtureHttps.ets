// Only copied into the stand-alone debug lab. No external requests are allowed here.
import { Https, Reply } from 'mwbkit';

const api = 'https://api.github.com/repos/DSHwithdsh/music-workbench-portable/releases/';
const cdn = 'https://release-assets.githubusercontent.com/github-production-release-asset/42/';

export class FixtureHttps extends Https {
  constructor() {
    super(TEST_CA, TEST_PIN);
  }

  async send(url: string, post: boolean, headers: Record<string, string>, body: string, limit: number,
    inspectLocation: boolean = false): Promise<Reply> {
    if (post || body) throw new Error('意外的请求');
    let resource = '';
    if (url === api + 'tags/v0.1.0%2Bharmonyos') resource = 'release';
    else if (url === api + 'assets/1') resource = 'sum';
    else if (url === api + 'assets/2') resource = 'plugin';
    else if (url === cdn + 'sum?fixture=1') resource = 'sum-cdn';
    else if (url === cdn + 'plugin?fixture=1') resource = 'plugin-cdn';
    else if (url === 'https://127.0.0.1:45442/test.hsp') resource = 'test.hsp';
    else throw new Error('意外的测试地址');
    return super.send('https://127.0.0.1:45442/' + resource, false, headers, body, limit, inspectLocation);
  }
}
