# Anatomy of monomorphic Baseline with fused stubs on Speedometer 3

Where Speedometer 3 spends its time and its IC runs under Baseline code with
and without monomorphic code that fuses stubs making no calls inline
(`mono-baseline`), on the release browser as configured and with Ion off and
JIT hints off, as in the `default`, `stitchmonkey` and `-no-ion-no-hints`
variants of `1-2-baseline-fused-stub-speedometer3`. The launches are
instrumented, so their scores are not comparable with 1-2's.

The instrumentation is in the engine behind environment variables (see
`js/src/jit/MonoStats.h`); each process writes its own files to the launch's
`stats` directory:

- `JS_MONO_STATS`: `mono-PID.events`, a JSON line per Baseline compile (why
  the script was or wasn't compiled monomorphic, its bytecode, code bytes
  and, per IC op, its IC state, how its IC was emitted, why its stub wasn't
  inline, and its stub's CacheIR), monomorphic exit, discard, invalidation,
  destroyed Baseline code and IC attach.
- `JS_MONO_COUNTS`: `mono-PID.counters`, Baseline code counting its entries
  and the runs of each IC op. This adds an increment per IC op.
- `JS_MONO_CODEMAP`: `codemap-PID.txt`, the JIT code ranges: Baseline and
  monomorphic code with their inline stubs, copy calls, IC chain calls and
  out-of-line exits, IC stub code, the Baseline Interpreter and trampolines.

## Variants

All variants run headless without the content sandbox (so that content
processes can write their files), and write `JS_MONO_STATS` and
`JS_MONO_CODEMAP`. A variant is named after its engine, then what it turns
off, then its instrumentation:

- `default`: the browser as configured, IC chains.
- `stitchmonkey`: as `default`, with the options of 1-2's `stitchmonkey`.
- `superstubs`: as `default`, with SuperStubs (`JIT_OPTION_superStubs`), on
  the SuperStubs branch, which writes no `JS_MONO_COUNTS` counters, so only
  with `-no-ion-perf`.
- `superstubs-cache`: as `superstubs`, with the Baseline cache
  (`JIT_OPTION_useBaselineCache`), so scripts that JIT hints compile in later
  realms take the cached code of a warm compile with its SuperStub regions.
- `-no-ion`: with `javascript.options.ion` set to false.
- `-no-ion-no-hints`: with `javascript.options.ion` and
  `javascript.options.jithints` set to false.
- `-counted`: with `JS_MONO_COUNTS`.
- `-perf`: under `perf record -k mono` sampling user-space cycles,
  instructions, L1i misses (`ic_tag_hit_miss.instruction_cache_miss`) and
  iTLB misses (`bp_l1_tlb_miss_l2_tlb_hit`, `bp_l1_tlb_miss_l2_tlb_miss.all`)
  at 999 Hz.

With Ion on, the code map has no Ion code ranges, so `perf` counts Ion code
with native code outside libxul.

## Running

```sh
just build build-browser-release
direnv exec ~/spidermonkey fossil bury 1-4-baseline-fused-stub-sp3-anatomy --project stitchmonkey \
  --variant default-counted,stitchmonkey-counted,default-perf,stitchmonkey-perf,default-no-ion-no-hints-counted,stitchmonkey-no-ion-no-hints-counted,default-no-ion-no-hints-perf,stitchmonkey-no-ion-no-hints-perf
```

On the SuperStubs branch:

```sh
direnv exec ~/spidermonkey fossil bury 1-4-baseline-fused-stub-sp3-anatomy --project stitchmonkey \
  --variant default-no-ion-perf,superstubs-no-ion-perf,superstubs-cache-no-ion-perf
```

The nix `perf` wrapper puts its own Python first on `PATH`, so `record.py`
runs mach under perf with the caller's `PATH`; under that Python, mach would
rebuild its virtualenvs on a Python raptor refuses.

## Analyses

Browsertime runs a CPU benchmark loop of 1e8 iterations in the page while it
loads, as a script named after the page with `?raptor`. The analyses leave
its compiles out, and `perf` counts its samples apart as `harness`.

- `speedometer3`: the score, total and per-workload totals.
- `lifecycle`: compiles by why they were or weren't monomorphic, IC ops by
  how their IC was emitted, why stubs weren't inline, which IC ops of
  monomorphic scripts broke monomorphism, exits by op, whether the stub
  attached after an exit has the same CacheIR as the exited stub, and in
  counted launches the entries and IC runs of Baseline code by how each IC
  was emitted and the scripts with the most IC runs.
- `codesize`: Baseline code bytes compiled and alive at the end, split into
  inline stubs (with the 5-byte nop each starts with), out-of-line exits,
  stub copy calls, IC chain calls and other code, and IC stub code bytes.
- `guards`: in counted launches, the CacheIR guards that single-stub IC ops
  ran and how many a block-local compiler could leave out because the same
  type guard, or the same object guard with nothing in between that could
  call or change shapes, already ran on the same value, or because the IC
  that produced the value returns the guarded type. See the docstring.
- `elision`: in counted launches, the CacheIR guards and GetProps of
  single-stub IC ops that a compiler keeping facts on values, as Maglev does,
  could leave out, at cumulative tiers: within blocks, along forward edges,
  into loops whose bodies can't undo them, with redundant GetProps left out,
  and with shape facts surviving writes as for stable maps. Removed type
  guards are split by where the type came from: an earlier guard, the IC or
  op that produced the value, or a phi. See the docstring.
- `anatomy`: the launch in the shape `common/anatomy.py` describes, shared
  across benchmarks and shown on the StitchMonkey dashboard: compiles, code
  bytes, compile time, monomorphic exits and perf counts by code range, in
  total and per workload. A workload counts from the first IC attach or
  Baseline compile in its scripts (see `common/workloads.py`) until the next
  workload's.
- `perf`: in perf launches, cycles, instructions, L1i misses and iTLB misses
  of the benchmark's content process main thread by code range, and its
  hottest libxul symbols.

The counters count runs of Baseline code only; IC ops that run in the
Baseline Interpreter are not counted, and their time shows as `blinterp`
and `ic-stubs` in `perf`.
