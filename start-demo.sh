#!/bin/sh
set -eu

case "$0" in
    */*) CDPATH='' cd -P -- "${0%/*}" ;;
esac
exec sh ./start.sh --demo "$@"
