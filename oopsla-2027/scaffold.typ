
== StichMonkey: SuperStubs
Justin Meimar
Dec. 13th 2026

=== Motivation

- IC dispatch is myopic. Requires an indirect jump which is hard to predict.
- IC dispatches and returns from a sequence of monomorphic ics break what
  could otherwise be straightline code.
- Optimization opportunities within straightline code for: redundant guard
  elision, register allocation of unboxed values.

=== Example

In the code below, five JavaScript bytecodes rely on three Inline Caches
to specialize the polymorphic operators for property accees and addition.
In practice, such code is likely to be monomorphic.

- Even in a polymorphic case, sites are likely to be correlated. A myopic
  or local specialization can not correlate polymorphic stubs, even when
  a sequence of small traces fit the code.

  This is a poor explaination. A diagram shows some homologous structure to
  SSA. It sparsifies the graph. Suppose the three chains each have three
  stubs, corresponding two three distinct type profiles. In reality there
  are three traces. But nominally it looks as if 27 combinations of
  polymorphism can occur. The IC dispatch is structured around such
  genericity.

```
// a.x + b.y
GetLocal a
GetProp x    --- polymorphic
GetLocal b
GetProp y    --- polymorphic
Add          --- polymorphic

// We could also show a diagram with the IC chains.
```

=== Challenges

- The dichotomy of optimizing integer and floating point programs: the
  former has larger, shallow code. The latter uses smaller, dense/deep code
  which is backend bound. The entire working set fits in the instruction
  cache, but execution is bottle-necked by RAW dependencies, float point
  units, ILP, etc. The former is bottlenecked by _getting instructions 
  into the CPU_, predicting branch targets and directions, and feeding
  enough instructions to satiate the backends maximum ILP.

  - Contrast the IPC on Speedometer3 and Octane for different JIT
    mechanisms.
  
- Optimization strategies which work for one, may not work for the other. We
  pursued eager monomorphic inlining and saw improvements for numerical
  workloads. Baseline performance of Navier Stokes doubled while increasing
  Baseline compile time by 15% and code size by 72% [CITE from dashboard].
  
  These results did not generalize to Speedoemter3. Large increase to L1
  Instruction misses-per-kilo-instruction, iTLB misses (more pages mapped),
  Baseline code growth. The IPC between monomorphic inlined code of
  comprable length in Sp3 versus Octane had IPCs of [X] and [Y]
  respectively.

- Baseline code generators must be exceedingly cheap. Sparkplug [1] is
  probably the most aggresive non-optimizing Baseline compiler. It does a
  single pass walk over Ignition (interpreter) bytecode and emits machine
  code directly. It even elides using a MacroAssembler (that indirection
  which allows platform agnostic assembly to be emited, then lowered to
  a specific architecture), favoring to maintain upwards of 9 backends
  manually.

- Picking which points on the pareto frontier between compilation time and
  code-performance to implement a tier around is somewhat more of an art,
  than science. Some middle-tier JITs look more like optimizing JITs, like
  Maglev [2], some Baseline JITs do tentative amounts of analysis and
  optimziation, usually within a single forward pass over the bytecode.

- So the challenge remains: how to exploit the monomorphic, and correlated
  polymorphic tendencies of JavaScript in a Baseline tier, yielding
  performance on both integer and floating point workloads. Doing so
  necessitates careful attention to: (1) code size, (2) compilation time
  and (3) code quality. 

=== SuperStubs

Prior works have optimized around idioms in bytecode. 

1. Probestings SuperOperators in a classic ANSI C interpreter. Identify at
   compile time the most common sequences of bytecode. In order to eliminate
   dispatch overhead -- jumping between the op-codes in each -- the compiler
   synthesizes a new, compound _SuperBytecode_ that comprises several
   regualr op codes.

   Probesting describes this process as a code-size to performance trade
   off. The regular interpreter is compact, with a handler for each op-code,
   it constitutes the minimal code required to execute the full language.
   Synthesizing SuperOperators increases the code-size by adding new op-code
   handlers, but elides N-1 interpreter dispatches for a SuperOperator
   compounding N regular operators.

   In the limit, using Probestings interpreter to create a single
   SuperOperator of the entire program effectively performs the
   first-futamura-projection -- enitrely eliding the interpreters dispatch
   overhead at the cost of a larger binary footprint with considerable
   redundancy.

2. SuperStencils in the copy-and-patch paper. A larger number of stencils
   than for regular bytecodes, since the larger the idiom the more
   idiosyncractic, the less likely the recurence, more code. But there is
   some profitable head of the pareto distribution here.


SuperStub Definition: A SuperStub is compiled from a maximal range of
bytecode that includes a sequence of Inline Cache stubs, interleaved by
generic Baseline ops. 

- Kind of like a mini trace.
- Captures common idioms like `i++` and `a.x + b.y` into a single, straight
  line squence of type-specialized code.
- Optimizations: feeds unboxed values produced from one operation as
  arguments into consumer operations and elides redundant type guards.
- For a SuperStub of K IC Stubs, one indirect IC dispatch is used, and one
  return, saving K-1 of each.

- For bailout/ guard invalidations, SuperStubs are reflexive / composable.
  Failed guards which occur at a depth D in a SuperStub of size K, take a
  side exit and seek for a K-D length SuperStub to continue the straight
  line execution with the new types.

- SuperStubs are designed, like CacheIR stubs, to separate code from data.
  Rather than burning in constants, argument slot values, Shape pointers, or
  any other site-local data which specifies the IC operation, all such data
  instead _parameterizes_ a generic stub body. The stub body accesses it's
  data through numberd `StubSlots`.

  In practice, if stub-slot loads are reisde in L1, they are virtually free.
  Burning in data is reimposed in higher JIT tiers, since visibility of
  constants etc is pertinent for certian optimziations, like GVN, constant
  folding, CSE, etc. For the purposes of Baseline, however, seaprating code
  from data enables aggresive Code sharing.

  Stub sharing was shown in AmberMonkey [3] to make the full reclaimment of
  the run-time generated Baseline tier feasible under the AOT setting, with
  no prior on the guest workload running. SuperStubs, likewise, also aim to
  share aggresively. While at a higher granularity of computation than the
  myopic IC stubs, there exists a pareto-distribution from which the head
  forms a high-recurrence corpus of SuperStubs, and which costs relatively
  little code size.

==== Deoptimization Architecture

Efficient deoptimization in dynamic languages applies to the tail of
executions which violate their speculative assumptions. While JIT compilers
ensure such events are comparetively unlikely, their execution is
disprportionately expensive.

- Example (needs work): Supposing the variables for code size, compilation
  time, etc are fixed, and a deoptimization routine which runs 1000x slower,
  a specialized program form which is 10x faster than it's generic
  counter-part may only be profitable if the bailout rate is benath X.
  Basically, demonstrate that a low bail-out rate of even 1% may not be
  profitable if the exit machinery is of disproportionate cost.

> There must be some canonical term for this dillema of assymetric cost.

Into the weeds of SuperStub exit machinery:

- SuperStubFallbacks: do the FB sematnics of each constintuent IC. They have
  an irreduciable replay phase in the VM. This runs when all IC stubs in a
  chain miss. Since the IC stubs guard: "is this the case", when we get to
  the end, we still don't know _what the case is_. A trip through the VM is
  required to seed the synthesis of a new specialized stub, which is
  prepended to the list.


==== SuperStub Continuation Policy

A SuperStub is a sequence of fused IC stubs `S = (A, B, C, D)`. Generic
Baseline operaetions can intervene the four IC stubs, but are not
illustrated here. What happens when a guard fails in, say, inlined stub C?

- In a regular IC chain we jump through the stub data to `->next`, try
  the next IC. If we reach the FB, we try to attach a new stub. Failing
  in a SuperStub is more challenging. Suppose `C` fails.

  1. What if previous IC stubs have already writen? An exit to the start of a
    different SuperStub may incorrectly replay these non-pure operations.

  2. We may have a mix of live values living in registers, or boxed on the
     stack. An exit from this point may have to re-sync the stack if going
     back to the interpreter, which doesn't understand a CacheIR allocated
     register holds a value.

  3. Supposing we can recover from this one failure, what to do the next
     time? We should have some equivalent notion of a fallback stub so we
     can create new specialziations.

We make SuperStubs composable to handle the case of guard failures in what
we call continuations (name pending). A failed guard looks in a side IC
chain for another SuperStub, starting with `C'`. Suppose it finds `C', D'`.
Effectively it looks like a tree. The tree can grow quite large, since the
underlying code is likely shared.
 
- We descrbe two categories of polymorphism, _phasic_ and _interleaved_.
  We find that most of the polymorphism in Speedometer3 is phasic, by
  around a ratio of 10:1 [4]. This guides our policy towards evictino
  and replcament, rather than marking SuperStub IC sites as megamorphic
  and skipping future attachments.

== Miscelaneous

1. Integrating with trail inlining: At iteration 500 every caller asks if
  it's callee should have a private IC script to acrue the IC profile that
  is conditional to it's calling context. This makes inlining clean in 
  Ion. But what happens when the calle contains SuperStubs? And what 
  happens when the Caller is a SuperStub?
  
    - For the former, maybe SuperStubs can shim fake IC entries that get
      maintained to logically appear like regular ICs. So we get the same
      entry counts and Stubs at each ICEntry, but none of the execution
      semantics.

    - The latter shouldn't be a huge deal. Call bytecodes delimit the
      SuperStub region boundaries. A call may be the final operation
      in a SuperStub, and would, at that point, behave identically to
      a regular IC.

2. Warp Transpilation: The monomorphic inlining formulation of this problem
   had the nice property of preceeding Baseline interpreter, then tolerating
   zero changes to the inlined script's IC profile. Therefore, if the script
   never bailed out, we could safely infer that the IC profile in the
   blinterp reflected the IC profile of the mono-inlined function.

[1] https://v8.dev/blog/sparkplug
[2] https://v8.dev/blog/maglev
[3] ~/spidermonkey/ambermonkey/cgo-2027/
[4] ahh I can't find it. We might need a phase analysis fossil again.
