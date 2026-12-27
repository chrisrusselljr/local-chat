"""Where things live, and the few numbers worth tuning."""

import os
from pathlib import Path
from typing import NamedTuple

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
AGENTS_SEE_ALL = HOME / "agents-see-all"  # There when AI apps may read every chat.
ADDRESS = HOME / "address"  # Where the running app listens; the MCP server reads it.
MODEL_LOG = HOME / "model.log"
DOWNLOAD = HOME / "download.json"  # A model that has not arrived completely.

# Fixed, so drafts and preferences kept by the web view survive a relaunch.
APP_PORT = 8090
MODEL_PORT = int(os.environ.get("LOCAL_CHAT_MODEL_PORT", "8081"))
MODEL_ALIAS = "local-chat"

PRETEND = float(os.environ.get("LOCAL_CHAT_MEMORY_GB", 0))  # To try a smaller Mac.
MEMORY_GB = PRETEND or (
    os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
)
# Unload the weights after this long without a request; the next one reloads them.
IDLE_SLEEP_SECONDS = 10 * 60  # Then the model leaves memory until you type.


class Settings(NamedTuple):
    """How the model runs. Graphics memory for the conversation grows with context times
    step, so Macs with less memory get less of both."""

    context: int  # Tokens.
    step: int  # Tokens read at once. Small ones make reading a little slower.
    cache_mib: int  # Chats kept ready to continue. A long one takes 1 to 1.7 GB.
    room: float  # Graphics memory for all this, in bytes, with Inkling 2 Mini.
    chats: int  # How many can write at once. Each one takes the memory for a context.


def settings(memory_gb: float) -> Settings:
    """Measured on an M1 Max / 64 GB: 64K tokens costs no swap."""
    if memory_gb >= 48:
        return Settings(65536, 512, 3072, 12e9, 2)
    if memory_gb >= 24:
        return Settings(32768, 128, 1024, 2.8e9, 1)
    return Settings(16384, 128, 256, 1.8e9, 1)


SETTINGS = settings(MEMORY_GB)
CONTEXT_TOKENS = SETTINGS.context


def prepare() -> None:
    """Create the private data folders on first launch."""
    for folder in (HOME, MODELS, IMAGES, BACKUPS):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
