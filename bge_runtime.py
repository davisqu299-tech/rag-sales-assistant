"""Pinned CPU vectors for the two interactive BGE entry points."""
import math
from pathlib import Path

import local_vectors as bge
import model

POLICY = {
    "revision": bge.REVISION, "sha256": bge.FILES, "dimensions": 512,
    "tokenizer": "tokenizers/512/stride32", "pool": "fp32-cls-mean-l2",
    "query": bge.LocalVectors.QUERY_PREFIX, "segments": "knowledge.segments_from/v1",
}


class Unavailable:
    LOCAL = True
    URL = bge.LocalVectors.URL
    EMBED = bge.LocalVectors.EMBED

    def embeddings(self, texts):
        raise model.ProviderError("rejected", "本机向量服务不可用。")


def load(env, text):
    # Opening existing history needs neither credentials nor an inference.
    try:
        directory = Path(env["RAG_BGE_DIR"]) if env.get("RAG_BGE_DIR") else bge.DIRECTORY
        vectors = bge.LocalVectors(directory)
        sample, = vectors.embeddings(["启动自检"])
        if valid(sample):
            return vectors
    except Exception:
        # A missing dependency, invalid file or native runtime error must not
        # expose paths, initiate a download or disable read access.
        pass
    return Unavailable()


def valid(vector):
    return (isinstance(vector, list) and len(vector) == 512
            and all(type(x) in (float, int) and -1 <= x <= 1 and math.isfinite(x) for x in vector)
            and math.isclose(sum(x * x for x in vector), 1.0, abs_tol=1e-4))
