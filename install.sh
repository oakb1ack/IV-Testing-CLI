#!/bin/sh
set -eu
exec python3 "$(dirname "$0")/src/iv_update.py"
