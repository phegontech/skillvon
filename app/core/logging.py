# app/core/logging.py
import logging


def setup_logging() -> None:
    """Configures root logging format and levels globally."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(filename)s:%(funcName)s:%(lineno)d - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        force=True,  # Overrides any default/existing handlers
    )


def my_logger(name: str) -> logging.Logger:
    """Helper to retrieve a logger with the module's __name__."""
    return logging.getLogger(name)
