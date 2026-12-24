"""Parent spans stay in PostgreSQL. Only child passages enter Milvus."""

import itertools
import json
import math
import os
import re
from functools import lru_cache

import httpx

MODEL = "doubao-embedding-vision-251215"
DIM = 1024


def spans(body, start, end, limit):
    while start < end:
        stop = min(end, start + limit)
        if stop < end:
            breaks = list(re.finditer(r"[。！？!?；\n]", body[start:stop]))
            if breaks and breaks[-1].end() >= limit // 2:
                stop = start + breaks[-1].end()
        if body[start:stop].strip():
            yield start, stop
        start = stop


def split(body):
    cuts = {0, len(body)}
    cuts.update(m.start() for m in re.finditer(r"(?m)^(?:#{1,6} |【.+?】|\s*$)", body))
    ordered = sorted(cuts)
    for left, right in itertools.pairwise(ordered):
        for a, b in spans(body, left, right, 1000):
            for i, j in spans(body, a, b, 300):
                yield {
                    "parent_start": a,
                    "parent_end": b,
                    "child_start": i,
                    "child_end": j,
                }


@lru_cache
def cloud():
    return httpx.Client(limits=httpx.Limits(max_connections=8, keepalive_expiry=60))


def embed(value, *, meter=None):
    key = os.environ["ARK_API_KEY"]
    if not key:
        raise ValueError("ARK_API_KEY")
    response = cloud().post(
        "https://ark.cn-beijing.volces.com/api/v3/embeddings/multimodal",
        headers={"Authorization": "Bearer " + key},
        json={
            "model": MODEL,
            "dimensions": DIM,
            "encoding_format": "float",
            "input": [{"type": "text", "text": value}],
        },
        timeout=8,
    )
    response.raise_for_status()
    body = response.json()
    if meter is not None:
        from buddy.llm.client import counts

        total, meta = counts(body)
        meter.update(
            meta,
            tokens=total,
            usage_source="response" if total is not None else "missing",
        )
    vector = body["data"]["embedding"]
    if (
        len(vector) != DIM
        or not all(math.isfinite(x) for x in vector)
        or not any(vector)
    ):
        raise ValueError("embedding shape")
    return vector


@lru_cache
def client():
    from pymilvus import MilvusClient

    return MilvusClient(
        uri=os.getenv("MILVUS_URI", "http://127.0.0.1:19532"), timeout=3
    )


def ensure(name, dense=True):
    from pymilvus import DataType, Function, FunctionType

    db = client()
    if db.has_collection(name, timeout=4):
        db.load_collection(name, timeout=15)
        return
    schema = db.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field("id", DataType.INT64, is_primary=True)
    schema.add_field(
        "passage",
        DataType.VARCHAR,
        max_length=8192,
        enable_analyzer=True,
        analyzer_params={"tokenizer": "jieba"},
    )
    if dense:
        schema.add_field("dense", DataType.FLOAT_VECTOR, dim=DIM)
    schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_function(
        Function(
            name="lexical",
            input_field_names=["passage"],
            output_field_names=["sparse"],
            function_type=FunctionType.BM25,
        )
    )
    idx = db.prepare_index_params()
    if dense:
        idx.add_index(field_name="dense", index_type="FLAT", metric_type="COSINE")
    idx.add_index(
        field_name="sparse", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25"
    )
    db.create_collection(
        name, schema=schema, index_params=idx, consistency_level="Strong", timeout=30
    )


def search(name, ids, field, query):
    vector = embed(query) if field == "dense" and isinstance(query, str) else query
    results = client().search(
        name,
        data=[vector],
        anns_field=field,
        filter="id in " + json.dumps(ids),
        limit=30,
        timeout=2,
    )
    return [int(x["id"]) for x in results[0]]


RRF = {"k": 1, "dense": 1.0, "sparse": 0.5}


def fuse(routes):
    scores = {}
    for field, seq in routes.items():
        for rank, k in enumerate(dict.fromkeys(seq), 1):
            scores[k] = scores.get(k, 0) + RRF[field] / (RRF["k"] + rank)
    return sorted(scores, key=lambda k: (-scores[k], k))[:20]
