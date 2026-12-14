"""Finalize a closed episode on NTFS without losing a completed trajectory."""
import json
import logging
from pathlib import Path
import shutil
import time


def finalize_trajectory(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source.parent != destination.parent or source == destination:
        raise ValueError("Episode finalization requires two distinct sibling paths.")
    if destination.exists():
        raise FileExistsError(destination)
    loggers = [logging.getLogger()] + [logger for logger in logging.Logger.manager.loggerDict.values()
                                      if isinstance(logger, logging.Logger)]
    closed = set()
    for logger in loggers:
        for handler in list(logger.handlers):
            filename = getattr(handler, "baseFilename", None)
            if filename and Path(filename).resolve().is_relative_to(source):
                logger.removeHandler(handler)
                if id(handler) not in closed:
                    handler.flush()
                    handler.close()
                    closed.add(id(handler))
    for attempt in range(4):
        try:
            source.rename(destination)
            mode = "rename"
            break
        except PermissionError:
            time.sleep(0.25 * (attempt + 1))
    else:
        # Preserve the original if a Windows scanner/P9 handle still blocks the
        # directory rename. Copies contain the same immutable episode files.
        shutil.copytree(source, destination)
        mode = "copy_original_preserved"
    marker = {"mode": mode, "source_name": source.name}
    (destination / "trajectory_complete.json").write_text(json.dumps(marker), encoding="utf-8")
    return destination
