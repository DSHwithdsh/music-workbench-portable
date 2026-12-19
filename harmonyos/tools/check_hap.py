"""Inspect the actual built HAP, not the source manifest."""
import hashlib
import json
from pathlib import Path
import sys
import zipfile

path = Path(sys.argv[1])
with zipfile.ZipFile(path) as hap:
    assert hap.testzip() is None
    names = hap.namelist()
    assert len(names) == len(set(names))
    manifest = json.loads(hap.read("module.json"))
    app, module = manifest["app"], manifest["module"]
    assert app["compileSdkType"] == "HarmonyOS"
    assert app["bundleName"] == "io.github.dshwithdsh.musicworkbench"
    assert app["versionName"] == "0.1.0" and app["debug"]
    assert module["deviceTypes"] == ["2in1"]
    assert module["mainElement"] == "EntryAbility"
    assert len(hap.read("ets/modules.abc")) > 1024
    for name in ("libworkbench.so", "libc++_shared.so", "libavcodec_mwb.so",
                 "libavutil_mwb.so", "libavformat_mwb.so", "libswresample_mwb.so"):
        data = hap.read("libs/arm64-v8a/" + name)
        assert data[:6] == b"\x7fELF\x02\x01" and int.from_bytes(data[18:20], "little") == 183
    for name in ("libFLAC", "TagLib-MPL", "TagLib-LGPL", "utfcpp", "FFmpeg", "FFmpeg-LGPL"):
        assert hap.read("resources/rawfile/licenses/" + name + ".txt")
    assert not any(n.endswith((".p12", ".p7b", ".jks", ".pem", ".key", ".db", ".log", ".py")) or
                   "/._" in n for n in names)
print("PC HAP", app["compileSdkVersion"], app["versionName"], path.stat().st_size,
      hashlib.sha256(path.read_bytes()).hexdigest())
