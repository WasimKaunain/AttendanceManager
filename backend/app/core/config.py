from pathlib import Path
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"


def load_environment(dotenv_path: Path | None = None, override: bool = False) -> bool:
    """Load environment variables from backend/.env using an explicit path.

    Process-level environment variables take precedence (override=False).
    """
    target = Path(dotenv_path) if dotenv_path is not None else ENV_FILE
    if target.is_file():
        return load_dotenv(dotenv_path=target, override=override)
    return False


load_environment()
