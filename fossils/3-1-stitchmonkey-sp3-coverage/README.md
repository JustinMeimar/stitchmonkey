# Coverage of monomorphic Baseline code on Speedometer 3

How much of Speedometer 3's Baseline execution runs monomorphic code with
fused stubs, which scripts reach it and by which path, and what the scripts
left on IC chains look like: whether their ICs were monomorphic while they
ran, and whether their stubs repeat those of the previous instance of the
same script, as a compile that inlines stubs predicted from earlier instances
would need.

The launches are the release browser as configured (Ion and JIT hints on)
or with both off, as in the `default`, `stitchmonkey` and `-no-ion-no-hints` variants of
`1-2-baseline-fused-stub-speedometer3`, under `perf record` with
`JS_MONO_STATS` and `JS_MONO_CODEMAP` (see `js/src/jit/MonoStats.h`), so
their scores are not comparable with 1-2's.

## Variants

All run headless without the content sandbox:

- `default-perf`: IC chains.
- `stitchmonkey-perf`: with the options of `common/variant.py`.
- `stitchmonkey-recompile-perf`: as `stitchmonkey-perf`, with
  `baselineMonoRecompile`, so scripts without monomorphic hints that compiled
  with IC chains recompile monomorphic too.
- `stitchmonkey-untrimmed-perf`: as `stitchmonkey-perf`, with hints kept for
  any number of monomorphic ICs (`baselineMonoMinHintICs=1`), kept when Ion
  compiles (`baselineMonoMinIonThreshold=0`), and long scripts not left out.
- `default-no-ion-no-hints-perf`, `stitchmonkey-no-ion-no-hints-perf`: as
  `default-perf` and `stitchmonkey-perf` with `javascript.options.ion` and
  `javascript.options.jithints` set to false.

## Running

```sh
just build build-browser-release
direnv exec ~/spidermonkey fossil bury 3-1-stitchmonkey-sp3-coverage --project stitchmonkey \
  --variant default-perf,stitchmonkey-perf,stitchmonkey-recompile-perf,stitchmonkey-untrimmed-perf,default-no-ion-no-hints-perf,stitchmonkey-no-ion-no-hints-perf
```

## Analyses

- `coverage`: main thread cycles by code range, and Baseline code cycles by
  compile path, IC state at the sample and stub prediction from the previous
  instance. See the docstring. About 15 s per launch.
