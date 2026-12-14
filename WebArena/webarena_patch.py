"""Route the original evaluator's LLM calls to Qwen, preserving its prompts."""
from importlib import metadata
from pathlib import Path

def configure_qwen_benchmark():
    if metadata.version("libwebarena") != "0.0.4":
        raise RuntimeError("The original preset requires libwebarena==0.0.4.")
    from webarena.evaluation_harness import helper_functions
    actual_path = Path(helper_functions.__file__).resolve()
    vendored = Path(__file__).resolve().parents[1] / "third_party" / "webarena"
    if actual_path.is_relative_to(vendored):
        raise RuntimeError("The patched third_party/webarena shadows libwebarena. "
                           "Use setup/admin_env.sh without third_party on PYTHONPATH.")
    if not hasattr(helper_functions, "generate_from_openai_chat_completion"):
        raise RuntimeError("Unexpected original WebArena evaluator interface.")
    from qwen_backend import chat, model_name

    def qwen_completion(messages, temperature, max_tokens, top_p, **kwargs):
        return chat(messages, model=model_name(), temperature=temperature,
                    max_tokens=max_tokens, top_p=top_p, role="benchmark_judge")[0]

    helper_functions.generate_from_openai_chat_completion = qwen_completion
    return str(actual_path)

