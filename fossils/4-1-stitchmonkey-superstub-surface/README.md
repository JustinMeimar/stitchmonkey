# 4-1 StitchMonkey SuperStub surface

How Baseline IC runs spread over SuperStubs: over the static patterns of the
regions they run in, and within each pattern over the stub variants its
instances have. Ordering patterns by IC runs on one axis and the variants of
each pattern by IC runs on the other gives the surface. The fossil asks how
fast it falls along both axes, how it changes with what a region may take
in (ops between ICs, polymorphic ICs, chains of blocks), and how much of it
one workload shares with others.

A region is a run of ops of one Baseline compile that one SuperStub would
do. Its pattern is its op sequence: the JSOp of each IC op, and the other
ops with their local and argument indices renumbered by first use and their
constants by kind only, as a region program reads those from stub data. Its
variant is the CacheIR of the stubs of its ICs. A SuperStub is a region of
two or more ICs with one pattern and one variant: fusing N ICs elides N - 1
IC dispatches. Regions of one IC elide none and are counted apart. Unlike the
programs the engine caches today, patterns don't depend on frame slot
indices or known types (that difference is 4-2's question).

The surface is engine independent: the analysis rebuilds regions from the
bytecode, the stubs attached to each IC and the IC run counters, whichever
way the engine compiled the script. The engine only decides which stubs
region programs can take in (see the docstring of `surface.py`).

`record.py` runs one benchmark once with monomorphic Baseline code as
configured (`common/variant.py`), with `JS_MONO_STATS` and `JS_MONO_COUNTS`.
The launches are instrumented, so they have no scores.

## Variants

`BENCHMARK-stitchmonkey-counted` for BENCHMARK `sp3`, `js3` (release
browser, headless, without the content sandbox) and `octane` (release shell,
each benchmark in its own process).

## Running

```sh
just build build-shell-release
just build build-browser-release
direnv exec ~/spidermonkey fossil bury 4-1-stitchmonkey-superstub-surface --project stitchmonkey \
  --variant sp3-stitchmonkey-counted,js3-stitchmonkey-counted,octane-stitchmonkey-counted
```

## Analyses

- `surface`: per region definition (`engine`, `cheap-ops`, `cheap-ops-poly`,
  `block`, `trace`, see the docstring):
  - `counts`: SuperStub sites (regions of two or more ICs), IC runs in them,
    IC dispatches elided (N - 1 per run of a SuperStub of N ICs), patterns,
    SuperStubs, and apart, regions of one IC and their IC runs.
  - `ic-runs-by-region-ics`: SuperStub IC runs by the number of ICs.
  - `top-patterns-ic-runs`, `top-superstubs-ic-runs`: IC runs in the top 1,
    10, 100, 1000 and 10000 patterns and SuperStubs.
  - `ic-runs-by-variants-per-pattern`: IC runs of patterns by how many
    variants they have, binned from each key up to the next.
  - `top-variant-ic-runs`: IC runs in the most run variant of each pattern.
  - `workloads`: per workload (Speedometer 3 workload or Octane benchmark),
    its region IC runs and those on patterns and SuperStubs that another
    workload of the launch has too.
  - `surface`: the top 100 patterns with their top 20 variants, each with IC
    runs, sites (region instances) and the last CacheOp of each stub.
  - `superstub-ic-runs`: IC runs by SuperStub hash, for comparing launches.

  Also, over all compiles, `counts` has IC runs by the class of their IC's
  stubs. About 30 s per Speedometer 3 launch.
- `blocks`: what `block` SuperStubs hold between their fused ICs and how many
  calls out they would make, the IC dispatches they elide beyond `cheap-ops`
  by what they bridge, and for `engine`, `cheap-ops-poly` and `block` how
  many distinct source sites and workloads share each SuperStub and how much
  K variants per pattern cover (see the docstring). About 50 s per
  Speedometer 3 launch.
- `inside`: for `cheap-ops` SuperStubs, where their ICs' stack inputs come
  from (an earlier IC, a frame read or constant inside, the stack at entry),
  whether their ICs' results are used after them, and the guard runs of their
  stubs that facts established inside the same SuperStub leave out (1-7's
  model at SuperStub scope). Also the code that runs the IC runs of all
  `cheap-ops` regions, today's stubs against SuperStubs, as code objects and
  modelled bytes per share of IC runs, in the busiest process and per
  workload, and how many SuperStub instances an earlier compile of their
  process already had (see the docstring). About 60 s per Speedometer 3
  launch.
