# ICScripts of self-hosted builtins on Octane

Builtins are called from many sites, so their own ICScripts see the types
of all their callers. Trial inlining gives a call site a private ICScript of
its callee, unless the callee runs monomorphic code or looks monomorphic
already, when it inlines the callee with its own ICScript. This fossil counts
how much of Octane's Baseline code cycles are self-hosted, how many
private ICScripts and distinct callers self-hosted callees get against other
callees, and which ICs are monomorphic in their own ICScripts, in the private
ones, or only in the private ones.

Each launch runs every Octane benchmark in its own process of the release
shell, as configured, under `perf record` with `JS_MONO_STATS` and
`JS_MONO_CODEMAP`, so its scores are not comparable with 1-1's. It needs the
attach `ic`, `realm` and `sh` fields and the `inline` events of
`justin/stitchmonkey-builtins` (see `js/src/jit/MonoStats.h`).

## Variants

- `default-perf`: IC chains.
- `stitchmonkey-perf`: with the options of `common/variant.py`, as
  `JIT_OPTION_` environment variables.

## Running

```sh
just build shell-release
direnv exec ~/spidermonkey fossil bury 3-3-stitchmonkey-octane-builtins --project stitchmonkey \
  --variant default-perf,stitchmonkey-perf
```

## Analyses

- `builtins`: main thread cycles by code range, Baseline code cycles of
  self-hosted scripts and of others, and trial inlining's ICScripts by
  callee. See `common/icscripts.py`. IC stub and Baseline Interpreter
  cycles can't be split by script, and how often each ICScript runs is not
  counted.
