"""Extract final user text from executable actions, including parentheses/keywords."""
import ast


def extract_response(action):
    tree = ast.parse(action)
    calls = [node.value for node in tree.body if isinstance(node, ast.Expr)
             and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
             and node.value.func.id == "send_msg_to_user"]
    if not calls:
        return ""
    call = calls[-1]
    argument = call.args[0] if call.args else next(
        (keyword.value for keyword in call.keywords if keyword.arg in {"text", "message"}), None)
    if argument is None:
        raise ValueError("Missing send_msg_to_user text")
    value = ast.literal_eval(argument)
    if not isinstance(value, str):
        raise ValueError("Expected a literal response string")
    return value
