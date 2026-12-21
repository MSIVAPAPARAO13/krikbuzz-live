"""Application logging setup.

Kept separate from configuration so every entry point (server and tests)
configures logging identically. Credentials are never logged anywhere in the
application; this module only controls format and verbosity.
"""

import logging
import sys

from app.core.config import Settings


def configure_logging(settings: Settings) -> None:
    """Configure root logging for the application process."""
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        stream=sys.stdout,
    )
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
