"""Build the optional extension, separately from both Windows installers."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "extensions/navidrome"


def build(output, refresh_pin=False, *, standalone=False):
    meta = json.loads((SOURCE/"manifest.json").read_text(encoding="utf-8"))
    name = f"mw-ext-{meta['id']}-{meta['version']}-{meta['platform']}.zip"
    output.mkdir(parents=True, exist_ok=True)
    package = output/name
    with zipfile.ZipFile(package, "w", allowZip64=False) as z:
        for filename in ("manifest.json", *(m+".py" for m in meta["modules"])):
            entry = zipfile.ZipInfo(filename, (2026, 1, 1, 0, 0, 0))
            entry.create_system = 0
            entry.external_attr = 0x20
            data = (SOURCE/filename).read_text(encoding="utf-8-sig").encode("utf-8")
            if filename.endswith(".py"):
                compile(data, filename, "exec")
            z.writestr(entry, data, compress_type=zipfile.ZIP_STORED)
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    (output/(name+".sha256")).write_text(digest+"  "+name+"\n", encoding="ascii", newline="\n")
    if standalone:
        print(package, digest)
        return package
    host = ROOT/"src/extension_host.py"
    src = host.read_bytes()
    new, n = re.subn(rb'(?m)^NAVIDROME_SHA256 = "[a-f0-9]{64}"',
                     b'NAVIDROME_SHA256 = "'+digest.encode()+b'"', src)
    if n != 1:
        raise ValueError("Missing extension pin")
    if src != new:
        if not refresh_pin:
            raise ValueError("Review the extension diff and use --refresh-pin before rebuilding the application")
        host.write_bytes(new)
    print(package, digest)
    return package


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--refresh-pin", action="store_true")
    parser.add_argument("--standalone", action="store_true", help="Build without reading or updating the desktop pin")
    args = parser.parse_args()
    build(args.output, args.refresh_pin, standalone=args.standalone)
