// Drive the actual AppGallery adapter with a manual clock. No SDK services are started.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync, realpathSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { runInNewContext } from 'node:vm';

const require = createRequire(import.meta.url);
const ts = require(resolve(dirname(realpathSync(process.argv[2])), '..'));
const code = readFileSync(new URL('../../entry/src/main/ets/optional/Market.ets', import.meta.url), 'utf8');
const js = ts.transpileModule(code, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020
} }).outputText;

function setup(debug = false) {
  const timers = new Map(), changes = [], results = [], cancellations = [];
  let listener, resolveRequest, now = 0, serial = 0;
  const timeout = (fn, delay) => {
    timers.set(++serial, { fn, at: now + delay });
    return serial;
  };
  function advance(ms) {
    now += ms;
    for (const [id, timer] of [...timers].sort((a, b) => a[1].at - b[1].at)) {
      if (timer.at <= now && timers.delete(id)) timer.fn();
    }
  }
  const fake = {
    ReturnCode: { SUCCESS: 0 },
    RequestErrorCode: { SUCCESS: 0, MODULE_ALREADY_EXISTS: -8, MODULE_DEBUG_FILES_NOT_EXIST: -9,
      MODULE_UNAVAILABLE: -7, NETWORK_ERROR: -5, DOWNLOAD_WAIT_WIFI: 1 },
    TaskStatus: { TASK_UNFOUND: -1, INSTALL_SUCCESSFUL: 22, INSTALL_FAILED: 23, DOWNLOAD_FAILED: 5,
      DOWNLOAD_WAIT_WIFI: 6, DOWNLOAD_SUCCESSFUL: 4 },
    ModuleInstallProvider: class {
      createModuleInstallRequest() { return { addModule: name => name === 'navidrome' ? 0 : 1 }; }
    },
    on: (_, callback) => { listener = callback; },
    off: (_, callback) => { assert.equal(callback, listener); listener = undefined; },
    cancelTask: id => { cancellations.push(id); return 0; },
    fetchModules: () => new Promise(resolve => { resolveRequest = resolve; })
  };
  const exports = {};
  runInNewContext(js, { exports, setTimeout: timeout, clearTimeout: id => timers.delete(id),
    require: key => {
      if (key === '@kit.AppGalleryKit') return { moduleInstallManager: fake };
      if (key === '../core/Extension') return { MODULE_NAME: 'navidrome' };
      throw new Error('Unexpected dependency ' + key);
    }
  });
  const task = new exports.MarketInstall(msg => changes.push(msg), msg => results.push(msg));
  const pending = task.start({ applicationInfo: { debug } });
  const notify = listener;
  const state = { taskStatus: 0, code: 0, modules: ['navidrome'], taskId: 'first' };
  const answer = async event => { resolveRequest({ ...state, ...event }); await pending; };
  const clean = () => { assert.equal(timers.size, 0); assert.equal(listener, undefined); };
  return { advance, changes, results, cancellations, task, answer, clean,
    emit: event => notify({ ...state, ...event }) };
}

{
  const app = setup();
  app.emit({ modules: ['another'] });
  app.advance(9999);
  assert.deepEqual(app.changes, []);
  app.advance(1);
  assert.match(app.changes[0], /尚未响应/);
  app.advance(20000);
  assert.match(app.results[0], /已停止等待/);
  assert.deepEqual(app.cancellations, []);
  app.emit({ taskStatus: 22 });
  await app.answer({ taskStatus: 22 });
  assert.equal(app.results.length, 1);
  app.clean();
}
{
  const app = setup();
  await app.answer({ taskStatus: 1, totalSize: 80, downloadedSize: 24 });
  app.advance(40000);
  assert.deepEqual(app.changes, ['正在下载 · 30%']);
  app.emit({ taskId: 'other', taskStatus: 23 });
  assert.deepEqual(app.results, []);
  app.emit({ taskStatus: 22 });
  assert.deepEqual(app.results, ['']);
  app.clean();
}
{
  const app = setup();
  app.emit({ taskStatus: 6 });
  app.advance(35000);
  assert.match(app.changes.at(-1), /无线局域网/);
  app.task.cancel();
  assert.deepEqual(app.cancellations, ['first']);
  await app.answer({ taskStatus: 22 });
  assert.deepEqual(app.results, ['已请求取消下载']);
  app.clean();
}
for (const [code, expected] of [[-9, /调试/], [-7, /暂未提供/], [-5, /网络/], [-1, /未能/]]) {
  const app = setup();
  await app.answer({ code });
  assert.match(app.results[0], expected);
  app.clean();
}
for (const debug of [true, false]) {
  const app = setup(debug);
  await app.answer({ taskStatus: 1 });
  app.emit({ taskStatus: -1, modules: [] });
  app.emit({ taskStatus: 1 });
  assert.equal(app.results.length, 1);
  assert.match(app.results[0], debug ? /调试签名/ : /未找到安装任务/);
  app.clean();
}
for (const action of ['cancel', 'close']) {
  const app = setup();
  app.task[action]();
  app.advance(190000);
  await app.answer({ taskStatus: 22 });
  assert.deepEqual(app.changes, []);
  assert.equal(app.results.length, action === 'close' ? 0 : 1);
  assert.deepEqual(app.cancellations, []);
  app.clean();
}
console.log('AppGallery pending requests, late events, normal progress, cancellation and errors passed');
