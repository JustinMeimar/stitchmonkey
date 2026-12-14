"""What a record of the 1-x fossils ran with, read from the flags in its
output rather than from its name: the engine, "default", "stitchmonkey"
(monomorphic fused-stub Baseline code) or "superstubs" (Baseline code calling
one SuperStub for a region of ops), whether Ion and JIT hints were on, and
whether the Baseline cache was, which the superstubs engine implies. The instrumentation mode, which the flags don't show, is read from the
end of its variant: "perf", "counted", or None for plain runs."""
import json

# The options of the stitchmonkey variants. Options that pay off move here.
STITCHMONKEY = {
    'JIT_OPTION_baselineMono': 'true',
    'JIT_OPTION_baselineMonoCapScriptLength': 'true',
    'JIT_OPTION_baselineMonoFuseEmptyICs': 'true',
    'JIT_OPTION_baselineMonoMinIonThreshold': '500',
    'JIT_OPTION_baselineMonoMinHintICs': '3',
}

ION_OFF = ('--no-ion', 'javascript.options.ion=false')
HINTS_OFF = ('--disable-jithints', 'javascript.options.jithints=false')
MONO = ('--baseline-mono', 'JIT_OPTION_baselineMono=true')
SUPERSTUBS = ('--super-stubs', 'JIT_OPTION_superStubs=true')
CACHE = ('--baseline-cache', 'JIT_OPTION_useBaselineCache=true')
MODES = ('counted', 'perf')


def ran_with(observations, variant):
    """{engine, ion, hints, mode} of a record, from its observations and variant."""
    output = json.dumps(observations)
    def has(flags):
        return any(flag in output for flag in flags)
    engine = 'stitchmonkey' if has(MONO) else 'superstubs' if has(SUPERSTUBS) else 'default'
    return {'engine': engine,
            'cache': has(CACHE), 'ion': not has(ION_OFF), 'hints': not has(HINTS_OFF),
            'mode': next((mode for mode in MODES if variant.endswith(f'-{mode}')), None)}


def config(ran):
    """What a record turned off, as variants name it: "no-ion-no-hints",
    "no-ion", "no-hints", or "as-configured" when nothing."""
    off = [name for name, on in (('no-ion', ran['ion']), ('no-hints', ran['hints'])) if not on]
    return '-'.join(off) or 'as-configured'


def name(ran):
    """The variant of what a record ran with, such as "stitchmonkey-no-ion-no-hints-perf"."""
    cache = 'cache' if ran['cache'] and ran['engine'] != 'superstubs' else None
    parts = [ran['engine'], cache, config(ran), ran['mode']]
    return '-'.join(part for part in parts if part and part != 'as-configured')
