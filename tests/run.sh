#!/bin/bash
# Copyright 2026 The bsc-sched-check Authors
# SPDX-License-Identifier: Apache-2.0
# Test suite: compile three small Bluespec modules with bsc, check that each passes, check that every
# "scheduler fires rule R unconditionally" mutant is refused, and that a module whose firing conditions bsc inlined
# is rejected as unsupported.
#
#   BSC_HOME  bsc installation (bin/bsc, lib/Verilog); default $HOME/bsc-src/inst
#   TOOLS     directory holding bin/{yosys,sby,yices} if they are not on PATH
#   OUT       scratch directory (default tests/out)
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$here")
OUT=${OUT:-$here/out}
[ -n "${TOOLS-}" ] && export PATH="$TOOLS/bin:$PATH"
rm -rf "$OUT"; mkdir -p "$OUT"
bash "$here/build.sh" || { echo "FAIL: bsc compilation"; exit 1; }
fail=0
expect() {  # expect <exit code> <label> <command...>
  want=$1; label=$2; shift 2
  "$@" > "$OUT/last.txt" 2>&1; got=$?
  if [ "$got" = "$want" ]; then echo "ok   $label (exit $got)"; else echo "BAD  $label: exit $got, expected $want"; tail -n 5 "$OUT/last.txt"; fail=1; fi
}
chk() { python3 "$root/bsc_sched_check.py" "$@"; }
for m in mkConflict mkQueue mkGuard; do
  g=$here/gen/$m
  expect 0 "$m passes" chk --run "$g/$m.v" "$g/$m.sched" "$OUT/$m"
  for r in $(grep -o "^  assign WILL_FIRE_RL_[A-Za-z0-9_]* =" "$g/$m.v" | sed 's/.*WILL_FIRE_RL_//;s/ =//'); do
    expect 1 "$m mutant WILL_FIRE_RL_$r forced" chk --run --mutate-fire "$r" "$g/$m.v" "$g/$m.sched" "$OUT/$m-mut-$r"
  done
done
g=$here/gen/mkQueueInl
expect 2 "mkQueueInl rejected (inlined firing condition)" chk --run "$g/mkQueueInl.v" "$g/mkQueueInl.sched" "$OUT/mkQueueInl"
[ $fail = 0 ] && echo "ALL TESTS PASS" || echo "SOME TESTS FAILED"
exit $fail
