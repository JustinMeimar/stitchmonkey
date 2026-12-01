"""What a record of the 1-x fossils ran with, read from the flags in its
output rather than from its name: the engine, "default" or "stitchmonkey"
(monomorphic fused-stub Baseline code), whether monomorphic code left out
long scripts ("capped"), and whether Ion and JIT hints were on. The instrumentation mode, which the flags don't show, is read from the
end of its variant: "perf", "counted", or None for plain runs."""
import json

ION_OFF = ('--no-ion', 'javascript.options.ion=false')
HINTS_OFF = ('--disable-jithints', 'javascript.options.jithints=false')
MONO = ('--baseline-mono', 'JIT_OPTION_baselineMono=true')
CAPPED = ('JIT_OPTION_baselineMonoCapScriptLength=true',)
MODES = ('counted', 'perf')


def ran_with(observations, variant):
    """{engine, capped, ion, hints, mode} of a record, from its observations and variant."""
    output = json.dumps(observations)
    def has(flags):
        return any(flag in output for flag in flags)
    return {'engine': 'stitchmonkey' if has(MONO) else 'default', 'capped': has(CAPPED),
            'ion': not has(ION_OFF), 'hints': not has(HINTS_OFF),
            'mode': next((mode for mode in MODES if variant.endswith(f'-{mode}')), None)}


def config(ran):
    """What a record turned off, as variants name it: "no-ion-no-hints",
    "no-ion", "no-hints", or "as-configured" when nothing."""
    off = [name for name, on in (('no-ion', ran['ion']), ('no-hints', ran['hints'])) if not on]
    return '-'.join(off) or 'as-configured'


def name(ran):
    """The variant of what a record ran with, such as "stitchmonkey-no-ion-no-hints-perf"
    or "stitchmonkey-capped-counted"."""
    parts = [ran['engine'], 'capped' if ran.get('capped') else None, config(ran), ran['mode']]
    return '-'.join(part for part in parts if part and part != 'as-configured')
