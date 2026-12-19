"""Build local-only FFmpeg libraries from the verified archive, without a CLI or protocols."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
DEPS = ROOT / ".deps"
VERSION = "8.1.4"
SOURCE = DEPS / ("ffmpeg-" + VERSION)
LIBRARIES = ["avformat", "avcodec", "swresample", "avutil"]
COMMON = [
    "--disable-autodetect", "--disable-network", "--disable-programs", "--disable-doc",
    "--disable-debug", "--disable-everything", "--disable-protocols", "--disable-avdevice",
    "--disable-avfilter", "--disable-swscale", "--disable-asm", "--disable-symver",
    "--enable-pic", "--enable-small", "--enable-demuxer=mov,mp3,aac",
    "--enable-decoder=alac,aac,mp3float", "--enable-encoder=alac", "--enable-muxer=ipod",
    "--enable-parser=aac,mpegaudio"
]
TARGET = [
    "--enable-cross-compile", "--target-os=linux", "--arch=aarch64",
    "--cc=aarch64-unknown-linux-ohos-clang", "--cxx=aarch64-unknown-linux-ohos-clang++",
    "--ar=llvm-ar", "--ranlib=llvm-ranlib", "--nm=llvm-nm", "--strip=llvm-strip",
    "--enable-shared", "--disable-static", "--build-suffix=_mwb",
    "--extra-ldflags=-Wl,-z,relro,-z,now,-z,noexecstack,-z,max-page-size=16384"
]
# The HAP loads unversioned .so names. This make variable sets both the SONAME and
# the DT_NEEDED entries of the dependent libraries, without patching FFmpeg sources.
SONAME = "SHFLAGS=-shared -Wl,-soname,$(SLIBNAME) -Wl,-Bsymbolic -Wl,--version-script,$(SUBDIR)lib$(NAME).ver"


def build(host=False):
    env = os.environ.copy()
    if not (SOURCE / ".verified").is_file():
        raise SystemExit("Run python3 tools/prepare.py before building the media libraries.")
    if host:
        target = "host"
        config = COMMON + ["--disable-shared", "--enable-static", "--cc=" + env.get("CC", "cc")]
        identity = platform.machine().encode() + platform.system().encode()
    else:
        target = "pc"
        studio = Path(env.get("DEVECO_HOME", "/Applications/DevEco-Studio.app/Contents"))
        sdk = Path(env.get("DEVECO_SDK_HOME", studio / "sdk")) / "default"
        tools = sdk / "openharmony/native/llvm/bin"
        if not (tools / "aarch64-unknown-linux-ohos-clang").is_file():
            raise SystemExit("The HarmonyOS native toolchain was not found. Set DEVECO_HOME.")
        env["PATH"] = str(tools) + os.pathsep + env["PATH"]
        identity = (sdk / "sdk-pkg.json").read_bytes()
        # Use the environment to keep the local prefix out of avcodec_configuration().
        env["CFLAGS"] = env.get("CFLAGS", "") + " -ffile-prefix-map=" + str(ROOT) + "=."
        config = COMMON + TARGET
    fingerprint = hashlib.sha256(Path(__file__).read_bytes() + (SOURCE / ".verified").read_bytes()
                                 + identity + repr(config).encode()).hexdigest()
    folder = DEPS / ("ffmpeg-" + target)
    products = [folder / ("lib" + lib) / ("lib" + lib + (".a" if host else "_mwb.so")) for lib in LIBRARIES]
    products.append(folder / "public/usr/local/include/libavutil/avconfig.h")
    stamp = folder / ".built"
    if not (stamp.is_file() and stamp.read_text().strip() == fingerprint and all(p.is_file() for p in products)):
        folder.mkdir(exist_ok=True)
        if stamp.exists():
            stamp.unlink()
        with (folder / "build.log").open("w") as log:
            def run(cmd):
                process = subprocess.run(cmd, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT)
                if process.returncode:
                    raise SystemExit(f"FFmpeg {target} build failed. See {folder / 'build.log'}")
            if (folder / "ffbuild/config.mak").exists():
                run(["make", "distclean"])
            run(["../" + SOURCE.name + "/configure", *config])
            generated = (folder / "config.h").read_text()
            for flag in ("NETWORK", "GPL", "NONFREE", "VERSION3"):
                if "#define CONFIG_" + flag + " 0\n" not in generated:
                    raise SystemExit("Unexpected FFmpeg configuration: " + flag)
            protocols = (folder / "libavformat/protocol_list.c").read_text()
            if "URLProtocol ff_" in protocols or "&ff_" in protocols:
                raise SystemExit("The media library must not contain URL protocols")
            run(["make", "-j4", *([] if host else [SONAME])])
            # A case-insensitive volume otherwise lets FFmpeg's VERSION shadow
            # the standard C++ <version> header. Export only its public headers.
            run(["make", "-s", "install-headers", "DESTDIR=public"])
        if not all(p.is_file() for p in products):
            raise SystemExit("Incomplete FFmpeg outputs")
        stamp.write_text(fingerprint + "\n")
    if not host:
        dest = ROOT / "entry/libs/arm64-v8a"
        dest.mkdir(parents=True, exist_ok=True)
        for lib in products[:-1]:
            dynamic = subprocess.check_output(["llvm-readelf", "-d", lib], env=env, text=True)
            if f"Library soname: [{lib.name}]" not in dynamic or "_mwb.so." in dynamic:
                raise SystemExit(f"Unexpected SONAME or dependency in {lib.name}")
            out = dest / lib.name
            if not out.exists() or lib.read_bytes() != out.read_bytes():
                shutil.copyfile(lib, out)
    print(f"FFmpeg {VERSION} · {target} · local fd I/O only")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", action="store_true")
    build(parser.parse_args().host)
