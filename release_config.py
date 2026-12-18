"""Shared configuration and identity checks for local runs."""
import hashlib
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAPER = json.loads((ROOT / 'configs/paper-settings.json').read_text())


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def backend(layer):
    value = os.getenv(layer.upper() + '_BACKEND') or os.getenv('PPT_EVAL_LLM_BACKEND') or 'openai'
    if value not in {'openai', 'gemini'}:
        raise ValueError(f'Unsupported {layer} model protocol: {value}')
    return value


def service(layer):
    prefix = {'l2': 'L2', 'l3': 'L3', 'whitespace': 'WHITESPACE'}[layer]
    model_key = 'L2_API_MODEL' if layer == 'l2' else prefix + '_MODEL'
    native = backend(layer) == 'gemini'
    endpoint = os.getenv('PPT_EVAL_GEMINI_BASE_URL') if native else None
    key = os.getenv('PPT_EVAL_GEMINI_API_KEY') if native else None
    return dict(
        model=os.getenv(model_key) or PAPER[layer]['model'],
        base_url=(
            os.getenv(prefix + '_BASE_URL')
            or endpoint
            or os.getenv('PPT_EVAL_LLM_BASE_URL')
            or ''
        ).rstrip('/'),
        api_key=(
            os.getenv(prefix + '_API_KEY')
            or key
            or os.getenv('PPT_EVAL_LLM_API_KEY')
            or os.getenv('OPENAI_API_KEY')
            or ''
        ),
    )


def identity(layer):
    config = service(layer)
    return dict(backend=backend(layer), model=config['model'], endpoint_sha256=digest(config['base_url']))


def cli_identity(argv):
    files = []
    for i, arg in enumerate(argv):
        path = Path((shutil.which(arg) or arg) if i == 0 else arg)
        if path.is_file():
            files.append([i, file_hash(path)])
    return digest([argv, files])


def atomic_json(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temp.replace(path)


def bind_directory(directory, signature, lock_name):
    """Caller holds the directory lock. Never adopt unverified prior results."""
    marker = directory / 'run-identity.json'
    if marker.exists():
        if json.loads(marker.read_text()) != signature:
            raise ValueError('Input or configuration changed. Choose a new --work directory.')
    elif any(p.name != lock_name for p in directory.iterdir()):
        raise ValueError('Existing work has no verified identity. Choose a new --work directory.')
    else:
        atomic_json(marker, signature)


def add_audience_options(parser):
    parser.add_argument('--audience', help='Intended audience stated in the task or its verified annotations')
    parser.add_argument('--presentation-goal', help='Intended outcome stated in the task or its verified annotations')


def audience_context(parser, args):
    if args.audience is None and args.presentation_goal is None:
        return {}
    audience = (args.audience or '').strip()
    goal = (args.presentation_goal or '').strip()
    if not audience or not goal:
        parser.error('--audience and --presentation-goal must both contain text')
    if 'l3' not in getattr(args, 'layers', ['l3']):
        parser.error('Audience context requires the L3 layer')
    return {'audience': audience, 'presentation_goal': goal}
