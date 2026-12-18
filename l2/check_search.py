"""Exercise the configured search program with one public example claim."""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'adapter'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from office_eval import plan_hash
from l2.retrieval.cli import retrieve

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--show-stderr', action='store_true', help='Display diagnostics from the retrieval process')
parser.add_argument('command', nargs=argparse.REMAINDER, help='Executable followed by its arguments')
args = parser.parse_args()
plan = dict(schema_version=1, tasks=[dict(claim_id='sample', claim=dict(text='Earth orbits the Sun.'),
                                         suggested_queries=['Earth orbit Sun'])])
plan['plan_id'] = plan_hash(plan)
try:
    result = retrieve(args.command, plan, timeout=60, show_stderr=args.show_stderr)
    print('Valid evidence:', result['claims'][0]['status'])
except (OSError, subprocess.SubprocessError, ValueError, TypeError, LookupError, RuntimeError) as exc:
    parser.exit(1, f'{type(exc).__name__}: {exc}\n')
