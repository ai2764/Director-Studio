#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
root="$PWD"
export DS_FIRST_HOME="${DS_FIRST_HOME:-$root/Library}"
mkdir -p "$DS_FIRST_HOME"
export TMPDIR="$DS_FIRST_HOME/tmp"
mkdir -p "$TMPDIR"
if [ "$#" -gt 0 ]; then
  exec "$root/Studio/runtime/python/bin/python3" -I -B -X utf8 "$root/Studio/launch.py" "$@"
fi
nohup "$root/Studio/runtime/python/bin/python3" -I -B -X utf8 "$root/Studio/launch.py" >>"$DS_FIRST_HOME/studio.log" 2>&1 </dev/null &
echo "Opening Director Studio. If the browser does not open, see Library/address.txt."
