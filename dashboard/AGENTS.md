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
instrumented runs of its anatomy fossil (Octane 1-5, Speedometer 3 1-4). The
page shows whichever parts a version has; instrumented runs never supply
scores. Analysis outputs are cached in `~/.cache/stitchmonkey-dashboard`.

The page is compiled from the fossil records, so adding a result is only
burying the fossil runs (each runner records the Firefox commit and branch).
In this directory:

- `just serve`: serve the page on localhost; it re-syncs when records, fossil
  scripts or the page's sources change, and an open page reloads itself.
- `just sync`: read the records into `~/.cache/stitchmonkey-dashboard/data.json`.
- `just export`: sync and write the standalone `index.html`.

Every version with runs is shown, described by its commit's subject.
`versions.toml` only overrides: a description, or `hide = true`.
