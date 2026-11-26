"""Hardware events recorded by the anatomy fossils."""

from pathlib import Path

COMMON_EVENTS = {'cycles': 'cycles', 'instructions': 'instructions'}
AMD_EVENTS = {
    'ic_tag_hit_miss.instruction_cache_miss': 'l1i-misses',
    'bp_l1_tlb_miss_l2_tlb_hit': 'itlb-l2-hits',
    'bp_l1_tlb_miss_l2_tlb_miss.all': 'itlb-l2-misses',
}
INTEL_EVENTS = {
    'icache_64b.iftag_miss': 'l1i-misses',
    'itlb_misses.stlb_hit': 'itlb-l2-hits',
    'itlb_misses.miss_causes_a_walk': 'itlb-l2-misses',
}
PERF_EVENT_NAMES = {**COMMON_EVENTS, **AMD_EVENTS, **INTEL_EVENTS}


def perf_events():
    cpuinfo = Path('/proc/cpuinfo').read_text()
    events = INTEL_EVENTS if 'GenuineIntel' in cpuinfo else AMD_EVENTS
    return [f'{event}:u' for event in (*COMMON_EVENTS, *events)]
