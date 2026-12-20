// Only for the separate debug app. The operating system still performs the install.
import { common } from '@kit.AbilityKit';
import { fileIo as fs, hash } from '@kit.CoreFileKit';
import { hilog } from '@kit.PerformanceAnalysisKit';

export async function prepareCache(context: common.UIAbilityContext): Promise<void> {
  if (!context.applicationInfo.debug || context.applicationInfo.name !== 'io.github.dshwithdsh.mwbextensionlab') return;
  try {
    // The debug loader reads the application cache, not the entry module cache.
    const folder = context.getApplicationContext().cacheDir + '/moduleinstall/navidrome';
    if (!fs.accessSync(folder)) fs.mkdirSync(folder, true);
    const path = folder + '/navidrome.hsp';
    if (!fs.accessSync(path)) {
      const bytes = context.resourceManager.getRawFileContentSync('market-test.bin');
      const file = await fs.open(path, fs.OpenMode.CREATE | fs.OpenMode.WRITE_ONLY | fs.OpenMode.NOFOLLOW);
      try {
        if (await fs.write(file.fd, bytes.slice().buffer as ArrayBuffer) !== bytes.byteLength) throw new Error();
      } finally {
        await fs.close(file);
      }
    }
    if ((await hash.hash(path, 'sha256')).toLowerCase() !== 'HSP_DIGEST') throw new Error();
    hilog.info(0, 'MWBMarketCache', 'verified debug HSP, bytes=%{public}d', fs.statSync(path).size);
  } catch (_) {
    hilog.error(0, 'MWBMarketCache', 'could not prepare debug HSP');
  }
}
