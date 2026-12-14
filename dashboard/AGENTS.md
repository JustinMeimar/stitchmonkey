# dashboard/

A local result page, opened from disk in a browser. Never publish it to claude.ai.

- The page is one standalone `index.html` with all data inlined. It must not
  depend on other local files at view time.
- The page is generated (and not checked in), so never edit `index.html` by
  hand. Change `template.html` or `build.py` and rebuild.
- Do not add text dumps or side files here. New results go into the page.

StitchMonkey (monomorphic fused-stub Baseline) against IC chains: Octane (fossil 1-1),
JetStream 3 (1-3) and Speedometer 3 (1-2). The fossils are in the `stitchmonkey`
fossil project, `../fossils`.

A version (build commit) has up to two parts, each from its own fossil:
scores from the plain runs of the suite's fossil, and a profile (code bytes,
compile time, compiles and perf counts by code range, for the whole run or a
selected workload, in the shape `fossils/common/anatomy.py` describes) from the
instrumented perf runs of its anatomy fossil (Octane 1-5, Speedometer 3 1-4,
JetStream 3 1-6). The page shows whichever parts a version has; instrumented
runs never supply scores. Analysis outputs are cached in
`~/.cache/stitchmonkey-dashboard`, keyed by the analysis script, the common
modules it imports and the observation, so editing a module only re-analyzes
what imports it. A cold sync prints a line per analysis it runs.

The six fossils are fixed in `SUITES` in `build.py`; everything else is read
from their records. A record's variant is the name it was buried under, less
its instrumentation mode, so a new variant (an experiment like
`stitchmonkey-outlined-no-ion-no-hints`) needs no dashboard change. The page
picks any two variants as A and B, and lists the builds that ran both; what
the flags in a record's output say it ran with (`fossils/common/variant.py`)
is shown in its tooltip. `build.py`'s docstring describes its three stages:
index, analyze, assemble.

The page is compiled from the fossil records, so adding a result is only
burying the fossil runs (each runner records the Firefox commit and branch).
In this directory:

- `just serve`: serve the page on localhost; it re-syncs when records, fossil
  scripts or the page's sources change, and an open page reloads itself.
- `just sync`: read the records into `~/.cache/stitchmonkey-dashboard/data.json`.
- `just export`: sync and write the standalone `index.html`.
- `just pull`: copy buildmonkey's new records here, and its analyses of them
  into the cache.

A version is a build commit on one machine (`MACHINES` in `build.py`, told
apart by the checkout path in each record's command), so the same commit run
on framework-zen and on buildmonkey is two versions. A record is analyzed
only on the machine that took it, since its raw logs and perf data stay
there; `just pull` runs the sync on buildmonkey and copies its cached
analyses back, which match here only when both checkouts have the same
fossil scripts. Records whose analyses aren't here are skipped with a note.

Every version with runs is shown, described by its commit's subject.
`versions.toml` only overrides: a description, or `hide = true`.
