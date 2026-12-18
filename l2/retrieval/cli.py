"""Exchange one search plan and its evidence over UTF-8 JSON pipes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from office_eval import validate_evidence


def retrieve(command, plan, timeout=1200, *, show_stderr=False):
    if not command:
        raise ValueError("Configure --search-cli or L2_SEARCH_CLI for external retrieval")
    argv = [command] if isinstance(command, str) else list(command)
    executable = shutil.which(argv[0])
    if not executable:
        raise ValueError("Search executable not found: " + argv[0])
    env = {k: v for k, v in os.environ.items()
           if k in {"PATH", "LANG", "LC_ALL", "SYSTEMROOT"} or k.startswith("L2_SEARCH_")}
    arguments = [str(Path(arg).resolve()) if Path(arg).is_file() else arg for arg in argv[1:]]
    with tempfile.TemporaryDirectory() as directory:
        process = subprocess.run(
            [str(Path(executable).resolve()), *arguments], input=json.dumps(plan, ensure_ascii=False),
            stdout=subprocess.PIPE, stderr=None if show_stderr else subprocess.DEVNULL, encoding="utf-8",
            env=env, cwd=directory, timeout=timeout)
    if process.returncode:
        raise RuntimeError(f"Search executable exited with code {process.returncode}")
    evidence = json.loads(process.stdout)
    if not isinstance(evidence, dict):
        raise ValueError("Expected one JSON object from the search executable")
    validate_evidence(plan, evidence, ready=True)
    return evidence
