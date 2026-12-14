# Monomorphic Baseline with fused stubs on Speedometer 3

Whether Baseline code that emits each IC op's single stub inline when the stub
makes no calls, calls a copy of it otherwise, and continues in the Baseline
Interpreter when one fails, beats Baseline code with IC chains, in Speedometer 3 on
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
- `default-cache-no-ion`: as `default-no-ion`, with the Baseline cache
  (`JIT_OPTION_useBaselineCache=true`), which isolates its part in
  `superstubs-no-ion`.
- `superstubs-no-ion`: as `default-no-ion`, with
  `JIT_OPTION_superStubs=true`, so Baseline code calls one SuperStub for a
  region of ops with several ICs (the `justin/stitchmonkey-superstubs`
  branch), and `JIT_OPTION_useBaselineCache=true`, so scripts that JIT hints
  compile in later realms take a warm compile's code with its regions.
  Records before 2026-12-13 ran without the cache. Compare it with
  `default-no-ion` on the same build.

The variants are the eight combinations: `default`, `default-no-ion`,
`default-no-hints`, `default-no-ion-no-hints`, and the same four for
`stitchmonkey`.

## Running

```sh
just build build-browser-release
for v in default default-no-ion default-no-hints default-no-ion-no-hints stitchmonkey stitchmonkey-no-ion stitchmonkey-no-hints stitchmonkey-no-ion-no-hints; do
  fossil bury 1-2-baseline-fused-stub-speedometer3 --project stitchmonkey --variant $v
done
```

`analyze.py` reports the score, the total and each workload's total.
