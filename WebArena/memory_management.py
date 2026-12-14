"""Query-based Top-1 retrieval; embeddings are committed after memory extraction."""
from __future__ import annotations
import json
import os
from pathlib import Path
import torch
import torch.nn.functional as F
from qwen_backend import embed, embedding_dimensions, embedding_model

RETRIEVAL_INSTRUCTION = ("Given the prior web navigation queries, your task is to analyze "
                        "a current query's intent and select relevant prior queries that "
                        "could help resolve it.")

def l2_normalize(x, dim=-1):
    return F.normalize(x, p=2, dim=dim)

def get_detailed_instruct(task_description, query):
    return f"Instruct: {task_description}\nQuery: {query}"

def embed_query_with_qwen(query):
    return torch.tensor(embed([query]), dtype=torch.float32)

def embed_query_with_gemini(query, dimensionality=3072):
    import vertexai
    from vertexai.language_models import TextEmbeddingInput, TextEmbeddingModel
    vertexai.init(project=os.getenv("GOOGLE_CLOUD_PROJECT"), location="us-central1")
    response = TextEmbeddingModel.from_pretrained("gemini-embedding-001").get_embeddings(
        [TextEmbeddingInput(query, "RETRIEVAL_DOCUMENT")],
        output_dimensionality=dimensionality)
    return torch.tensor([response[0].values], dtype=torch.float32)

def get_embeddings(texts):
    return embed(texts)

def _is_qwen(provider):
    return "qwen" in provider.lower()

def _records(path):
    path = Path(path)
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        records = [json.loads(line) for line in handle if line.strip()]
    ids = [str(row["id"]) for row in records]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate task IDs in embedding cache: {path}")
    return records

def _validate_cache(records, provider):
    if _is_qwen(provider):
        for row in records:
            if (row.get("model") != embedding_model()
                    or len(row["embedding"]) != embedding_dimensions()):
                raise ValueError("Embedding cache belongs to another model/dimension; "
                                 "use a fresh run directory.")

def load_cached_embeddings(path):
    records = _records(path)
    if not records:
        return [], [], torch.empty(0)
    vectors = torch.tensor([row["embedding"] for row in records], dtype=torch.float32)
    if not torch.isfinite(vectors).all():
        raise ValueError("Embedding cache contains non-finite vectors.")
    return ([str(row["id"]) for row in records],
            [row["text"] for row in records], l2_normalize(vectors, dim=1))

def cache_task_query(query, task_id, cache_path, provider="qwen"):
    """Commit once after the corresponding memory entry has been written."""
    records = _records(cache_path)
    _validate_cache(records, provider)
    for row in records:
        if str(row["id"]) == str(task_id):
            if row["text"] != query:
                raise ValueError("Task query changed within an existing run.")
            return
    vector = (embed_query_with_qwen(query) if _is_qwen(provider)
              else embed_query_with_gemini(query))
    record = {
        "id": str(task_id), "text": query,
        "model": embedding_model() if _is_qwen(provider) else "gemini-embedding-001",
        "embedding": vector.squeeze(0).tolist(),
    }
    path = Path(cache_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")

def screening(cur_query, cache_path, task_id=None, prefer_model="qwen", eligible_ids=None):
    return rank_query_records(cur_query, _records(cache_path), task_id, prefer_model, eligible_ids)


def rank_query_records(cur_query, records, task_id=None, prefer_model="qwen", eligible_ids=None):
    _validate_cache(records, prefer_model)
    records = [row for row in records
               if str(row["id"]) != str(task_id)
               and (eligible_ids is None or str(row["id"]) in eligible_ids)]
    if not records:
        return [], []
    vectors = l2_normalize(torch.tensor(
        [row["embedding"] for row in records], dtype=torch.float32), dim=1)
    instruction_query = get_detailed_instruct(RETRIEVAL_INSTRUCTION, cur_query)
    query_vector = (embed_query_with_qwen(instruction_query) if _is_qwen(prefer_model)
                    else embed_query_with_gemini(instruction_query))
    query_vector = l2_normalize(query_vector, dim=1)
    if query_vector.shape[1] != vectors.shape[1]:
        raise ValueError("Query and cached embedding dimensions differ.")
    scores = (query_vector @ vectors.T).squeeze(0).tolist()
    ranked = sorted(zip([str(row["id"]) for row in records], scores),
                    key=lambda pair: pair[1], reverse=True)
    return ranked, [item[0] for item in ranked]

def select_memory(n, reasoning_bank, cur_query, task_id=None,
                  cache_path="./memories/embeddings.jsonl", prefer_model="qwen", query_records=None):
    bank = {str(item["task_id"]): item for item in reasoning_bank}
    if len(bank) != len(reasoning_bank):
        raise ValueError("Memory bank contains duplicate task IDs.")
    if query_records is None:
        _, ids = screening(cur_query, cache_path, task_id, prefer_model, set(bank))
    else:
        _, ids = rank_query_records(cur_query, query_records, task_id, prefer_model, set(bank))
    return [bank[item_id] for item_id in ids[:n]]

