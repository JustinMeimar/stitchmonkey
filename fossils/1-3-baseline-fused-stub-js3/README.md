# Monomorphic Baseline with fused stubs on JetStream 3

Whether Baseline code that emits each IC op's single stub inline when the stub
makes no calls, calls a copy of it otherwise, and continues in the Baseline
Interpreter when one fails, beats Baseline code with IC chains, in JetStream 3 on
the release browser (`mono-baseline`), with Ion on and off (off, Baseline
code carries the whole run) and JIT hints on and off.
`1-1-baseline-fused-stub-octane` runs the same variants on Octane in the
shell.

## Variants

All variants run headless, one launch per observation. A variant is named
after its engine, then what it turns off:

- `default`: the browser as configured, IC chains.
- `stitchmonkey`: as `default`, with the options in `STITCHMONKEY` in
  `common/variant.py`: `JIT_OPTION_baselineMono=true`, so scripts whose IC
  ops each have at most one stub when Baseline compiles them get monomorphic
  code, and the first failure sends the script back to the Baseline
  Interpreter until it is compiled with IC chains;
  `JIT_OPTION_baselineMonoCapScriptLength=true`, so scripts with more than
  2048 bytes of bytecode get IC chains;
  `JIT_OPTION_baselineMonoMinIonThreshold=500`, so scripts that Ion would
  compile at 500 warm-ups or later keep their monomorphic hints; and
  `JIT_OPTION_baselineMonoMaxHintThreshold=59`, so only scripts whose last
  monomorphic IC attaches before 60 warm-ups get monomorphic hints. The
  options change as they pay off.
- `-no-ion`: with `javascript.options.ion` set to false.
- `-no-hints`: with `javascript.options.jithints` set to false.

The variants are the eight combinations: `default`, `default-no-ion`,
`default-no-hints`, `default-no-ion-no-hints`, and the same four for
`stitchmonkey`.

## Running

```sh
just build build-browser-release
for v in default default-no-ion default-no-hints default-no-ion-no-hints stitchmonkey stitchmonkey-no-ion stitchmonkey-no-hints stitchmonkey-no-ion-no-hints; do
  fossil bury 1-3-baseline-fused-stub-js3 --project stitchmonkey --variant $v
done
```

`analyze.py` reports the score (the geometric mean of the benchmark scores)
and each benchmark's score. Raptor clones JetStream at the revision pinned in
`testing/raptor/raptor/tests/benchmarks/jetstream3-desktop.toml` on first use.
