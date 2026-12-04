#!/bin/sh
set -eu
cd /app
umask 077
db_dir=/data/data/com.apple.android.music/files/mpl_db
mkdir -p "$db_dir"
# The container runtime provides /proc and /dev. Check the shipped service and its
# dynamic linker before asking for any account input.
/system/bin/main --help >/dev/null
database="$db_dir/kvs.sqlitedb"
if [ -f "$database" ]; then
    exec /system/bin/main -H 0.0.0.0
fi
printf 'Apple ID: '
IFS= read -r workbench_user
printf '密码（输入不显示）: '
trap 'stty echo 2>/dev/null || true' EXIT INT TERM
stty -echo
IFS= read -r workbench_password
stty echo
printf '\n'
trap - EXIT INT TERM
if [ -z "$workbench_user" ] || [ -z "$workbench_password" ]; then
    printf '账号或密码为空，未启动。\n' >&2
    exit 2
fi
exec /system/bin/main -H 0.0.0.0 -L "$workbench_user:$workbench_password"
