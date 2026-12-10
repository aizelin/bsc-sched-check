# Copyright 2026 The bsc-sched-check Authors
# SPDX-License-Identifier: Apache-2.0
"""Pure-Python tests on Verilog and schedules recorded from bsc 2026.07.1 (tests/fixtures).

They cover everything before the solver: parsing, the next-state rewrite, the miter and the command line.
The proofs themselves need SymbiYosys and Yices; tests/run.sh runs them from freshly compiled modules."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(HERE), "bsc_sched_check.py")
FIX = os.path.join(HERE, "fixtures")

PARTS = {
    "mkConflict": "A:r1 A:r2 A:set B:a B:b Q:quiescent",
    "mkQueue": "A:put A:consume A:reset_cnt B:acc B:cnt B:q_s_full B:q_s_empty B:q_s_data0 B:q_s_data1 Q:quiescent",
    "mkGuard": "A:push A:pop A:stage A:toggle B:busy B:seen B:s1_s_full B:s1_s_empty B:s1_s_data0 B:s1_s_data1 "
               "B:s2_s_full B:s2_s_empty B:s2_s_data0 B:s2_s_data1 Q:quiescent",
    "mkQueueInl": "A:put A:consume B:acc B:q_s_full B:q_s_empty B:q_s_data0 B:q_s_data1 Q:quiescent",
}


def run(*args):
    p = subprocess.run([sys.executable, TOOL] + list(args), capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def inputs(m):
    return os.path.join(FIX, m, m + ".v"), os.path.join(FIX, m, m + ".sched")


class Generate(unittest.TestCase):
    def test_writes_the_four_files(self):
        for m in PARTS:
            with self.subTest(module=m), tempfile.TemporaryDirectory() as out:
                rc, log = run(*inputs(m), out)
                self.assertEqual(rc, 0, log)
                self.assertEqual(sorted(os.listdir(out)), sorted([m + "_ns.v", "fifo2_ns.v", "miter.v", "check.sby"]))

    def test_list_parts(self):
        for m, parts in PARTS.items():
            with self.subTest(module=m), tempfile.TemporaryDirectory() as out:
                rc, log = run("--list-parts", *inputs(m), out)
                self.assertEqual(rc, 0, log)
                self.assertEqual(log.split(), parts.split())

    def test_only_keeps_one_assertion(self):
        with tempfile.TemporaryDirectory() as full, tempfile.TemporaryDirectory() as one:
            self.assertEqual(run(*inputs("mkConflict"), full)[0], 0)
            rc, log = run("--only", "B:a", *inputs("mkConflict"), one)
            self.assertEqual(rc, 0, log)
            size = lambda d: os.path.getsize(os.path.join(d, "miter.v"))
            self.assertLess(size(one), size(full))

    def test_mutant_changes_the_miter(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.assertEqual(run(*inputs("mkConflict"), a)[0], 0)
            rc, log = run("--mutate-fire", "r1", *inputs("mkConflict"), b)
            self.assertEqual(rc, 0, log)
            self.assertIn("MUTANT: rule r1", log)
            with open(os.path.join(a, "miter.v")) as fa, open(os.path.join(b, "miter.v")) as fb:
                self.assertNotEqual(fa.read(), fb.read())


class Errors(unittest.TestCase):
    def test_unknown_mutant_rule_is_refused(self):
        with tempfile.TemporaryDirectory() as out:
            rc, log = run("--mutate-fire", "nosuch", *inputs("mkConflict"), out)
            self.assertEqual(rc, 2, log)

    def test_missing_input_exits_2(self):
        with tempfile.TemporaryDirectory() as out:
            rc, log = run(os.path.join(out, "none.v"), os.path.join(out, "none.sched"), out)
            self.assertEqual(rc, 2, log)

    def test_bad_usage_exits_2(self):
        self.assertEqual(run("only-one-argument")[0], 2)
        self.assertEqual(run("--no-such-option", "a", "b", "c")[0], 2)

    def test_version(self):
        rc, log = run("--version")
        self.assertEqual(rc, 0)
        self.assertRegex(log, r"^bsc-sched-check \d+\.\d+\.\d+")


if __name__ == "__main__":
    unittest.main()
