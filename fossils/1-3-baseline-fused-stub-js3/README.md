# Monomorphic Baseline with fused stubs on JetStream 3

Whether Baseline code that emits each IC op's single stub inline when the stub
makes no calls, calls a copy of it otherwise, and continues in the Baseline
Interpreter when one fails, beats Baseline code with IC chains, in JetStream 3 on
the release browser (`mono-baseline`), with Ion off so that Baseline code
carries the whole run, and with JIT hints on and off.
`1-1-baseline-fused-stub-octane` runs the same variants on Octane in the
shell.

## Variants

All variants set `javascript.options.ion` to false and run headless, one
launch per observation.

- `default`: Baseline Interpreter and Baseline Compiler, IC chains.
- `monomorphic-fused-stubs`: as `default`, with
  `JIT_OPTION_baselineMono=true`. Scripts whose IC ops each have at most one
  stub when Baseline compiles them get monomorphic code; the first failure
  sends the script back to the Baseline Interpreter until it is compiled
  with IC chains.
- `default-no-hints`: as `default`, with `javascript.options.jithints` set
  to false.
- `monomorphic-fused-stubs-no-hints`: as `monomorphic-fused-stubs`, with
  `javascript.options.jithints` set to false. With hints on, the eager
  Baseline hint compiles scripts before the Baseline Interpreter has attached
  stubs, which leaves them without monomorphic code, and the megamorphic hint
  makes ICs polymorphic early.

## Running

```sh
just build build-browser-release
for v in default monomorphic-fused-stubs default-no-hints monomorphic-fused-stubs-no-hints; do
  fossil bury 1-3-baseline-fused-stub-js3 --project stitchmonkey --variant $v
done
```

`analyze.py` reports the score (the geometric mean of the benchmark scores)
and each benchmark's score. Raptor clones JetStream at the revision pinned in
`testing/raptor/raptor/tests/benchmarks/jetstream3-desktop.toml` on first use.
