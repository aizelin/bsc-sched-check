# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- README restructured: motivation ("Why does this exist?"), two diagrams of the check, a worked example, assertion and exit-status tables, FAQ.

## [0.1.0] - 2026-12-10

First public release.

### Added

- One-cycle check, with SymbiYosys and Yices, that the Verilog produced by `bsc -verilog -keep-fires` matches the logical execution order printed by `bsc -show-schedule`: guards (A), atomicity and conflicts (B), and a pre-flight self-check (Q).
- `--run`, `--tools DIR`, `--list-parts`, `--only ID` and `--mutate-fire R` (forced-firing mutant that the check must refuse).
- Exit status 0 (all assertions hold), 1 (an assertion fails, with a VCD counterexample) or 2 (unsupported input or tool error).
- Test suite on three Bluespec modules (`tests/run.sh`) and pure-Python tests on recorded `bsc` output.
- Packaging (`pyproject.toml`, `bsc-sched-check` console command, `--version`), continuous integration, contribution guide,
  code of conduct, security policy and citation metadata.

[Unreleased]: https://github.com/aizelin/bsc-sched-check/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/aizelin/bsc-sched-check/releases/tag/v0.1.0
