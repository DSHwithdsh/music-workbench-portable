"""End-to-end SMB delivery to a synthetic loopback-only share on a hosted Mac."""
import argparse
from contextlib import contextmanager, ExitStack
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

from verify_navidrome import Client, Server, digest, encode, eventually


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
passdb backend = tdbsam:{base}/private/qa.tdb
unix password sync = no
pam password change = no
map to guest = Never
[{name}]
path = {folder}
read only = no
browseable = no
guest ok = no
valid users = {account}
write list = {account}
store dos attributes = no
map archive = no
map readonly = no
ea support = no
create mask = 0600
directory mask = 0700
wide links = no
""")
    # A guest token can be denied FILE_ADD_SUBDIRECTORY before a single
    # write enters the server. Use the same type of authenticated mount as
    # Finder. Only pdbedit requires root; point it at a new private Samba
    # database, never macOS accounts, the login Keychain or the system DB.
    pdbedit = smbd.parents[1]/"bin"/"pdbedit"
    assert pdbedit.is_file() and conf.resolve().is_relative_to(work)
    password = secrets.token_hex(24)
    try:
        run("/usr/bin/sudo", "-n", pdbedit, "--configfile="+str(conf),
            "-a", "-u", account, "-t", input=(password+"\n")*2, capture_output=True)
    finally:
        # Give the generated database and logs back to this test for both
        # the unprivileged server and TemporaryDirectory cleanup.
        run("/usr/bin/sudo", "-n", "/usr/sbin/chown", "-R", str(os.getuid()), base)
    assert (base/"private/qa.tdb").is_file()
    # Foreground, non-privileged, high port, fixed loopback address.
    # Foreground smbd watches stdin and exits on EOF. Keep the control
    # pipe open for the whole test even when Actions has closed its stdin.
    diagnostics = base/"diagnostics"
    with diagnostics.open("wb") as log:
        proc = subprocess.Popen([smbd, "--foreground", "--no-process-group", "--debug-stdout", "-d", "2",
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
        endpoint = f"//{account}:{password}@127.0.0.1:{port}/{name}"
        try:
            run("/sbin/mount_smbfs", "-N", "-s", "-f", "0600", "-d", "0700",
                "-o", "nobrowse,nosuid,nodev,noexec,nostreams,soft", endpoint, mount,
                capture_output=True)
        except (subprocess.SubprocessError, OSError):
            raise RuntimeError("Temporary SMB mount failed") from None
        del endpoint
        # Use an independent authenticated client for the concurrent edit.
        # Writing directly to Samba's backing file bypasses SMB lease breaks.
        smbclient = smbd.parents[1]/"bin"/"smbclient"
        assert smbclient.is_file()
        def remote_edit():
            source = work/"edit.txt"
            source.write_bytes(b"two")
            try:
                run(smbclient, "//127.0.0.1/"+name, "-p", str(port), "-U", account, "-c",
                    'put edit.txt "曲库 Music\\另一首.lrc"', cwd=work, capture_output=True,
                    env={"PATH":"/usr/bin:/bin", "LANG":"en_US.UTF-8", "PASSWD_FD":"0"},
                    input=password+"\n")
            except (subprocess.SubprocessError, OSError):
                raise RuntimeError("Concurrent loopback SMB client could not update the synthetic lyrics") from None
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
        print("Authenticated directory and file round trip verified on disposable smbfs",flush=True)
        yield mount, remote_edit
    except Exception:
        # Emit only filesystem diagnostics from this synthetic loopback fixture.
        for path in (diagnostics,base/"qa.log"):
            if path.exists():
                lines = path.read_text(errors="replace").splitlines()
                for code in ("NT_STATUS_ACCESS_DENIED", "NT_STATUS_LOGON_FAILURE",
                             "NT_STATUS_OBJECT_PATH_NOT_FOUND", "NT_STATUS_NO_SUCH_USER"):
                    if any(code in line for line in lines):
                        print("Synthetic share reported", code)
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
    server = Server(binary, work/"server")
    share = work/"private-share"
    share.mkdir()
    server.music = share/"曲库 Music"
    server.env["ND_MUSICFOLDER"] = str(server.music)
    with ExitStack() as scope:
        mount, remote_edit = scope.enter_context(shared(work, share, smbd))
        server.music.mkdir()
        scope.enter_context(server)
        client = Client(store, executable)
        try:
            key = client.connect(server, "QA SMB", mount/server.music.name)
            assert not list(server.music.glob("MWCheck*"))
            _, result = client.send(key, [track], local)
            assert result["added"]==1
            target = server.music/"合成乐团/合成专辑/Café 乐队.flac"
            client.wait(key, "done")
            assert digest(target)==digest(track)
            assert digest(target.with_suffix(".lrc"))==digest(track.with_suffix(".lrc"))
            assert len(client.call("search",profile=key,query="Café"))==1
            assert len(client.call("search",profile=key,query="Café 乐队"))==1
            client.send(key, [other], local)
            client.wait(key,"conflict")
            assert digest(track)==digest(target) and digest(target)!=digest(other)
            assert not list(server.music.rglob("*.part"))
            # Exercise the same SMB mount through the actual queue worker, not a local mirror.
            source = work/"本机同步"
            source.mkdir()
            second = encode(Settings().ffmpeg, source/"另一首.flac", "另一首", 3)
            lyric = source/"另一首.lrc"
            lyric.write_text("[00:01.00]歌词", encoding="utf-8")
            def sync(action, **kw):
                return client.call("sync", profile=key, action=action, **kw)
            assert sync("bind", local=str(source))["bound"]
            plan = sync("preview", full=True)
            assert plan["safe"] == 4 and not plan["blocked"]
            assert not (server.music/second.name).exists() and not list(source.glob("合成乐团"))
            assert sync("apply", token=plan["token"], mode="safe")["completed"] == 4
            assert digest(source/target.relative_to(server.music)) == digest(target)
            assert digest(second) == digest(server.music/second.name)
            assert digest(lyric) == digest(server.music/lyric.name)
            assert sync("preview", full=True)["total"] == 0
            lyric.write_text("one", encoding="utf-8")
            remote_edit()
            assert (server.music/lyric.name).read_bytes() == b"two"
            remote_lyric = mount/server.music.name/lyric.name
            eventually(lambda: remote_lyric.read_bytes() == b"two", timeout=45)
            plan = sync("preview", full=True)
            assert [r["kind"] for r in plan["rows"]] == ["conflict"] and plan["safe"] == 0, (
                [r["kind"] for r in plan["rows"]], plan["safe"], plan["counts"])
            assert sync("apply", token=plan["token"], mode="safe")["completed"] == 0
            assert (server.music/lyric.name).read_text() == "two" and lyric.read_text() == "one"
            assert not sync("unbind")["bound"]
            client.call("remove",profile=key)
            print("PASS bidirectional SMB sync, verified conflict protection and unbind")
        finally:
            client.close()
    return dict(filesystem="smbfs", topology="loopback", packaged=bool(executable),
                location_probe=True, flac_lrc=True, mixed_title=True, verified_by_server=True, conflict_preserved=True,
                bidirectional_sync=True, second_smb_client=True, conflict_skipped=True, unbind=True)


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
