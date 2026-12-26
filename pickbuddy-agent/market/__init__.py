"""Only pick up model settings, never source connectors or legacy credentials."""

import os
from pathlib import Path

from dotenv import dotenv_values

os.environ["PYTHON_DOTENV_DISABLED"] = "1"


def load_models():
    if os.getenv("PB_DISABLE_MODEL_ENV") == "1":
        return
    cfg = dotenv_values(Path(__file__).resolve().parents[2] / ".env", interpolate=False)
    path = os.getenv("PB_PRIVATE_ENV") or cfg.get("PB_PRIVATE_ENV")
    if path:
        cfg = {**dotenv_values(path, interpolate=False), **cfg}
    allow = {
        "PROFILE_MASTER_KEY",
        "MODEL_BASE_URL",
        "MODEL_ID",
        "MODEL_INPUT_PRICE",
        "MODEL_OUTPUT_PRICE",
        "MODEL_CACHED_PRICE",
        "SUMMARY_INPUT_PRICE",
        "SUMMARY_OUTPUT_PRICE",
        "EMBED_INPUT_PRICE",
        "ARK_API_KEY",
        "SUMMARY_MODEL_ID",
        "AGENT_PROVIDERS",
        "TOOL_RATE",
        "TOOL_TIMEOUT",
        "TOOL_COOLDOWN",
        "TOOL_THRESHOLD",
        "TOOL_CONCURRENT",
        "MAX_MODELS",
        "MAX_SECONDS",
        "MAX_TOOLS",
        "RAG_JUDGE_URL",
        "RAG_JUDGE_KEY",
        "RAG_JUDGE_MODEL",
    }
    for name in (
        os.getenv("AGENT_PROVIDERS") or cfg.get("AGENT_PROVIDERS") or ""
    ).split(","):
        if name.isidentifier():
            allow.update({f"AGENT_{name}_URL", f"AGENT_{name}_KEY"})
    for name in allow:
        if cfg.get(name):
            os.environ.setdefault(name, cfg[name])


load_models()
if not os.getenv("PROFILE_MASTER_KEY") and os.getenv("PB_PROFILE_KEY_FILE"):
    path = Path(os.environ["PB_PROFILE_KEY_FILE"])
    os.environ["PROFILE_MASTER_KEY"] = path.read_text().strip()
