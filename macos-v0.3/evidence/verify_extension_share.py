"""End-to-end SMB delivery to a synthetic loopback-only share on a hosted Mac."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import pwd
import secrets
import socket
import subprocess
import sys
import tempfile
import time

from verify_navidrome import Client, Server, digest, encode


def run(*cmd, **options):
    return subprocess.run(cmd, text=True, timeout=45, check=True, **options)


@contextmanager
def shared(work, folder, smbd):
    # Do not enable File Sharing, edit system configuration, or use a user's
    # login or an existing server. Samba serves only a new synthetic directory.
    account = pwd.getpwuid(os.getuid()).pw_name
    assert account=="runner" and folder.is_relative_to(work) and folder.is_dir()
    assert work.stat().st_mode & 0o077 == 0 and not any(folder.iterdir())
    base = work/"samba"
    base.mkdir()
    for name in ("state", "cache", "lock", "private", "pids", "sockets"):
        (base/name).mkdir(mode=0o700)
    name = "MW"+secrets.token_hex(4)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
    conf = base/"test.conf"
    conf.write_text(f"""[global]
server role = standalone server
interfaces = 127.0.0.1/8
bind interfaces only = yes
hosts allow = 127.0.0.1
hosts deny = ALL
smb ports = {port}
server min protocol = SMB2
disable netbios = yes
disable spoolss = yes
load printers = no
printcap name = /dev/null
multicast dns register = no
state directory = {base}/state
cache directory = {base}/cache
lock directory = {base}/lock
private dir = {base}/private
pid directory = {base}/pids
ncalrpc dir = {base}/sockets
log file = {base}/qa.log
guest account = {account}
map to guest = Bad User
[{name}]
path = {folder}
read only = no
browseable = no
guest ok = yes
guest only = yes
force user = {account}
write list = {account}
store dos attributes = no
map archive = no
map readonly = no
ea support = no
create mask = 0600
directory mask = 0700
wide links = no
""")
    # Foreground, non-privileged, high port, fixed loopback address.
    # Foreground smbd watches stdin and exits on EOF. Keep the control
    # pipe open for the whole test even when Actions has closed its stdin.
    diagnostics = base/"diagnostics"
    with diagnostics.open("wb") as log:
        proc = subprocess.Popen([smbd, "--foreground", "--no-process-group", "--debug-stdout", "-d", "5",
                                 "--configfile="+str(conf)], cwd=base, stdin=subprocess.PIPE,
                                stdout=log, stderr=log, start_new_session=True)
    mount = work/"mounted"
    mount.mkdir(mode=0o700)
    try:
        for _ in range(90):
            if proc.poll() is not None:
                raise RuntimeError(f"Loopback test daemon exited ({proc.returncode})")
            try:
                with socket.create_connection(("127.0.0.1",port),timeout=.3):
                    break
            except OSError:
                time.sleep(.1)
        else:
            raise TimeoutError("Loopback SMB unavailable")
        endpoint = f"//guest:@127.0.0.1:{port}/{name}"
        run("/sbin/mount_smbfs", "-N", "-s", "-f", "0600", "-d", "0700",
            "-o", "nobrowse,nosuid,nodev,noexec,nostreams,soft", endpoint, mount)
        fs = run("/sbin/mount", capture_output=True).stdout.splitlines()
        assert mount.is_mount() and any(f" on {mount} (smbfs," in line for line in fs)
        for label, path in (("local",folder),("remote",mount)):
            st = path.stat()
            print(label, "mode",oct(st.st_mode & 0o777), "owner_matches",st.st_uid==os.getuid(),
                  "can_write",os.access(path,os.W_OK), flush=True)
        test = mount / ("probe-"+secrets.token_hex(6))
        test.mkdir()
        sample = test/"synthetic"
        sample.write_bytes(b"test")
        assert (folder/test.name/sample.name).read_bytes()==b"test"
        sample.unlink()
        test.rmdir()
        print("Guest directory and file round trip verified on disposable smbfs",flush=True)
        yield mount
    except Exception:
        # Emit only filesystem diagnostics from this synthetic loopback fixture.
        reasons = ("open_directory:", "mkdir", "permission denied", "access_denied", "check_access",
                   "denied write", "failed to create", "read only", "error opening", "create_directory",
                   "must be root", "invalid parameter", "invalid value", "unknown parameter")
        reasons += ("opendir", "read_only", "read-only", "writable", "symlink", "vfs_openat",
                    "not permitted", "errno", "unix user", "failed with error", "access_check", "probe-")
        for path in (diagnostics,base/"qa.log"):
            if not path.exists():
                continue
            lines = path.read_text(errors="replace").splitlines()
            for line in [s for s in lines if any(f in s.lower() for f in reasons)][-32:]:
                print(line[:220])
        raise
    finally:
        try:
            if mount.is_mount():
                run("/sbin/umount", mount)
        finally:
            proc.stdin.close()
            if proc.poll() is None:
                proc.terminate()
                proc.wait(15)


def exercise(work, binary, package, smbd, executable):
    os.environ["MUSIC_WORKBENCH_ROOT"] = str(work/"state")
    from extension_host import Store
    from music_core import Settings
    store = Store()
    store.install(package.read_bytes())
    store.enable()
    local = work/"local"
    local.mkdir()
    track = encode(Settings().ffmpeg, local/"咖啡.flac", "Café 乐队", 1)
    track.with_suffix(".lrc").write_text("[00:01.00]测试",encoding="utf-8")
    other = encode(Settings().ffmpeg, local/"同名.flac", "Café 乐队", 2, freq=905)
    with Server(binary, work/"server") as server, shared(work,server.music,smbd) as mount:
        client = Client(store, executable)
        try:
            key = client.connect(server, "QA SMB", mount)
            assert not list(server.music.glob("MWCheck*"))
            _, result = client.send(key, [track], local)
            assert result["added"]==1
            client.wait(key, "done")
            target = server.music/"合成乐团/合成专辑/Café 乐队.flac"
            assert digest(target)==digest(track)
            assert digest(target.with_suffix(".lrc"))==digest(track.with_suffix(".lrc"))
            assert len(client.call("search",profile=key,query="Café"))==1
            client.send(key, [other], local)
            client.wait(key,"conflict")
            assert digest(track)==digest(target) and digest(target)!=digest(other)
            assert not list(server.music.rglob("*.part"))
            client.call("remove",profile=key)
        finally:
            client.close()
    return dict(filesystem="smbfs", topology="loopback", packaged=bool(executable),
                location_probe=True, flac_lrc=True, verified_by_server=True, conflict_preserved=True)


def main():
    parser = argparse.ArgumentParser()
    for k in ("server","package","smbd","output","executable"):
        parser.add_argument("--"+k, required=k!="executable", type=Path)
    args = parser.parse_args()
    if (not __debug__ or sys.platform!="darwin" or os.getenv("RUNNER_ENVIRONMENT")!="github-hosted"
            or os.getenv("GITHUB_ACTIONS")!="true" or os.geteuid()==0):
        parser.error("Only for a disposable GitHub-hosted Mac")
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as folder:
        report = exercise(Path(folder).resolve(), args.server, args.package.resolve(strict=True),
                          args.smbd.resolve(strict=True), args.executable and args.executable.resolve(strict=True))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print(report)


if __name__=="__main__":
    main()
