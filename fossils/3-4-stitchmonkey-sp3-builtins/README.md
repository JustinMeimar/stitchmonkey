# ICScripts of self-hosted builtins on Speedometer 3

Builtins are called from many sites, so their own ICScripts see the types
of all their callers. Trial inlining gives a call site a private ICScript of
its callee, unless the callee runs monomorphic code or looks monomorphic
already, when it inlines the callee with its own ICScript. This fossil counts
how much of Speedometer 3's Baseline code cycles are self-hosted, how many
private ICScripts and distinct callers self-hosted callees get against other
callees, and which ICs are monomorphic in their own ICScripts, in the private
ones, or only in the private ones.

The launches are the release browser as configured, as in 3-1, under
`perf record` with `JS_MONO_STATS` and `JS_MONO_CODEMAP`, so their scores
are not comparable with 1-2's. They need the attach `ic`, `realm` and `sh`
fields and the `inline` events of `justin/stitchmonkey-builtins` (see
`js/src/jit/MonoStats.h`). 3-3 counts the same on Octane in the shell.

## Variants

All run headless without the content sandbox:

- `default-perf`: IC chains.
- `stitchmonkey-perf`: with the options of `common/variant.py`.

## Running

```sh
just build browser-release
direnv exec ~/spidermonkey fossil bury 3-4-stitchmonkey-sp3-builtins --project stitchmonkey \
  --variant default-perf,stitchmonkey-perf
```

## Analyses

- `builtins`: main thread cycles by code range, Baseline code cycles of
  self-hosted scripts and of others, and trial inlining's ICScripts by
  callee. See `common/icscripts.py`. IC stub and Baseline Interpreter
  cycles can't be split by script, and how often each ICScript runs is not
  counted.
