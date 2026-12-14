import importlib.util
from pathlib import Path
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import httpx
from openai import APIConnectionError

SPEC = importlib.util.spec_from_file_location("dns_retry_adapter",
    Path(__file__).resolve().parents[1] / "setup/dns_retry.py")
adapter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(adapter)


def dns_error():
    error = APIConnectionError(request=httpx.Request("POST", "https://example.test"))
    error.__cause__ = httpx.ConnectError("[Errno -3] Temporary failure in name resolution")
    return error


class DnsRetryTests(unittest.TestCase):
    def test_same_inputs_exact_response_and_bounded_wait(self):
        response = object()
        call = Mock(side_effect=[dns_error(), response])
        call.__name__ = "chat"
        sleep, log = Mock(), Mock()
        messages = [{"role": "user", "content": "unchanged prompt"}]
        wrapped = adapter.retry_call(call, sleep=sleep, logger=log)
        self.assertIs(wrapped(messages, temperature=0.7, max_tokens=768), response)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(call.call_args_list[0], call.call_args_list[1])
        self.assertIs(call.call_args_list[1].args[0], messages)
        sleep.assert_called_once_with(15)
        self.assertNotIn("messages", log.call_args.args[0])

    def test_persistent_dns_stops_after_three_calls(self):
        call = Mock(side_effect=dns_error())
        call.__name__ = "embed"
        sleep, log = Mock(), Mock()
        with self.assertRaises(APIConnectionError):
            adapter.retry_call(call, sleep=sleep, logger=log)(["text"])
        self.assertEqual(call.call_count, 3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [15, 45])
        self.assertEqual(log.call_args.args[0]["state"], "exhausted")

    def test_unknown_connection_timeout_and_protocol_errors_are_not_retried(self):
        unrelated = APIConnectionError(request=httpx.Request("POST", "https://example.test"))
        unrelated.__cause__ = httpx.ConnectTimeout("timeout")
        for error in (unrelated, RuntimeError("truncated"), ValueError("invalid content")):
            call = Mock(side_effect=error)
            call.__name__ = "chat"
            sleep = Mock()
            with self.assertRaises(type(error)):
                adapter.retry_call(call, sleep=sleep, logger=Mock())([])
            self.assertEqual(call.call_count, 1)
            sleep.assert_not_called()

    def test_install_once_and_wrap_both_operations(self):
        backend = SimpleNamespace(chat=lambda *a, **k: a, embed=lambda *a, **k: a)
        adapter.install_dns_retry(backend)
        first_chat, first_embed = backend.chat, backend.embed
        adapter.install_dns_retry(backend)
        self.assertIs(backend.chat, first_chat)
        self.assertIs(backend.embed, first_embed)
        self.assertEqual(backend.chat("x"), ("x",))

    def test_gaierror_chain_requires_api_connection_error(self):
        error = APIConnectionError(request=httpx.Request("POST", "https://example.test"))
        error.__cause__ = socket.gaierror(socket.EAI_AGAIN, "temporary resolution failure")
        self.assertTrue(adapter.transient_dns(error))
        self.assertFalse(adapter.transient_dns(error.__cause__))


if __name__ == "__main__":
    unittest.main()
