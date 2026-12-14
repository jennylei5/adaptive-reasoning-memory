"""Bounded transport recovery for transient DNS failure, preserving call inputs."""
from datetime import datetime, timezone
from functools import wraps
import json
import os
from pathlib import Path
import socket
import time

import httpx
from openai import APIConnectionError

DELAYS = (15, 45)


def transient_dns(error):
    if not isinstance(error, APIConnectionError):
        return False
    seen = set()
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, socket.gaierror) and current.errno == socket.EAI_AGAIN:
            return True
        if isinstance(current, httpx.ConnectError) and str(current) == "[Errno -3] Temporary failure in name resolution":
            return True
        current = current.__cause__ or current.__context__
    return False


def record(event):
    usage = os.environ.get("QWEN_USAGE_LOG")
    if not usage:
        return
    destination = Path(usage).parent / "dns_retries.jsonl"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"utc": datetime.now(timezone.utc).isoformat(),
            "task": os.environ.get("RB_CURRENT_TASK"), **event}) + "\n")


def retry_call(function, *, sleep=time.sleep, logger=record, delays=DELAYS):
    @wraps(function)
    def wrapped(*args, **kwargs):
        for attempt in range(len(delays) + 1):
            try:
                return function(*args, **kwargs)
            except APIConnectionError as error:
                if not transient_dns(error):
                    raise
                event = {"operation": function.__name__, "role": kwargs.get("role"),
                         "failed_attempt": attempt + 1, "kind": "transient_dns",
                         "successful_response_observed": False,
                         "prior_sdk_attempt_usage_unknown": True}
                if attempt == len(delays):
                    logger({**event, "state": "exhausted"})
                    raise
                logger({**event, "state": "waiting_to_retry_same_call", "delay_seconds": delays[attempt]})
                sleep(delays[attempt])
    return wrapped


def install_dns_retry(backend):
    if getattr(backend, "_rb_dns_retry_installed", False):
        return
    backend.chat = retry_call(backend.chat)
    backend.embed = retry_call(backend.embed)
    backend._rb_dns_retry_installed = True
