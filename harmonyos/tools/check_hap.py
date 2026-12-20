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


BUNDLE = "io.github.dshwithdsh.musicworkbench"
LOCAL = BUNDLE + ".navidrome"
CLIENT = (b'getOpenSubsonicExtensions', b'apiKeyAuthentication', b'getMusicFolders',
          b'getStarred2', b'songIdToAdd', b'getPlaylist', b'setRating')


def check_module(path, name, release):
    client = name != "entry"
    local = name == "mwbnavlocal"
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        assert len(names) == len(set(names))
        manifest = json.loads(archive.read("module.json"))
        app, module = manifest["app"], manifest["module"]
        assert app["compileSdkType"] == "HarmonyOS"
        assert app["minAPIVersion"] == 60000020 and app["targetAPIVersion"] == 260000026
        assert app["bundleName"] == (LOCAL if local else BUNDLE)
        assert app["bundleType"] == ("appPlugin" if local else "app")
        assert app["versionName"] == "0.1.0" and app["versionCode"] == 10000
        assert app["debug"] is (not release) and app["buildMode"] == ("release" if release else "debug")
        assert module["name"] == name and module["type"] == ("shared" if client else "entry")
        assert module["deviceTypes"] == ["2in1"] and module["installationFree"] is False
        assert module["deliveryWithInstall"] is (name != "navidrome")
        assert not module.get("dependencies"), "entry must install without the optional module"
        code = archive.read("ets/modules.abc")
        assert len(code) > 1024
        assert b"releases/assets/898022139" not in code and b"mw-ext-navidrome-1.1.0-windows" not in code, \
            "public transport experiment in product code"
        assert not any(marker in code for marker in (b"MWBMarketCache", b"mwbextensionlab", b"127.0.0.1:45442")), \
            "extension lab in product code"
        assert not any(n.endswith("/market-test.bin") for n in names), "debug HSP fixture in product"
        for marker in CLIENT:
            assert (marker in code) == client, ("wrong extension payload", marker)
        for entry in names:
            assert not entry.lower().endswith((".p12", ".p7b", ".jks", ".pem", ".key", ".db", ".log",
                                              ".py", ".hsp", ".hap", ".har", ".hds"))
            assert "/._" not in "/" + entry
            payload = archive.read(entry)
            assert all(p not in payload for p in (b"/Volumes/", b"/Users/", b"/home/", b":\\Users\\")), entry
            assert b'BEGIN CERTIFICATE-----\nMI' not in payload, "test certificate in application code"
        libraries = {n for n in names if n.endswith(".so")}
        if client:
            assert not libraries and not module.get("requestPermissions") and not module.get("abilities")
        else:
            assert module["mainElement"] == "EntryAbility"
            assert {p["name"] for p in module["requestPermissions"]} == {
                "ohos.permission.INTERNET", "ohos.permission.FILE_ACCESS_PERSIST",
                "ohos.permission.PREPARE_APP_TERMINATE", "ohos.permission.kernel.SUPPORT_LOCAL_PLUGIN"}
            context = json.loads(archive.read("pkgContextInfo.json"))
            for target in ["navidrome", "mwbnavlocal"]:
                assert context[target]["moduleName"] == target
                assert context[target]["bundleName"] == (LOCAL if target == "mwbnavlocal" else "")
            assert libraries == {"libs/arm64-v8a/" + lib for lib in BUNDLED}
            for lib in BUNDLED:
                linked = dependencies(archive.read("libs/arm64-v8a/" + lib), lib)
                if lib == "libworkbench.so":
                    assert BUNDLED - {lib} <= linked
            for label in ("libFLAC", "TagLib-MPL", "TagLib-LGPL", "utfcpp", "FFmpeg", "FFmpeg-LGPL"):
                assert archive.read("resources/rawfile/licenses/" + label + ".txt")
    print("PC", name, app["compileSdkVersion"], app["versionName"], path.stat().st_size,
          hashlib.sha256(path.read_bytes()).hexdigest())


def check_app(path, hap, hsp):
    with zipfile.ZipFile(path) as bundle:
        assert bundle.testzip() is None
        members = {"entry-default.hap": hap, "navidrome-default.hsp": hsp}
        assert sorted(bundle.namelist()) == sorted([*members, "pac.json", "pack.info"])
        pack = json.loads(bundle.read("pack.info"))
        for component, standalone in members.items():
            with zipfile.ZipFile(io.BytesIO(bundle.read(component))) as inner, zipfile.ZipFile(standalone) as outer:
                assert inner.testzip() is None
                assert sorted(inner.namelist()) == sorted(outer.namelist())
                assert json.loads(inner.read("pack.info")) == pack
                # Standalone module builds list just that module. assembleApp replaces
                # this file in BOTH embedded components with the full distribution map.
                label = component.split("-")[0]
                single = {"summary": {"app": pack["summary"]["app"], "modules": [
                    item for item in pack["summary"]["modules"] if item["distro"]["moduleName"] == label]},
                    "packages": [item for item in pack["packages"] if item["name"] == label + "-default"]}
                assert json.loads(outer.read("pack.info")) in (pack, single)
                for name in inner.namelist():
                    if name != "pack.info":
                        assert inner.read(name) == outer.read(name), "different APP member: " + name
        summary = pack["summary"]
        assert summary["app"]["bundleName"] == BUNDLE
        assert summary["app"]["version"] == {"name": "0.1.0", "code": 10000}
        assert len(summary["modules"]) == len(pack["packages"]) == 2
        assert {p["name"]: p["deliveryWithInstall"] for p in pack["packages"]} == {
            "entry-default": True, "navidrome-default": False}
        for entry in summary["modules"]:
            distro = entry["distro"]
            assert entry["deviceType"] == ["2in1"]
            assert entry["apiVersion"]["compatible"] == 20 and entry["apiVersion"]["target"] == 26
            assert not distro["installationFree"]
            if distro["moduleName"] == "entry":
                assert entry["mainAbility"] == "EntryAbility" and distro["deliveryWithInstall"]
            else:
                assert distro["moduleName"] == "navidrome" and not distro["deliveryWithInstall"]
    print("PC APP", path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run this check without Python optimization.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hap", type=Path)
    parser.add_argument("--app", type=Path, help="Check the unsigned release APP and its components")
    parser.add_argument("--hsp", type=Path, required=True)
    parser.add_argument("--plugin", type=Path, required=True)
    parser.add_argument("--checksum", type=Path, help="Validate the companion mwbnavlocal.hsp.sha256")
    args = parser.parse_args()
    for item, name in [(args.hap, "entry"), (args.hsp, "navidrome"), (args.plugin, "mwbnavlocal")]:
        check_module(item, name, args.app is not None)
    with zipfile.ZipFile(args.hap) as root:
        expected = json.loads(root.read("resources/rawfile/navidrome-package.json"))
        assert expected == {"versionName": "0.1.0", "versionCode": 10000, "bytes": args.plugin.stat().st_size,
                            "sha256": hashlib.sha256(args.plugin.read_bytes()).hexdigest()}, "wrong appPlugin"
    if args.checksum:
        assert args.checksum.read_bytes() == (expected["sha256"] + "  mwbnavlocal.hsp\n").encode("ascii"), \
            "wrong appPlugin checksum file"
    if args.app:
        check_app(args.app, args.hap, args.hsp)
