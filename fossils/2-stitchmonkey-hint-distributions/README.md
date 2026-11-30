# Warm-up distributions for monomorphic hints

Whether some range of warm-up counts, or another criterion, picks out the
scripts whose monomorphic hint pays for its wait in the Baseline
Interpreter. The engine now gives a monomorphic hint only to scripts whose
monomorphic code reached Ion; a hinted script then waits in the Baseline
Interpreter until its ICs are warm, every Speedometer 3 iteration, while a
script with an eager Baseline hint runs Baseline code right away.

The launches are the browser as configured (Ion and JIT hints on), as in
the `default` and `stitchmonkey` variants of
`1-2-baseline-fused-stub-speedometer3`, instrumented, so their scores are
not comparable with 1-2's.

The instrumentation is in the engine behind environment variables (see
`js/src/jit/MonoStats.h`). Besides the events 1-4 reads, this fossil reads:

- `jitscript`, `release`: a JitScript was created, with the threshold of its
  script's monomorphic hint or -1, or released, with its warm-up count.
- `ion`: Ion code was linked, with the warm-up count and whether the script
  ran monomorphic code.
- `hint`, `hintsclear`: monomorphic hints set, removed or cleared.

## Variants

Both run headless without the content sandbox, with `JS_MONO_STATS` and
`JS_MONO_COUNTS`:

- `default-counted`: the browser as configured, IC chains.
- `stitchmonkey-counted`: as `default-counted`, with
  `JIT_OPTION_baselineMono=true`.

## Running

```sh
just build build-browser-release
direnv exec ~/spidermonkey fossil bury 2-stitchmonkey-hint-distributions --project stitchmonkey \
  --variant default-counted,stitchmonkey-counted
```

## Analyses

- `distributions`: JitScript lifetimes in bins of 100 up to 3000, those
  that never linked Ion code by the warm-up count their script reached, and
  those that did by the warm-up count when they first linked it: how many had a hint, compiled Baseline
  and monomorphic code and linked Ion code, the warm-ups spent before
  Baseline code, and the entries and IC runs of their Baseline code, split
  into monomorphic and not. See the docstring.
- `exits`: monomorphic compiles by properties of their script seen at
  compile time (bytecode size, IC ops by how they were emitted, loops,
  warm-up count, attaches, time since the last attach, recompiles, off
  thread, workload), binned by deciles of the compiles, with how many
  exited and were discarded. It reads only events older fossils already
  have, so it also runs on 1-4's counted records. See the docstring.

Warm-up counts count calls and loop iterations, and stop growing in Ion
code. The counters count runs of Baseline code only.
