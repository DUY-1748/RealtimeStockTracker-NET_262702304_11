from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional


def setup_logger(
    name: str = "udm07.server",
    log_dir: Path | str = Path("Extra/logs"),
    level: int = logging.INFO,
) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.propagate = False

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-7s | %(threadName)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    try:
        target_dir = Path(log_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        file_handler = logging.FileHandler(
            target_dir / f"server_{stamp}.log",
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError as exc:
        logger.warning("Không tạo được file log trên đĩa: %s", exc)

    return logger


def sanitize_log_text(message: str, max_len: int = 300) -> str:
    cleaned = message.replace("\r", " ").replace("\n", " ").strip()
    if len(cleaned) > max_len:
        return f"{cleaned[:max_len]}...(truncated)"
    return cleaned