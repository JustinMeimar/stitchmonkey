# Monomorphic Baseline with fused stubs on Octane

Whether Baseline code that emits each IC op's single stub inline when the stub
makes no calls, calls a copy of it otherwise, and continues in the Baseline
Interpreter when one fails, beats Baseline code with IC chains, on all Octane
benchmarks on the release shell (`mono-baseline`), with Ion off so that
Baseline code carries the whole run, and with JIT hints on and off.
`1-2-baseline-fused-stub-speedometer3` and `1-3-baseline-fused-stub-js3` run
the same variants in the browser.

## Variants

All variants pass `--no-ion` and run each benchmark's `run-NAME.js` in its
own shell process, one Octane run per observation.

- `default`: Baseline Interpreter and Baseline Compiler, IC chains.
- `monomorphic-fused-stubs`: as `default`, with `--baseline-mono`. Scripts
  whose IC ops each have at most one stub when Baseline compiles them get
  monomorphic code; the first failure sends the script back to the Baseline
  Interpreter until it is compiled with IC chains.
- `default-no-hints`: as `default`, with `--disable-jithints`.
- `monomorphic-fused-stubs-no-hints`: as `monomorphic-fused-stubs`, with
  `--disable-jithints`. With hints on, the eager Baseline hint compiles
  scripts before the Baseline Interpreter has attached stubs, which leaves
  them without monomorphic code, and the megamorphic hint makes ICs
  polymorphic early.

## Running

```sh
just build build-shell-release
fossil bury 1-1-baseline-fused-stub-octane --project stitchmonkey --variant default,monomorphic-fused-stubs,default-no-hints,monomorphic-fused-stubs-no-hints
```

`analyze.py` reports the score (the geometric mean of the benchmark scores)
and each benchmark's score.
