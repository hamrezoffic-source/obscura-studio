#!/bin/sh
set -eu

case "$0" in
    */*) CDPATH='' cd -P -- "${0%/*}" ;;
esac
exec python3 -X utf8 -B app.py "$@"
