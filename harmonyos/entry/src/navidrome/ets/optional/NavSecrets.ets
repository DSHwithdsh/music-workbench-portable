import { asset } from '@kit.AssetStoreKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { util } from '@kit.ArkTS';
import { httpsBase } from 'entry/ets/core/Origin';
import { validKey } from './NavProtocol';

export interface Login {
  base: string;
  key: string;
}

function slot(): asset.AssetMap {
  const fields: asset.AssetMap = new Map<asset.Tag, asset.Value>();
  fields.set(asset.Tag.ALIAS, new util.TextEncoder().encodeInto('musicworkbench.navidrome.v1'));
  return fields;
}

export function supportsVault(): boolean {
  return canIUse('SystemCapability.Security.Asset');
}

export async function hasSaved(): Promise<boolean> {
  if (!supportsVault()) return false;
  const query = slot();
  query.set(asset.Tag.RETURN_TYPE, asset.ReturnType.ATTRIBUTES);
  try {
    return (await asset.query(query)).length > 0;
  } catch (error) {
    if ((error as BusinessError).code === asset.ErrorCode.NOT_FOUND) return false;
    throw new Error('无法检查本机密钥，请解锁设备后再试');
  }
}

export async function saveLogin(login: Login): Promise<void> {
  if (!supportsVault()) throw new Error('设备不支持安全保存，本次连接仍可使用');
  const bytes = new util.TextEncoder().encodeInto(JSON.stringify(login));
  try {
    if (bytes.length > 1024) throw new Error('地址过长');
    const data = slot();
    data.set(asset.Tag.SECRET, bytes);
    data.set(asset.Tag.ACCESSIBILITY, asset.Accessibility.DEVICE_UNLOCKED);
    data.set(asset.Tag.SYNC_TYPE, asset.SyncType.NEVER);
    data.set(asset.Tag.CONFLICT_RESOLUTION, asset.ConflictResolution.THROW_ERROR);
    await asset.add(data);
  } catch (error) {
    if ((error as BusinessError).code === asset.ErrorCode.DUPLICATED) throw new Error('请先移除已保存的连接');
    throw new Error('未能保存到系统保险箱，本次连接仍可使用');
  } finally {
    bytes.fill(0);
  }
}

export async function readLogin(): Promise<Login> {
  if (!supportsVault()) throw new Error('当前设备无法读取系统保险箱');
  const query = slot();
  query.set(asset.Tag.RETURN_TYPE, asset.ReturnType.ALL);
  try {
    const rows = await asset.query(query);
    const bytes = rows[0]?.get(asset.Tag.SECRET);
    if (!(bytes instanceof Uint8Array)) throw new Error('缺少连接信息');
    try {
      const login = JSON.parse(util.TextDecoder.create('utf-8', { fatal: true }).decodeToString(bytes)) as Login;
      if (!validKey(login.key) || httpsBase(login.base) !== login.base) throw new Error('连接信息不可用');
      // Always return the original pair. Never send a saved key to a newly typed address.
      return { base: login.base, key: login.key };
    } finally {
      bytes.fill(0);
    }
  } catch (_) {
    throw new Error('无法读取已保存的连接，请解锁设备或移除后重新输入');
  }
}

export async function forgetLogin(): Promise<void> {
  if (!supportsVault()) throw new Error('当前设备无法访问系统保险箱');
  try {
    await asset.remove(slot());
  } catch (error) {
    if ((error as BusinessError).code !== asset.ErrorCode.NOT_FOUND) throw new Error('无法移除已保存的连接，请稍后重试');
  }
}
