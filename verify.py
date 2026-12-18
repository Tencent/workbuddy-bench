"""Check the source release inventory and paper rubric/prompt identities."""
from pathlib import Path
import hashlib
import json
import subprocess

root = Path(__file__).resolve().parent
manifest = json.loads((root / 'SHA256SUMS.json').read_text())
for name, digest in manifest.items():
    path = root / name
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise SystemExit(f'Content mismatch: {name}')
if (root / '.git').exists():
    tracked = subprocess.check_output(['git', 'ls-files', '-z'], cwd=root).decode().split('\0')
    if set(filter(None, tracked)) != set(manifest) | {'SHA256SUMS.json'}:
        raise SystemExit('Tracked file inventory mismatch')
settings = json.loads((root / 'configs/paper-settings.json').read_text())
for name, digest in settings['whitespace']['prompt_hashes'].items():
    if manifest[f'l3/whitespace/v4_1b/{name}.txt'] != digest:
        raise SystemExit(f'Prompt mismatch: {name}')
print(f'Verified {len(manifest)} files')
