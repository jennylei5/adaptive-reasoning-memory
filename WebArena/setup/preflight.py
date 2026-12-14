"""Check installed baseline, original task catalog, browser/login, and optional APIs."""
import argparse
from importlib import metadata
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prepare_data import catalog


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", action="store_true", help="Makes two small LLM calls and one embedding call")
    parser.add_argument("--website", choices=("shopping_admin", "reddit"), default="shopping_admin")
    args = parser.parse_args()
    for package in ("browsergym-core", "browsergym-experiments", "browsergym-webarena"):
        if metadata.version(package) != "0.14.1":
            raise RuntimeError(f"Unexpected version: {package}")
    from webarena_patch import configure_qwen_benchmark
    print("Original evaluator:", configure_qwen_benchmark())
    from nltk import word_tokenize
    word_tokenize("1")
    from pipeline_memory import selected_tasks
    expected = [task for task in catalog() if task["sites"] == [args.website]]
    if len(expected) != {"shopping_admin": 182, "reddit": 106}[args.website] or expected != selected_tasks(args.website):
        raise RuntimeError("Local task metadata and installed benchmark disagree")
    # Exercise the actual agent import/model construction before consuming API tokens.
    from agents.legacy.utils.chat_api import ChatModelArgs
    ChatModelArgs(model_name=os.environ["QWEN_LLM_MODEL"], temperature=0.7,
                  max_new_tokens=65536).make_chat_model()
    from utils.clients import CLIENT_DICT as memory_clients
    from autoeval.clients import CLIENT_DICT as judge_clients
    import autoeval.evaluate_trajectory
    import induce_memory
    for clients in (memory_clients, judge_clients):
        clients[os.environ["QWEN_LLM_MODEL"]](model_name=os.environ["QWEN_LLM_MODEL"])
    from agents.legacy.utils.llm_utils import get_tokenizer
    get_tokenizer(os.environ["QWEN_LLM_MODEL"])
    print("Tokenizer proxy:", os.environ["QWEN_TOKENIZER"], "(approximate token budgeting)")
    from playwright.sync_api import sync_playwright
    from browsergym.webarena.instance import WebArenaInstance
    instance = WebArenaInstance()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()
        page.set_default_timeout(60000)
        context.set_default_timeout(60000)
        instance.ui_login(args.website, page)
        page.goto(instance.urls[args.website])
        page.wait_for_load_state("domcontentloaded")
        if args.website == "shopping_admin":
            page.get_by_role("heading", name="Dashboard", exact=True).wait_for(timeout=60000)
        else:
            page.goto(instance.urls["reddit"].rstrip("/") + "/user/MarvelsGrantMan136/account")
            page.wait_for_load_state("domcontentloaded")
            if "login" in page.url.lower() or "Delete" not in page.content():
                raise RuntimeError("Reddit authenticated account check failed")
        print(f"{args.website} login: OK ({page.url})")
        browser.close()
    if args.api:
        from qwen_backend import chat, embed, embedding_dimensions
        # The original benchmark's LLM evaluator has a 768-token cap. Check it explicitly.
        for role, budget in (("preflight_agent", 65536), ("preflight_benchmark", 768)):
            answer, _ = chat([{"role": "user", "content": "Reply with only OK."}],
                             max_tokens=budget, role=role)
            if "OK" not in answer:
                raise RuntimeError("Unexpected API smoke-test response")
        vector = embed(["Find a post in a Reddit forum." if args.website == "reddit"
                        else "Find the sales report in the admin dashboard."])[0]
        print(f"Qwen chat + embedding: OK ({len(vector)} dimensions)")
        assert len(vector) == embedding_dimensions()
    print("Preflight passed" + (" (API checked)" if args.api else " (API not checked)"))


if __name__ == "__main__":
    main()
