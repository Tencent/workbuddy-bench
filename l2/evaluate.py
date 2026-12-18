"""Evaluate one case using model APIs, CLI retrieval and local scoring."""
import argparse
import concurrent.futures
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


def finalize_result_only():
    """Reuse the adapter's session checks and result builder."""
    from tempfile import TemporaryDirectory
    from unittest.mock import patch

    import agent_l2
    from core.case import ppt_eval

    session = Path(sys.argv[sys.argv.index('--session') + 1]).resolve()
    out = Path(sys.argv[sys.argv.index('--out') + 1]).resolve()
    original_copytree = shutil.copytree

    def write_result(result, out_dir):
        result_path = out_dir / 'deck.result.json'
        with TemporaryDirectory(prefix='.result-', dir=out_dir.parent) as staging:
            staged = Path(staging) / result_path.name
            staged.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + '\n',
                              encoding='utf-8')
            Path(staging).rename(out_dir)
        return {'result': str(result_path)}

    def copytree(src, dst, *args, **kwargs):
        if Path(src).resolve() == session and Path(dst).resolve() == out / 'agent-l2-audit':
            # The original session already holds all accepted answers and evidence.
            return dst
        return original_copytree(src, dst, *args, **kwargs)

    with patch.object(ppt_eval, 'write_kernel_report', write_result), patch.object(shutil, 'copytree', copytree):
        return agent_l2.main()


if len(sys.argv) > 1 and sys.argv[1] == '--finalize-result-only':
    del sys.argv[1]
    raise SystemExit(finalize_result_only())


parser = argparse.ArgumentParser(description="Evaluate a case pack with the paper L2 runtime.")
parser.add_argument("case", type=Path)
parser.add_argument("--work", required=True, type=Path, help="Dedicated output directory for this case")
parser.add_argument("--search-cli", default=os.environ.get("L2_SEARCH_CLI"),
                    help="Search executable accepting a JSON plan on stdin")
parser.add_argument("--search-arg", action="append", default=[], help="One retrieval argument; repeat as needed")
args = parser.parse_args()
CASE = args.case.resolve()
WORK = args.work.resolve()
CID = CASE.name
if not (CASE / "manifest.json").is_file():
    parser.error("case must contain manifest.json")
ROOT = Path(__file__).resolve().parent
ENGINE_DIR = ROOT.parent
ADAPTER_DIR = ROOT / "adapter"
paths = [str(p) for p in (ENGINE_DIR, ADAPTER_DIR)]
sys.path[:0] = paths
os.environ.update(OFFICE_EVAL_ENGINE=str(ENGINE_DIR), PPT_EVAL_RENDERER="libreoffice",
                  PPT_EVAL_PROFILE="v3_l3_deduction",
                  PPT_EVAL_WORK_ROOT=str(WORK / "render-cache"), PYTHONPATH=os.pathsep.join(paths))
SESSION = WORK/'session'
WORK.mkdir(parents=True, exist_ok=True)
LOCK_FILE = (WORK/'run.lock').open('a+')
try:
    fcntl.flock(LOCK_FILE, fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError:
    print('already_running', CID, flush=True)
    sys.exit(2)
from l2.retrieval.cli import retrieve
from release_config import (
    backend as service_backend,
    bind_directory,
    cli_identity,
    digest,
    file_hash,
    identity,
    service,
)

ALLOW_WEB = os.environ.get('L2_ALLOW_WEB') == '1'
if ALLOW_WEB and (not args.search_cli or not shutil.which(args.search_cli)):
    parser.error("Set --search-cli or L2_SEARCH_CLI to an executable retrieval program")
MODE = 'split'
config = service('l2')
API_MODEL = config['model']
protocol = service_backend('l2')
ENV_PREFIX = 'PPT_EVAL_GEMINI' if protocol == 'gemini' else 'PPT_EVAL_LLM'
os.environ.update({ENV_PREFIX + '_BASE_URL': config['base_url'], ENV_PREFIX + '_API_KEY': config['api_key'],
                   'PPT_EVAL_LLM_BACKEND': protocol})
VISION_MODEL = os.environ.get('L2_VISION_MODEL', '').strip() or API_MODEL
# 'api' sends L2d model stages to API_MODEL; search uses the configured executable.
L2D_OWNER = 'api'
TASK_WORKERS = max(1, min(8, int(os.environ.get('L2_TASK_WORKERS', '4'))))
# In split mode one resume executes every reachable API call in-process.
RESUME_TIMEOUT = int(os.environ.get('L2_RESUME_TIMEOUT', '3600'))
API_RETRIES = 3
HOST_ATTEMPTS = max(1, int(os.environ.get('L2_HOST_ATTEMPTS', '3')))
os.environ.setdefault('PPT_EVAL_LLM_BACKEND', 'openai')
os.environ.setdefault('PPT_EVAL_QPS', '0.5')

search_command = [args.search_cli, *args.search_arg] if args.search_cli else []
if WORK.is_relative_to(CASE):
    parser.error("--work must be outside the input case pack")
inputs = {str(p.relative_to(CASE)): file_hash(p) for p in CASE.rglob('*') if p.is_file()}
run_config = {k: v for k, v in os.environ.items() if k.startswith(('L2_', 'PPT_EVAL_', 'DESKEVAL_PROFILE'))
              and k not in {'L2_ALLOW_WEB', 'L2_DEFER_L2D', 'PPT_EVAL_WORK_ROOT'}
              and not any(x in k for x in ('KEY', 'TOKEN', 'PASSWORD', 'SECRET'))}
try:
    bind_directory(WORK, dict(inputs=digest(inputs), case=str(CASE), service=identity('l2'),
                              vision_model=VISION_MODEL, config=digest(run_config),
                              retrieval=cli_identity(search_command),
                              release=file_hash(ROOT.parent / 'SHA256SUMS.json')), 'run.lock')
except ValueError as exc:
    parser.error(str(exc))
if (WORK/'final.json').exists() and (WORK/'report/deck.result.json').exists():
    print('already_finalized', CID, flush=True)
    sys.exit(0)


def backend(command, *extra):
    timeout = RESUME_TIMEOUT if command in ('l2-start', 'l2-resume') else 300
    entry = [str(ADAPTER_DIR/'agent_l2.py')]
    if command == 'l2-finalize':
        entry = [str(Path(__file__).resolve()), '--finalize-result-only']
    p = subprocess.run([sys.executable, *entry, command, '--session', str(SESSION), *extra],
                       capture_output=True, text=True, timeout=timeout)
    (WORK/f'backend-{time.time_ns()}.log').write_text(p.stdout+'\n'+p.stderr)
    try:
        result = json.loads(p.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f'Backend {command} exited {p.returncode}; see saved backend log') from exc
    if p.returncode and result.get('status') not in ('api_failed', 'invalid_answer'):
        raise RuntimeError(f'Backend {command} exited {p.returncode}; see saved backend log')
    return result


def advance_backend(command, *extra):
    """Retry api_failed: accepted API answers are frozen, so a resume continues."""
    for attempt in range(API_RETRIES):
        state = backend(command, *extra)
        if state.get('status') != 'api_failed':
            return state
        print('api_failed', state.get('task_id'), state.get('error_type'), 'retry', attempt+1, flush=True)
        command, extra = 'l2-resume', ()
        time.sleep(10*(attempt+1))
    raise RuntimeError('API task kept failing; session remains resumable: '+str(state))


def solve(item):
    task = json.loads(Path(item['path']).read_text())
    if task.get('kind') != 'search':
        raise RuntimeError("Model tasks must be handled by the model API")
    error = None
    for _ in range(HOST_ATTEMPTS):
        try:
            response = retrieve(search_command, task['plan'])
            break
        except (ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            error = exc
    else:
        raise RuntimeError("Retrieval failed; session can be resumed") from error
    answer = dict(session_id=task['session_id'], task_id=item['task_id'], status='completed',
                  agent='search-cli/' + Path(args.search_cli).name, response=response)
    path = WORK / (item['task_id'] + '.answer.json')
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(answer, ensure_ascii=False))
    temporary.replace(path)
    return path

start_args = [
    '--case', str(CASE),
    '--agent-model', os.environ.get('L2_AGENT_MODEL', 'search-cli'),
    '--mode', MODE,
    '--api-model', API_MODEL,
]
if VISION_MODEL:
    start_args += ['--vision-model', VISION_MODEL]
start_args += ['--l2d-owner', L2D_OWNER]
REPLAY_SESSION = os.environ.get('L2_REPLAY_SESSION', '').strip()
if REPLAY_SESSION:
    replay_session = Path(REPLAY_SESSION).resolve()
    if not (replay_session/'session.json').is_file():
        raise ValueError('L2_REPLAY_SESSION must point to a session directory')
    start_args += ['--replay-from', str(replay_session)]
state = advance_backend('l2-resume') if (SESSION/'session.json').exists() else advance_backend('l2-start', *start_args)
for step in range(300):
    (WORK/'progress.json').write_text(json.dumps(state, ensure_ascii=False, indent=2))
    print(step, state.get('status'), state.get('accepted'), 'pending', len(state.get('pending', [])), flush=True)
    if state.get('status') == 'api_phase_complete':
        if os.environ.get('L2_DEFER_L2D') != '1':
            raise RuntimeError('Unexpected API-only phase result')
        (WORK/'api-phase-complete.json').write_text(json.dumps(state, ensure_ascii=False, indent=2))
        break
    if state.get('status') == 'api_phase_failed':
        (WORK/'api-phase-failed.json').write_text(json.dumps(state, ensure_ascii=False, indent=2))
        raise RuntimeError('API phase failed: '+str(state))
    if state.get('status') == 'l2_complete':
        state = backend('l2-finalize', '--out', str(WORK/'report'))
        (WORK/'final.json').write_text(json.dumps(state, ensure_ascii=False, indent=2))
        break
    if state.get('status') not in ('awaiting_tasks', 'ready_to_resume'):
        raise RuntimeError('Unexpected backend state: '+str(state)[:500])
    # API-owned tasks are retried by the backend itself on resume; never answer them here.
    pending = [item for item in state.get('pending', []) if item.get('execution_owner', 'agent') != 'api']
    if not state.get('pending') and state.get('status') == 'awaiting_tasks':
        raise RuntimeError('No executable pending task: '+str(state))
    if not ALLOW_WEB and any(json.loads(Path(item['path']).read_text()).get('kind') == 'search' for item in pending):
        print('pending_search: paused under the existing no-network constraint', flush=True)
        break
    paths, errors = [], []
    if pending:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(TASK_WORKERS, len(pending))) as pool:
            for future in [pool.submit(solve, item) for item in pending]:
                try:
                    paths.append(future.result())
                except (
                    OSError,
                    subprocess.SubprocessError,
                    ValueError,
                    TypeError,
                    LookupError,
                    AttributeError,
                    RuntimeError,
                ) as exc:
                    errors.append(exc)
    # Keep every finished answer even when a sibling failed; the session stays resumable.
    for path in paths:
        submitted = backend('l2-submit', '--answer', str(path))
        if submitted.get('status') in ('invalid_answer', 'backend_failed'):
            raise RuntimeError(str(submitted))
    if errors:
        raise errors[0]
    state = advance_backend('l2-resume')
else:
    raise RuntimeError('L2 task iteration limit reached')
