
import os
from pathlib import Path

from dotenv import load_dotenv

# Locate the project root directory
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from the project root
load_dotenv(BASE_DIR / ".env")

# Groq configuration
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
GROQ_BASE_URL = os.getenv(
    "GROQ_BASE_URL",
    "https://api.groq.com/openai/v1"
)

# Backward-compatible aliases for any existing imports
OPENROUTER_API_KEY = GROQ_API_KEY
OPENROUTER_MODEL = GROQ_MODEL
OPENROUTER_BASE_URL = GROQ_BASE_URL

# Application configuration
APP_NAME = "CodePilot: Agentic Software Factory"
APP_VERSION = "1.0.0"

# Execution safety settings
MAX_DEBUG_RETRIES = 2
CODE_EXECUTION_TIMEOUT = 10

# Workspace configuration
WORKSPACE_DIR = BASE_DIR / "workspace"


def validate_settings():
    """Check whether the required application settings are configured."""
    if not GROQ_API_KEY:
        raise ValueError(
            "GROQ_API_KEY is missing. "
            "Please configure it in the project .env file."
        )

    return True
