from datetime import datetime
import os
from pathlib import Path
from functools import lru_cache
"""
Log string to file
"""

#
@lru_cache(maxsize=None)
def _get_current_file(log_dir: str = "logs", prefix:str = "log") -> Path:
    path = Path(__file__).resolve().parent
    path = path / log_dir
    path.mkdir(parents=True, exist_ok=True)
    return path / f"{prefix}_{datetime.now():%Y-%m-%d_%H}.txt"

# Write log
def write(*, text: str, log_dir: str = "logs", prefix:str = "log") -> None:
    file_path = _get_current_file(log_dir, prefix)
    with file_path.open("a", encoding="utf-8") as f:
        f.write(text + "\n")

    return None


# Example
#write(text=f'test string {datetime.now()}')
#write(text=f'test string2 {datetime.now()}', prefix="error")