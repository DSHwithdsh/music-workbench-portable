import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import { createHash } from 'node:crypto';

const require = createRequire(import.meta.url);
const { expectedPackage, verifyPackage, PLUGIN_BUNDLE, PLUGIN_NAME, MODULE_NAME,
  matchingPlugin, installError } = require(resolve(process.argv[2], 'Extension.js'));
const bytes = Buffer.alloc(16384, 40);
const digest = () => createHash('sha256').update(bytes).digest('hex');
const expected = { bytes: bytes.length, sha256: digest(), versionCode: 10000, versionName: '0.1.0' };
const decode = overrides => expectedPackage(JSON.stringify({ ...expected, ...overrides }));
assert.deepEqual(decode({}), expected);
for (const bad of [{bytes: 0}, {bytes: 999.5}, {bytes: 2 ** 21 + 1}, {sha256: 'a'.repeat(63)},
  {sha256: 'q'.repeat(64)}, {versionCode: 0}, {versionCode: '10000'}, {versionName: '0.1.0+macos'}]) {
  assert.throws(() => decode(bad));
}
for (const text of ['{', 'null', '[]', 'false']) assert.throws(() => expectedPackage(text));
verifyPackage(expected, bytes.length, expected.sha256.toUpperCase());
assert.throws(() => verifyPackage(expected, bytes.length - 1, digest()));
bytes[400] ^= 1;
assert.throws(() => verifyPackage(expected, bytes.length, digest()));
const match = (mod = [PLUGIN_NAME], hash = expected.sha256, version = 10000, bundle = PLUGIN_BUNDLE) =>
  matchingPlugin(bundle, version, mod, expected, hash);
assert.equal(match(), true);
assert.equal(match([MODULE_NAME]), false);
assert.equal(match([]), false);
assert.equal(match([PLUGIN_NAME, 'extra']), false);
assert.equal(match(undefined, ''), false);
assert.equal(match(undefined, digest()), false);
assert.equal(match(undefined, undefined, 9999), false);
assert.equal(match(undefined, undefined, undefined, 'io.github.dshwithdsh.musicworkbench'), false);
assert.match(installError(17700101), /17700101/);
assert.match(installError(201), /权限/);
assert.match(installError(17700011), /签名/);
assert.match(installError(17700087), /不支持/);
console.log('Extension identity, receipts, changed packages and unavailable system services passed');
