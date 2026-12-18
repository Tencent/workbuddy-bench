"""Install the RC1 runtime rules once, after agent_l2 defines its entry point.

Order matters: installers modify shared modules and wrappers capture the
previous entry point.
"""
import importlib.util
import sys
from pathlib import Path

RUNTIME = Path(__file__).resolve().parents[1] / 'runtime'


def _rule(key, relative_path):
    name = f'rc1_live_{key}'
    spec = importlib.util.spec_from_file_location(name, RUNTIME / relative_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def activate(agent):
    from l2 import fidelity
    from l2.fidelity import instructions, coherence, semantic

    # Requirement interpretation and allowances.
    _rule('specificity', 'requirement-specificity/policy.py').install(
        instructions, fidelity, {}, replay=False,
    )
    _rule('allowances', 'prompt-allowances/policy.py').install(instructions, fidelity, replay=False)

    # Capture the repetition-aware host before applying the coherence rules.
    repetition = _rule('repetition', 'cross-repetition/conservative/runtime.py')
    repetition.install_host(agent, coherence, {'records': []})
    quoted_host = _rule('quotes', 'l2c_quote_overlay.py').wrap_host_l2(agent.run_host_l2)
    _rule('boundary', 'l2-boundary/overlay.py').install(instructions, coherence)
    _rule('agenda', 'l2e-agenda-review/start_overlay.py').install(coherence)
    _rule('claim_roles', 'cross-claim/overlay.py').install(coherence)

    # Numeric review is the outermost wrapper.
    pool = _rule('numeric_pool', 'numeric-handoff/claim_pool.py')
    review = _rule('numeric_review', 'numeric-handoff/numeric_review.py')
    numeric = _rule('numeric', 'numeric-handoff/overlay.py')
    agent.run_host_l2 = numeric.wrap_host(quoted_host, agent, semantic, fidelity, pool, review)
    agent.VERSION += '-rc1'
