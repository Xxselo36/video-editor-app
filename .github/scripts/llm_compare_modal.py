"""llm_compare.py on Modal: the Anthropic key lives there (the secret
"cleocuts-ai", DEPLOY.md 11.5) and in no GitHub secret.

    modal run .github/scripts/llm_compare_modal.py --steps commands

An app of its own that ends with the run (nothing is deployed, the
render app is not touched). Used by .github/workflows/llm-compare.yml.
"""
from __future__ import annotations

import modal

SCRIPTS = "/app/.github/scripts"
LOCK = "/opt/cleo-requirements.lock"

app = modal.App("cleocuts-llm-compare")
image = (
    modal.Image.debian_slim(python_version="3.13")
    # the same version as the analysis, installed the same way
    # (backend/modal_render.py)
    .add_local_file("backend/requirements.lock", LOCK, copy=True)
    .pip_install("pip==26.3.1")
    .pip_install("anthropic", extra_options="--require-hashes "
                 f"--only-binary :all: -c {LOCK}")
    .add_local_dir("src", remote_path="/app/src", ignore=["**/__pycache__"])
    .add_local_dir("backend", remote_path="/app/backend",
                   ignore=["captions/**", "**/__pycache__", "tests/**"])
    .add_local_file(".github/scripts/llm_compare.py",
                    f"{SCRIPTS}/llm_compare.py")
    .add_local_file(".github/scripts/llm_compare_texts.py",
                    f"{SCRIPTS}/llm_compare_texts.py")
    .add_local_file(".github/scripts/provider_limits.py",
                    f"{SCRIPTS}/provider_limits.py")
)


@app.function(image=image, cpu=1.0, memory=1024, timeout=3600, retries=0,
              secrets=[modal.Secret.from_name("cleocuts-ai")])
def compare(argv: list[str]) -> int:
    import sys
    sys.path[:0] = [SCRIPTS, "/app"]
    if "limits" in argv:                   # --steps limits
        import provider_limits
        return provider_limits.main([])
    import llm_compare
    return llm_compare.main(argv)


@app.local_entrypoint()
def main(steps: str = "commands,long,cleanup,hooks,social",
         repeat: int = 2, max_usd: float = 1.5) -> None:
    code = compare.remote(["--steps", steps, "--repeat", str(repeat),
                           "--max-usd", str(max_usd)])
    if code:
        raise SystemExit(code)
