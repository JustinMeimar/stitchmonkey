# Control and value flow of monomorphic Baseline code

Counted launches of Octane (release shell), Speedometer 3 and JetStream 3
(release browser) with monomorphic Baseline code that fuses stubs making no
calls inline, as configured and with Ion and JIT hints off. They size the
optimizations that would carry facts across basic blocks: guard elision along
edges and into loops, type checks hoisted to loop heads, locals kept in
registers through loops and values kept unboxed between inline stubs. The
launches are instrumented, so they have no scores.

The engine writes, per process, to the launch's `stats` directory (see
`js/src/jit/MonoStats.h`): `JS_MONO_STATS` compile events with each script's
bytecode, IC ops, stub CacheIR and the pc offsets of its basic blocks, and
`JS_MONO_COUNTS` counters of the entries of Baseline code, the runs of its IC
ops and the entries of its basic blocks. Block counts need the engine from
`Count the entries of basic blocks in the counters of Baseline code` on.

## Variants

`BENCHMARK-stitchmonkey-counted` runs the benchmark as configured, and
`BENCHMARK-stitchmonkey-no-ion-no-hints-counted` with Ion and JIT hints off,
for BENCHMARK `octane`, `sp3` or `js3`. Octane runs each benchmark in its own
shell process; the browser runs headless without the content sandbox, so
that content processes can write their files.

## Running

```sh
just build build-shell-release
just build build-browser-release
direnv exec ~/spidermonkey fossil bury 1-7-baseline-fused-stub-flow --project stitchmonkey \
  --variant octane-stitchmonkey-counted,octane-stitchmonkey-no-ion-no-hints-counted,sp3-stitchmonkey-counted,sp3-stitchmonkey-no-ion-no-hints-counted,js3-stitchmonkey-counted,js3-stitchmonkey-no-ion-no-hints-counted
```

## Analyses

The analyses read the launch through `common/flow.py`, which rebuilds each
compile's basic blocks, edges and the times each was taken, dominators,
loops with their iterations and entries, and which op produced each value on
the stack; new questions are new analyses over it. Counts are by label:
`mono` and `baseline` for compiles with and without monomorphic code, and
`WORKLOAD/mono` and `WORKLOAD/baseline` per Octane benchmark or Speedometer 3
workload (see `common/workloads.py`).

- `totals`: compiles, entries, runs by JSOp, IC runs by how each IC was
  emitted, and runs of inline stubs' CacheIR ops and guards by class.
  Comparing the two configurations shows what Ion leaves to Baseline code.
- `loops`: op runs by loop depth, a summary of loops (iterations, entries,
  OSR entries), and a row per loop that ran with its body's size, the
  locals and arguments it reads and sets and how often, and its IC and guard
  runs.
- `inputs`: where the stack inputs of single-stub IC ops come from: which op
  pushed them, which produced them and how its IC was emitted, the type its
  stub returns, and whether that was in the same block.
- `elision`: the guards a compiler keeping facts on values could leave out,
  at the cumulative tiers of `common/elision.py` (block, forward, loops,
  loads, stable-shapes), and at the hoist tier, loops plus type checks hoisted
  to loop heads, with guard runs and those left out by loop depth.
