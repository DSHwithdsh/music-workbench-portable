"""Inspect PC HAP and optional release APP, including each ELF's dynamic table."""
import argparse
import io
import hashlib
import json
from pathlib import Path
import struct
import zipfile

BUNDLED = {"libworkbench.so", "libc++_shared.so", "libavcodec_mwb.so",
           "libavutil_mwb.so", "libavformat_mwb.so", "libswresample_mwb.so"}
SYSTEM = {"libace_napi.z.so", "libz.so", "libnative_media_core.so", "libnative_media_codecbase.so",
          "libnative_media_acodec.so", "libc.so"}


def dependencies(data, name):
    # ELF64, little endian, ET_DYN, AArch64. Parse SHT_DYNAMIC with its linked string table.
    assert data[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<HH", data, 16) == (3, 183), name
    start, = struct.unpack_from("<Q", data, 40)
    stride, count = struct.unpack_from("<HH", data, 58)
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, start + i * stride) for i in range(count)]
    dynamic, = [s for s in sections if s[1] == 6]
    strings = sections[dynamic[6]]
    needed = set()
    soname = None
    for offset in range(dynamic[4], dynamic[4] + dynamic[5], dynamic[9]):
        tag, value = struct.unpack_from("<qQ", data, offset)
        assert tag not in (15, 29), f"{name}: unexpected RPATH/RUNPATH"
        if tag in (1, 14):
            index = strings[4] + value
            label = data[index:data.index(b"\0", index, strings[4] + strings[5])].decode()
            if tag == 14:
                soname = label
            else:
                needed.add(label)
    assert soname == name, (name, soname)
    assert needed <= BUNDLED | SYSTEM, (name, needed - BUNDLED - SYSTEM)
    return needed


def check(path, release=False, product='default'):
    with zipfile.ZipFile(path) as hap:
        assert hap.testzip() is None
        names = hap.namelist()
        assert len(names) == len(set(names))
        manifest = json.loads(hap.read("module.json"))
        app, module = manifest["app"], manifest["module"]
        assert app["compileSdkType"] == "HarmonyOS"
        assert app["minAPIVersion"] == 60000020 and app["targetAPIVersion"] == 260000026
        assert app["bundleName"] == "io.github.dshwithdsh.musicworkbench"
        assert app["versionName"] == "0.1.0" and app["versionCode"] == 10000
        assert app["debug"] is (not release) and app["buildMode"] == ("release" if release else "debug")
        assert module["deviceTypes"] == ["2in1"] and module["installationFree"] is False
        assert module["mainElement"] == "EntryAbility"
        assert {p["name"] for p in module["requestPermissions"]} == {
            "ohos.permission.INTERNET", "ohos.permission.FILE_ACCESS_PERSIST", "ohos.permission.PREPARE_APP_TERMINATE"}
        code = hap.read("ets/modules.abc")
        assert len(code) > 1024
        for marker in (b'musicworkbench.navidrome.v1', b'getOpenSubsonicExtensions', b'apiKeyAuthentication',
                       b'getMusicFolders', b'getStarred2', b'songIdToAdd'):
            assert (marker in code) == (product == "navidrome"), ("wrong extension payload", marker)
        assert b'BEGIN CERTIFICATE-----\nMI' not in code, "test certificate in application code"
        assert {n for n in names if n.endswith(".so")} == {"libs/arm64-v8a/" + lib for lib in BUNDLED}
        for name in BUNDLED:
            linked = dependencies(hap.read("libs/arm64-v8a/" + name), name)
            if name == "libworkbench.so":
                assert BUNDLED - {name} <= linked
        for name in ("libFLAC", "TagLib-MPL", "TagLib-LGPL", "utfcpp", "FFmpeg", "FFmpeg-LGPL"):
            assert hap.read("resources/rawfile/licenses/" + name + ".txt")
        for name in names:
            assert not name.lower().endswith((".p12", ".p7b", ".jks", ".pem", ".key", ".db", ".log", ".py"))
            assert "/._" not in "/" + name
            payload = hap.read(name)
            assert all(p not in payload for p in (b"/Volumes/", b"/Users/", b"/home/", b":\\Users\\")), name
    print("PC HAP", app["compileSdkVersion"], app["versionName"], path.stat().st_size,
          hashlib.sha256(path.read_bytes()).hexdigest())


def check_app(path, hap, product):
    with zipfile.ZipFile(path) as bundle:
        assert bundle.testzip() is None
        assert sorted(bundle.namelist()) == [f"entry-{product}.hap", "pac.json", "pack.info"]
        # Hvigor pretty-prints pack.info again in the embedded HAP. Compare
        # both JSON structures and every other member byte for byte.
        pack = json.loads(bundle.read("pack.info"))
        with zipfile.ZipFile(io.BytesIO(bundle.read(f"entry-{product}.hap"))) as inner, zipfile.ZipFile(hap) as standalone:
            assert inner.testzip() is None
            assert sorted(inner.namelist()) == sorted(standalone.namelist())
            assert inner.read("pack.info") == bundle.read("pack.info")
            assert json.loads(standalone.read("pack.info")) == pack
            for name in inner.namelist():
                if name != "pack.info":
                    assert inner.read(name) == standalone.read(name), "different APP member: " + name
        summary = pack["summary"]
        assert summary["app"]["bundleName"] == "io.github.dshwithdsh.musicworkbench"
        assert summary["app"]["version"] == {"name": "0.1.0", "code": 10000}
        assert len(summary["modules"]) == len(pack["packages"]) == 1
        entry = summary["modules"][0]
        assert entry["mainAbility"] == "EntryAbility" and entry["deviceType"] == ["2in1"]
        assert entry["apiVersion"]["compatible"] == 20 and entry["apiVersion"]["target"] == 26
        assert entry["distro"]["deliveryWithInstall"] and not entry["distro"]["installationFree"]
        assert pack["packages"][0]["name"] == f"entry-{product}"
    print("PC APP", path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run this check without Python optimization.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hap", type=Path)
    parser.add_argument("--app", type=Path, help="Check a release HAP and its matching unsigned APP")
    parser.add_argument("--product", choices=("default", "navidrome"), default="default")
    args = parser.parse_args()
    check(args.hap, release=args.app is not None, product=args.product)
    if args.app:
        check_app(args.app, args.hap, args.product)
