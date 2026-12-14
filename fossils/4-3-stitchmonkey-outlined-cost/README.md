# 4-3 StitchMonkey outlined cost

What outlined monomorphic Baseline code costs and saves on Speedometer 3:
the score, and where the main thread's cycles and L1i misses go in JIT code,
with region programs split by how many ICs they take in, so that the cost of
a region call can be set against the IC chain calls it replaces (IC runs per
region size are in 4-2).

## Variants

All run the release browser headless without the content sandbox:

- `default`, `stitchmonkey`: plain launches, for scores. `stitchmonkey` has
  the options of `common/variant.py`.
- `default-perf`, `stitchmonkey-perf`: the same under `perf record`, with
  `JS_MONO_STATS` and `JS_MONO_CODEMAP`. Their scores are not comparable with
  the plain launches'.

## Running

```sh
just build build-browser-release
direnv exec ~/spidermonkey fossil bury 4-3-stitchmonkey-outlined-cost --project stitchmonkey \
  --variant default,stitchmonkey,default-perf,stitchmonkey-perf
```

## Analyses

- `speedometer3`: score, total and per-workload totals of plain launches.
- `cost`: for perf launches, main-thread cycles, instructions and L1i
  misses by code range (see the docstring), of region programs by their
  number of ICs, and the code bytes compiled per kind of range. About 10 s
  per launch.
