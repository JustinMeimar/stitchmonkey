# 3-2 StitchMonkey Sp3 SuperStubs

How much Baseline code SuperStubs could cover if they were compiled once per
key and shared by every site with that key, with their stub fields read from
per-site data (option 1: generic over the types and values of their inputs).

`record.py` runs Speedometer 3 once with monomorphic Baseline code (as
configured, or with untrimmed hints) and writes the `JS_MONO_STATS` events and
`JS_MONO_COUNTS` IC run counters of every process.

`regions.py` reads one observation and, per region definition (`engine`,
`wider-ics`, `wider-ics-branch`, and the basic block definitions `block` and
`block-cut-at-ics`), outputs:

- `ic-runs-by-region-ics`: IC runs by the number of ICs in their region.
- `fused.keys`, `fused.instances-hit-miss`: distinct keys of regions with two
  or more ICs, and region instances (and their IC runs) whose key an earlier
  compile in the process already had.
- `fused.cacheop-runs`: CacheIR op runs in regions with two or more ICs, the
  repeated guards among them, guards on a value an earlier IC produced, and
  IC operands an earlier IC produced.
- `fused.top-keys`: IC runs covered by the top 10, 100 and 1000 keys.
- `fused.keys-by-max-ics`: distinct keys when regions are cut into pieces of
  at most N ICs.
- `fused.previous-instance`: region instances whose key the previous compile
  of the script had at the same pc.
- `fused.redundant-cacheops`, `fused.cacheop-runs`: CacheIR ops a later IC
  repeats on the same value, statically and weighted by runs.
- `fused.live-in`, `fused.live-out`: values entering and leaving regions.
- `fused.inline-bytes`, `fused.distinct-key-bytes`: inline code of fused
  regions summed over instances, and one copy per key.

It also reads the 1-4 counted records and the 3-1 perf records (with perf,
regions also get cycles and L1i misses).
