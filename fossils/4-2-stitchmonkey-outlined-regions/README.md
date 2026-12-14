# 4-2 StitchMonkey outlined regions

Three questions about the regions of outlined monomorphic Baseline code
(`js/src/jit/MonoRegions.h`), from one counted launch:

- `keys`: how far region programs are shared. The engine caches a program
  per zone by its CacheIR, which names the frame slots it reads and the
  types the frame model knew. How many keys, sites per key and code bytes
  there would be with those left out of the key.
- `ends`: what ends regions, weighted by the IC runs on either side of the
  end, and where the IC runs of monomorphic compiles that no region takes in
  go.
- `lifecycle`: what happens to each planned region (linked when its code is
  created, linked after waiting in the Baseline Interpreter, failed), what
  first fails each failing script, and how many IC runs of the script's
  next compile were in its other regions, which failing the whole script
  took out of regions.

It needs an engine from `Log the CacheIR of region programs, the regions
each compile planned and what region fallbacks did` on (the `regions` field
of compile events, the `ops` field of region events and the `fallback`
event, see `js/src/jit/MonoStats.h`). `record.py` runs one benchmark once with
monomorphic Baseline code as configured (`common/variant.py`), with
`JS_MONO_STATS` and `JS_MONO_COUNTS`. The launches are instrumented, so they
have no scores.

## Variants

`BENCHMARK-stitchmonkey-counted` for BENCHMARK `sp3`, `js3` (release
browser, headless, without the content sandbox) and `octane` (release shell,
each benchmark in its own process).

## Running

```sh
just build build-shell-release
just build build-browser-release
direnv exec ~/spidermonkey fossil bury 4-2-stitchmonkey-outlined-regions --project stitchmonkey \
  --variant sp3-stitchmonkey-counted,js3-stitchmonkey-counted,octane-stitchmonkey-counted
```

## Analyses

See the docstrings for the definitions.

- `keys`: per key definition (`engine`, `no-types`, `slots`,
  `slots-no-types`), keys, sites, links and links on a key an earlier link
  in the process had, code bytes with one copy per key, and sites and IC
  runs by sites per key; against the code bytes of all Baseline compiles,
  of monomorphic ones and of region sites, and the links the engine
  compiled or found cached.
- `ends`: per end reason, regions, their IC runs and the runs of the IC
  they ended before; IC runs by ICs per region; IC runs outside regions in
  monomorphic compiles by how their IC was emitted.
- `lifecycle`: sites and their IC runs by first outcome; fallback results;
  links after the first; failed compiles by first cause, with the IC runs of
  the script's next compile in the failing region, in other regions and in
  no region.

Each takes seconds to a minute per Speedometer 3 launch.
