#!/bin/bash
# Copyright 2026 The bsc-sched-check Authors
# SPDX-License-Identifier: Apache-2.0
# Compile the three test modules with bsc into tests/gen/<Module>/ (Verilog + schedule).
# BSC_HOME (default $HOME/bsc-src/inst) must contain bin/bsc and lib/Verilog.
set -e
here=$(cd "$(dirname "$0")" && pwd)
BSC_HOME=${BSC_HOME:-$HOME/bsc-src/inst}
export PATH="$BSC_HOME/bin:$PATH"
for m in Conflict:mkConflict Queue:mkQueue Queue:mkQueueInl Guard:mkGuard; do
  p=${m%%:*}; t=${m##*:}; d=$here/gen/$t
  rm -rf "$d"; mkdir -p "$d"
  (cd "$here/bsv" && bsc -verilog -u -g "$t" -show-schedule -keep-fires -vdir "$d" -bdir "$d" -info-dir "$d" "$p.bsv" > "$d/bsc.log" 2>&1) \
    || { tail -n 40 "$d/bsc.log"; exit 1; }
done
echo "bsc: $(bsc -v 2>&1 | head -1)"
