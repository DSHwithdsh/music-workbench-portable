"""Reassemble the historical Windows service archive from two pinned public inputs."""

import argparse
import gzip
import hashlib
import io
import stat
import tarfile
import zipfile
from pathlib import Path, PurePosixPath


UBUNTU_SHA256 = "242cd8898b33ea806ef5f13b1076ed7c76f9f989d18384452f7166692438ff1a"
WRAPPER_SHA256 = "4bf5ec7869c57baeab13832d14b5c8d1c1167a6dd492a837f1d9b8fb42c2d67a"
TAR_SHA256 = "76565462f40f42407eeb30de0d20d84acbfae41f310357b0cb27372b42848ac4"


def verify(stream, expected, label):
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"{label} SHA-256 mismatch: {digest.hexdigest()}")


def checked_name(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Unsafe archive path: {name}")
    return name.removeprefix("./")


def add_wrapper(archive, target):
    for entry in archive.infolist():
        name = checked_name(entry.filename)
        if name != "wrapper" and not name.startswith("rootfs/"):
            continue
        if name.startswith("rootfs/data/") and not entry.is_dir() and not name.endswith("/.gitkeep"):
            raise ValueError("Unexpected account data in upstream wrapper release")
        member = tarfile.TarInfo("root/" + name.rstrip("/"))
        member.uid = member.gid = 0
        member.uname = member.gname = "root"
        member.mode = 0o755 if entry.is_dir() or name == "wrapper" or "/bin/" in name else 0o644
        if entry.is_dir():
            member.type = tarfile.DIRTYPE
        elif stat.S_ISLNK(entry.external_attr >> 16):
            member.type = tarfile.SYMTYPE
            member.linkname = archive.read(entry).decode()
        else:
            member.size = entry.file_size
            with archive.open(entry) as content:
                target.addfile(member, content)
            continue
        target.addfile(member)


def write_archive(ubuntu, wrapper, output):
    with tarfile.open(fileobj=ubuntu, mode="r:gz") as source, tarfile.open(
        fileobj=output, mode="w:gz", compresslevel=6, format=tarfile.PAX_FORMAT
    ) as target:
        for member in source:
            if checked_name(member.name) in {"etc/wsl.conf", "etc/resolv.conf", "etc/hostname", "etc/hosts"}:
                continue
            if member.isfile():
                with source.extractfile(member) as content:
                    target.addfile(member, content)
            else:
                target.addfile(member)

        with zipfile.ZipFile(wrapper) as archive:
            add_wrapper(archive, target)
        dev = tarfile.TarInfo("root/rootfs/dev")
        dev.type = tarfile.DIRTYPE
        dev.mode = 0o755
        target.addfile(dev)
        config = b"[user]\ndefault=root\n[boot]\nsystemd=false\n"
        member = tarfile.TarInfo("etc/wsl.conf")
        member.mode = 0o644
        member.size = len(config)
        target.addfile(member, io.BytesIO(config))


def build(ubuntu_path, wrapper_path, output_dir):
    target = output_dir / "clean-rootfs.tar.gz"
    with ubuntu_path.open("rb") as ubuntu, wrapper_path.open("rb") as wrapper:
        verify(ubuntu, UBUNTU_SHA256, "Ubuntu Base")
        verify(wrapper, WRAPPER_SHA256, "Wrapper ZIP")
        ubuntu.seek(0)
        wrapper.seek(0)
        output_dir.mkdir()
        created_target = False
        try:
            with target.open("xb") as output:
                created_target = True
                write_archive(ubuntu, wrapper, output)
            with gzip.open(target, "rb") as stream:
                verify(stream, TAR_SHA256, "Uncompressed tar")
        except BaseException:
            if created_target:
                target.unlink(missing_ok=True)
            output_dir.rmdir()
            raise
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ubuntu", type=Path, required=True, help="Ubuntu Base 22.04.5 amd64 tar.gz")
    parser.add_argument("--wrapper", type=Path, required=True, help="Pinned Wrapper.x86_64.latest.zip")
    parser.add_argument("--output", type=Path, required=True, help="New directory under an existing parent")
    args = parser.parse_args()
    try:
        target = build(args.ubuntu, args.wrapper, args.output)
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as error:
        parser.exit(1, f"{error}\n")
    print(f"{target}\nUncompressed tar SHA-256: {TAR_SHA256}")


if __name__ == "__main__":
    main()
