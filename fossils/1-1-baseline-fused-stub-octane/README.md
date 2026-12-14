# Monomorphic Baseline with fused stubs on Octane

Whether Baseline code that emits each IC op's single stub inline when the stub
makes no calls, calls a copy of it otherwise, and continues in the Baseline
Interpreter when one fails, beats Baseline code with IC chains, on all Octane
benchmarks on the release shell (`mono-baseline`), with Ion on and off (off,
Baseline code carries the whole run) and JIT hints on and off.
`1-2-baseline-fused-stub-speedometer3` and `1-3-baseline-fused-stub-js3` run
the same variants in the browser.

## Variants

All variants run each benchmark's `run-NAME.js` in its own shell process,
one Octane run per observation. A variant is named after its engine, then
what it turns off:

- `default`: the shell as configured, IC chains.
- `stitchmonkey`: as `default`, with `--baseline-mono`. Scripts
  whose IC ops each have at most one stub when Baseline compiles them get
  monomorphic code; the first failure sends the script back to the Baseline
  Interpreter until it is compiled with IC chains.
- `-no-ion`: with `--no-ion`.
- `-no-hints`: with `--disable-jithints`.
- `stitchmonkey-outlined-no-ion-no-hints`: as `stitchmonkey-no-ion-no-hints`,
  with `--baseline-mono-outlined`, so each region of monomorphic code calls
  one shared program instead of emitting its stubs inline.
- `superstubs-no-ion`: as `default-no-ion`, with `--super-stubs`, so
  Baseline code calls one SuperStub for a region of ops with several ICs
  (the `justin/stitchmonkey-superstubs` branch). Compare it with
  `default-no-ion` of the same build.

The variants are the eight combinations: `default`, `default-no-ion`,
`default-no-hints`, `default-no-ion-no-hints`, and the same four for
`stitchmonkey`, plus `stitchmonkey-outlined-no-ion-no-hints` and
`superstubs-no-ion`.

## Running

```sh
just build build-shell-release
fossil bury 1-1-baseline-fused-stub-octane --project stitchmonkey --variant default,default-no-ion,default-no-hints,default-no-ion-no-hints,stitchmonkey,stitchmonkey-no-ion,stitchmonkey-no-hints,stitchmonkey-no-ion-no-hints
```

`analyze.py` reports the score (the geometric mean of the benchmark scores)
and each benchmark's score.
