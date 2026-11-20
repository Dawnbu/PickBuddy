import os


def providers():
    return {
        "default": (os.getenv("MODEL_BASE_URL", ""), os.getenv("ARK_API_KEY", "")),
        **{
            name: (
                os.getenv(f"AGENT_{name}_URL", ""),
                os.getenv(f"AGENT_{name}_KEY", ""),
            )
            for name in os.getenv("AGENT_PROVIDERS", "").split(",")
            if name.isidentifier() and name != "default"
        },
    }
