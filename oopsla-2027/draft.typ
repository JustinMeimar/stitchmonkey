
= Introduction 

JIT compilers seek to maximize code-quality while minimizing compilation
time. JIT tiering has pushed optimizing Baseline compilers to occupy a
pareto frontier between expensive top-tiers and generic interpreters.
Baseline compilation techniques are heavily constrained in their compile
time, often confiend to small set of linear passes over the intermediate
representation.

In this work we present StitchMonkey, a Baseline compiler which aggresively
combines, optimizes and inlines specialized JavaScript operator
implementations within a Basic block, depending on whether the function has
behaved monomorphically until that point. The architecture composes with
adjacent tiers: providing IC profiles to the optimizing compiler above, and
maintaining a trivially repairable stack representation when bailing out to
the interpreter below. StitchMonkey exploits the monomrphic tendency of
real-world JavaScript, while directing polymorphic functions to slower but
more flexible Baseline compilation.

StitchMonkey works on the granuality of a basic block, with information from
predeecssors propogating to it's input from a single forward pass. The thin
set anlyses will identify a region of monomorphic Inline Cache sites, inline
and optimize their combined representation. This includes, promoting stack
values into registers, eliding redundant loads, skipping boxing routines
for objects of known shapes, elide guards when safe, and eliminate the
dipsatch overhead between IC stubs.

These seemingly involved compilation phases are made tractable through a
copy-and-patch style database of combined-stub tempaltes. A high
intra-workload recurrence of mega-stubs allows the cheap, pre-optimized stub
template to be linked into a Baseline function in over 96% of cases across
web-benchmarks. A similarly strong recurrence holds across unrelated
workloads as well. We provide 15kb of common mega-stubs into Spidermonkeys
AOT execution mode and bolster perforamnce by 14%. 

= Evaluation

- Code quality: is the generated code faster?

- Compilation time: how much is copy and patch saving? Decomposition of
  the phases of compilation. e.g linking irreducible.

- Great opportunity for in-depth hardware performance ablation. We know we
  are putting more pressure on the iCache, iTLB, code-size in general, for
  e.g. Interestingly code size does not singularly predict poor cache perf.
  It matters whether the generated code is hot, and what it pushes out of
  the iCache, and whether pushing that stuff out is worthwhile.

- Comparison to other JavaScript baseline compilers. Compiarsons in general
  will be hard. Very sensitive to what work was done before, what point we
  start measuring the work, etc.

= Ideas

- Opportunity for "Optimized builtins". All the strictly monomorphic sites
  should be captured.



- I think code-placement and code-layout of JIT code is somewhat under
  studied perhaps? 

== Related Works

- SparkPlug [1]: Non-optimizing, super fast Baseline compiler. Sinlge pass
  over the bytecode. No IR. No assembler, just compile directly to machine
  code. Similar to StitchMonkey and Baseline, use the same Stack layout as
  blinterp. Makes deoptimization easy. Purported benefits are integrating
  with debugging, profiling, stack walking, OSR. 




[1] https://v8.dev/blog/sparkplug

