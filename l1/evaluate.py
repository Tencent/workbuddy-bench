"""Score structural quality for a prepared case without invoking model layers."""
import argparse
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.runner import main as run_metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', type=Path, help='Case directory containing manifest.json')
    parser.add_argument('--details', type=Path, help='Save local check evidence for reporting')
    args = parser.parse_args()
    return run_metrics([str(args.case), '--metrics', 'l1_constraints', '--no-report'],
                       l1_details=args.details)


if __name__ == '__main__':
    raise SystemExit(main())
