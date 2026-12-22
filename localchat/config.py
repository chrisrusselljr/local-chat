"""Where things live, and the few numbers worth tuning."""

import os
from pathlib import Path

HOME = Path(
    os.environ.get("LOCAL_CHAT_HOME")
    or Path.home() / "Library/Application Support/Local Chat"
)
MODELS = HOME / "models"
IMAGES = HOME / "images"
BACKUPS = HOME / "backups"
DATABASE = HOME / "chats.sqlite"
API_KEY = HOME / "api-key"
MODEL_CHOICE = HOME / "model-choice"
SEARCH_KEY = HOME / "search-key"
ADDRESS = HOME / "address"  # Where the running app listens; the MCP server reads it.
MODEL_LOG = HOME / "model.log"

# Fixed, so drafts and preferences kept by the web view survive a relaunch.
APP_PORT = 8090
MODEL_PORT = int(os.environ.get("LOCAL_CHAT_MODEL_PORT", "8081"))
MODEL_ALIAS = "local-qwen"  # Older scripts on this Mac ask for this name.

# Measured on an M1 Max / 64 GB: 64K tokens costs no swap and decodes at 42 tok/s.
CONTEXT_TOKENS = 65536
# Unload the weights after this long without a request; the next one reloads them.
IDLE_SLEEP_SECONDS = 10 * 60  # Then the model leaves memory until you type.
CHAT_CACHE_MIB = 3072  # Chats kept ready to continue. A long one takes 1 to 1.7 GB.


def prepare() -> None:
    """Create the private data folders on first launch."""
    for folder in (HOME, MODELS, IMAGES, BACKUPS):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
