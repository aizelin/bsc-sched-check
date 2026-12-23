<div align="center">

# bsc-sched-check

[Français](README.fr.md) · **English**

**Does the Verilog that `bsc` generated really do what `bsc`'s schedule says?**<br/>
Find out with one model-checking run, for every state and every input.

[![CI](https://github.com/aizelin/bsc-sched-check/actions/workflows/ci.yml/badge.svg)](https://github.com/aizelin/bsc-sched-check/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/aizelin/bsc-sched-check?color=283272)](https://github.com/aizelin/bsc-sched-check/releases)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](pyproject.toml)
![Dependencies: none](https://img.shields.io/badge/runtime%20dependencies-none-2e7d32)
![Status: alpha](https://img.shields.io/badge/status-alpha-c2410c)

[Why](#why-does-this-exist) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Install](#installation) · [Usage](#usage) · [What is proved](#what-is-proved) · [Limits](#what-is-not-proved) · [FAQ](#faq) · [Contribute](#contributing)

</div>

---

`bsc-sched-check` is a **translation validator** for the [Bluespec](https://github.com/B-Lang-org/bsc) compiler. Given
the Verilog that `bsc` generated for a module and the schedule that `bsc` printed for it, it asks a solver one
question: *in one clock cycle, from any state and for any input, does the hardware do exactly what executing the fired
rules one after the other, in the printed order, would do?* If the answer is yes, you get `PASS`. If not, you get
`FAIL` and a waveform that shows the cycle where the two disagree.

It is a single Python file, standard library only, built on [SymbiYosys](https://github.com/YosysHQ/sby) and
[Yices](https://yices.csl.sri.com/).

## Why does this exist?

A Bluespec design is a set of **rules**: guarded actions that each look atomic. The compiler lets several rules fire
in the same clock cycle and promises that the result is the same as running them **one at a time**, in a *logical
execution order* it computes (`bsc -show-schedule` prints it). Each rule sees the state left by the previous ones and
fires only if its guard holds in that state.

The hardware you ship is the generated Verilog, not the rules. Between the two sit the scheduler (urgency, conflicts,
ordering) and the code generator. If either gets one case wrong, two rules write the same register in the same cycle,
or a rule fires when a conflicting rule should have blocked it, and **the design silently stops behaving like any
sequence of rules**. Simulation finds this only if a test happens to hit the cycle.

This matters most when someone reasons about the rule semantics, for instance by proving properties of a Bluespec
model: the link from rules to Verilog is then an unchecked assumption. `bsc-sched-check` turns that assumption into a
fact, **checked on each compiler run, without having to trust the scheduler's implementation**.

| You have | You want | This tool gives |
|---|---|---|
| a Bluespec design that simulates fine | confidence that the schedule `bsc` printed is what the Verilog does | a pass/fail result over **all** states, not only the ones your tests reach |
| proofs or reviews done on the rule-level model | to close the gap to the Verilog | a per-compile check of the rules-to-Verilog step |
| a scheduler pragma or a compiler upgrade | to see whether anything moved | a regression check you can run in CI |

## How it works

```mermaid
flowchart LR
  BSV["Design.bsv"] -->|"bsc -verilog -keep-fires<br/>-show-schedule"| V["mkTop.v"]
  BSV --> S["mkTop.sched<br/>logical execution order"]
  V --> T(["bsc-sched-check"])
  S --> T
  T --> M["miter.v + check.sby"]
  M -->|"SymbiYosys + Yices"| R{{"PASS<br/>or FAIL + VCD"}}
```

The tool rewrites the Verilog into the next-state function of the module (state registers become inputs, the
`WILL_FIRE_RL_*` decisions are cut, FIFO2 instances are replaced by their next-state function). It then builds a
**miter**: the hardware, looped back on its own firing decisions, against a chain of copies of the module, one per
element of the logical order. Each copy executes only its element, applied only if the hardware fired it, on the state
left by the previous copy.

```mermaid
flowchart LR
  S0(("state S")) --> H["hardware H<br/>one clock cycle"] --> N1(("next state N"))
  S0 --> C1["copy: r1<br/>if H fired it"] --> C2["copy: r2<br/>if H fired it"] --> C3["copy: set<br/>if H fired it"] --> N2(("state N'"))
  N1 -. "must be equal" .- N2
```

- **Translation validation of one `bsc` run.** The scheduler is not trusted; its output is checked.
- **All states, all inputs.** The property holds for every register and FIFO state, not only reachable ones.
- **Self-test included.** `--mutate-fire R` builds a scheduler that fires rule `R` too often; the check must refuse it.
- **No dependencies.** One Python file, standard library only.

## Requirements

- Python 3.9 or later.
- The open-source [Bluespec compiler](https://github.com/B-Lang-org/bsc) to produce the inputs (tested with release
  2026.07.1).
- Yosys, SymbiYosys and Yices for `--run`, for example from the
  [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build).

## Installation

```sh
pipx install git+https://github.com/aizelin/bsc-sched-check@v0.1.0
# or, in a virtual environment:
python -m pip install git+https://github.com/aizelin/bsc-sched-check@v0.1.0
```

This installs the `bsc-sched-check` command. The tool is also usable without installation:
`python3 bsc_sched_check.py ...`.

## Quick start

> [!IMPORTANT]
> Compile with `-keep-fires` (the tool needs the `CAN_FIRE_RL_*` and `WILL_FIRE_RL_*` signals) and `-show-schedule`.

```console
$ bsc -verilog -keep-fires -show-schedule -g mkConflict Conflict.bsv   # writes mkConflict.v and mkConflict.sched
$ bsc-sched-check --run --tools ~/oss-cad-suite mkConflict.v mkConflict.sched out
mkConflict: 2 registers, 0 FIFO2, 2 rules, chain of 3 copies (r1, r2, set), 6 assertions
PASS: 6 assertions hold
```

Now the same module with a scheduler that fires rule `r1` whatever its guard says. The check must refuse it:

```console
$ bsc-sched-check --run --tools ~/oss-cad-suite --mutate-fire r1 mkConflict.v mkConflict.sched out-mut
mkConflict: 2 registers, 0 FIFO2, 2 rules, chain of 3 copies (r1, r2, set), 6 assertions; MUTANT: rule r1 fed WILL_FIRE=1
FAIL: scheduler mismatch; 1 failing assertion(s)
```

A failing run leaves a VCD counterexample under `out-mut/check/engine_0/`: open it in GTKWave to see the cycle.

<details>
<summary><b>The module behind this example</b> (<code>tests/bsv/Conflict.bsv</code>) and the schedule <code>bsc</code> printed</summary>

```bsv
(* synthesize *)
module mkConflict(ConflictIfc);
  Reg#(Bit#(8)) a <- mkReg(0);
  Reg#(Bit#(8)) b <- mkReg(1);

  // r1 reads b and writes a; r2 reads a and writes b: neither can precede the other.
  (* descending_urgency = "r2, r1" *)
  rule r1 (a < 200);
    a <= b + 1;
  endrule

  rule r2 (b != 7);
    b <= a;
  endrule

  method Action set(Bit#(8) v);
    a <= v;
  endmethod

  method Bit#(8) get() = a;
endmodule
```

```text
Rule: r1
Predicate: a < 8'd200
Blocking rules: r2

Rule: r2
Predicate: ! (b == 8'd7)
Blocking rules: (none)

Logical execution order: get, r1, r2, set
```

`r1` and `r2` conflict, so `bsc` makes `r2` block `r1` and fixes the order `get, r1, r2, set`. The check confirms that
the generated Verilog fires them accordingly and computes the state that order implies.

</details>

## Usage

```text
bsc-sched-check [options] <top.v> <schedule> <outdir>
```

| Argument / option | Meaning |
|---|---|
| `<top.v>` | Verilog from `bsc -verilog -keep-fires` for one module |
| `<schedule>` | the `.sched` file of `bsc -show-schedule`, or a text file with one element name per line |
| `<outdir>` | receives `<top>_ns.v`, `fifo2_ns.v`, `miter.v` and `check.sby` |
| `--run` | also run SymbiYosys on the generated files (without it, only the files are written) |
| `--tools DIR` | directory holding `bin/yosys`, `bin/sby` and `bin/yices`, when they are not on `PATH` |
| `--list-parts` | print the assertion ids and stop |
| `--only ID` | keep a single assertion: a smaller cone of influence helps the solver on large designs |
| `--mutate-fire R` | self-test: feed the hardware `WILL_FIRE_RL_R = 1` regardless of its guard; the check must fail |
| `--version` | print the version and exit |

| Exit status | Meaning |
|:-:|---|
| **0** | all assertions hold |
| **1** | an assertion fails: the hardware and the logical order disagree (a VCD counterexample is left in `<outdir>`) |
| **2** | unsupported input or tool error |

## What is proved

For one module, for **every** register and FIFO2 state and every input, in one clock cycle:

| Assertion | Name | What it says |
|:-:|---|---|
| **A** | guards | every rule the hardware fires has its predicate (`CAN_FIRE_RL_r`) true in the state the logical order presents to it; every method called has its `RDY_` true in that state |
| **B** | atomicity and conflicts | running the fired elements one by one in the logical order, from the state at the start of the cycle, gives exactly the next state of the hardware, for each register and each FIFO2 (head slot compared when non-empty, second slot when full). Wrong conflict handling, a wrong order, or a rule firing when it should have been blocked shows up here |
| **Q** | pre-flight | with no rule firing and no method called, no state changes. This guards the tool's own assumption (see below); a failure is reported as unsupported input |

Environment assumption: a method is called only when its `RDY_` is true, and FIFO2 states are the three reachable
ones.

## What is not proved

> [!WARNING]
> `bsc-sched-check` is alpha software. Read this list before you rely on a `PASS`.

- Not a proof that `bsc`'s schedule is *good* (urgency choices, performance), only that the Verilog matches it.
- One cycle from an arbitrary state: no multi-cycle, liveness or reachability property. An unreachable state can in
  principle yield a spurious failure (none seen so far).
- The correctness of the SMT tools, of `FIFO2_ns.v` (a hand-written next-state copy of `bsc`'s `FIFO2.v`, not itself
  verified here), and of this tool's text rewriting of the Verilog.
- Combinational outputs (method return values) are not compared; only state and guards are.
- Arithmetic-heavy designs (wide multipliers, dividers) may make Yices time out; the tool does not cut them.

## Supported input

A single module, single clock `CLK`, synchronous reset `RST_N`, state made of inlined registers and `FIFO2`
instances, as produced by `bsc -verilog`. Anything else (other sub-modules such as BRAMs or RegFiles, always-enabled
action methods, several clocks) is refused or unchecked.

Firing conditions that `bsc` inlines into rule effects instead of routing through `WILL_FIRE_RL_*` (typical for a rule
whose only condition is a bare FIFO guard) defeat the cut; check Q detects it and the tool exits with status 2.
Adding a non-trivial explicit condition to the rule usually makes `bsc` keep the signal.

## FAQ

**Does this replace simulation or verification of my design?**
No. It does not tell you whether your rules are *right*. It tells you whether the Verilog *is* your rules, as scheduled.

**Why check one cycle only?**
Because the promise `bsc` makes is about one cycle: the cycle behaves like a sequence of rules. One cycle from an
arbitrary state is a small, decidable problem, and it covers every cycle of every execution.

**Why not trust the compiler?**
You may. This tool is for when the compiler sits in your trusted base and you would rather check each output than
trust its implementation.

**Can I run it in CI?**
Yes. The [workflow of this repository](.github/workflows/ci.yml) installs `bsc` and the OSS CAD Suite on a GitHub
runner and runs the end-to-end suite.

## Tests

Pure-Python tests on Verilog and schedules recorded from `bsc` 2026.07.1 (`tests/fixtures/`) cover everything
before the solver: parsing, the next-state rewrite, the miter and the command line.

```sh
python -m unittest discover -s tests -v
```

The end-to-end suite compiles three small modules in `tests/bsv/` (conflicting rules and a method on shared
registers; a FIFO with producer, consumer and counter reset; a two-stage pipeline with implicit guards), checks that
they pass, that forcing the firing of each rule is refused, and that a module with an inlined firing condition is
rejected:

```sh
BSC_HOME=/path/to/bsc TOOLS=/path/to/oss-cad-suite bash tests/run.sh
```

`BSC_HOME` must contain `bin/bsc` and `lib/Verilog`. Continuous integration runs both suites, the end-to-end one
with the `bsc` 2026.07.1 release binaries and the OSS CAD Suite.

## Related work

No other tool validating `bsc`'s generated Verilog against its schedule is known to the authors. Related, different
approaches: Moore's translation of BSV to PVS (model level, PhD thesis, McMaster University, 2022), the Kôika
calculus with a verified compiler (a different language), and SPIN-based refinement checking of BSV specifications
(2008).

## See also

[nextpnr-ecp5-equiv](https://github.com/aizelin/nextpnr-ecp5-equiv) checks a later step of a hardware flow: the netlist
written by nextpnr-ecp5 against the one it was given.

## Contributing

Bug reports, test cases and patches are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately, as described in [SECURITY.md](SECURITY.md).

Ideas that follow from the limits above: designs with sub-modules, comparison of method return values,
a smaller cone of influence for arithmetic-heavy modules, and more recorded `bsc` fixtures.

## Citation

If you use this tool in academic work, please cite it with the metadata in [CITATION.cff](CITATION.cff).

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE).
