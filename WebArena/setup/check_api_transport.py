"""Check only the configured public Qwen host; send no API key or HTTP body."""
from concurrent.futures import ThreadPoolExecutor
import json
import socket
import ssl
import time

HOST = "cn-beijing.maas.qianwenaiapi.com"


def check(address):
    started = time.monotonic()
    try:
        with socket.create_connection((address, 443), timeout=5) as connection:
            with ssl.create_default_context().wrap_socket(connection, server_hostname=HOST):
                pass
        return {"ip": address, "tls": "ok", "seconds": round(time.monotonic() - started, 2)}
    except Exception as error:
        return {"ip": address, "tls": "error", "error_type": type(error).__name__,
                "seconds": round(time.monotonic() - started, 2)}


if __name__ == "__main__":
    addresses = sorted({row[4][0] for row in socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM)})
    with ThreadPoolExecutor(max_workers=4) as pool:
        print(json.dumps({"host": HOST, "endpoints": list(pool.map(check, addresses))}))
