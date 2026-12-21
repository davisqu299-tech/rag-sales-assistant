"""Pinned BGE, CPU only. Only the explicit installer uses the network."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tempfile

REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
REPO = "Xenova/bge-small-zh-v1.5"
import os
DIRECTORY = Path(os.environ.get("RAG_BGE_DIR") or Path(__file__).resolve().parent / ".local-models" / "bge-small-zh-v1.5")
FILES = {
    "onnx/model.onnx": "69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a",
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
}


def matches(path, digest):
    if not path.is_file():
        return False
    actual = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            actual.update(chunk)
    return actual.hexdigest() == digest


def install(host):
    from urllib.request import urlopen
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    for remote, digest in FILES.items():
        path = DIRECTORY / Path(remote).name
        if matches(path, digest):
            continue
        with tempfile.TemporaryDirectory(dir=DIRECTORY) as tmp:
            part = Path(tmp) / path.name
            url = f"https://{host}/{REPO}/resolve/{REVISION}/{remote}"
            with urlopen(url, timeout=120) as response, part.open("wb") as output:
                shutil.copyfileobj(response, output)
            if not matches(part, digest):
                raise ValueError(f"{path.name} 校验失败，未安装。")
            part.replace(path)


class LocalVectors:
    LOCAL = True
    EMBED = "bge-small-zh-v1.5"
    URL = f"local://{REPO}/{REVISION}/fp32-cls512-mean-stride32-query-v1"
    QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："

    def __init__(self, directory=DIRECTORY):
        for name, digest in FILES.items():
            path = directory / Path(name).name
            if not matches(path, digest):
                raise ValueError(f"本地模型文件缺失或校验失败：{path.name}。请运行 local_vectors.py --install。")
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except (ImportError, OSError) as exc:
            raise ValueError("请使用 .venv-local 并安装 requirements-local.txt 中的依赖。") from exc
        self.np = np
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512, stride=32)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(str(directory / "model.onnx"), sess_options=opts,
                                            providers=["CPUExecutionProvider"])

    def embeddings(self, texts):
        np = self.np
        # Keep the tail of long passages. Length bucketing limits padding on CPU.
        pieces = []
        for i, text in enumerate(texts):
            encoding = self.tokenizer.encode(text)
            for part in [encoding, *encoding.overflowing]:
                pieces.append((i, part.ids))
        pieces.sort(key=lambda pair: len(pair[1]))
        sums = np.zeros((len(texts), 512), dtype=np.float64)
        for start in range(0, len(pieces), 8):
            batch = pieces[start:start + 8]
            ids = np.zeros((len(batch), len(batch[-1][1])), dtype=np.int64)
            mask = np.zeros_like(ids)
            for j, (_, tokens) in enumerate(batch):
                ids[j, :len(tokens)] = tokens
                mask[j, :len(tokens)] = 1
            inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            states = self.session.run(["last_hidden_state"], inputs)[0]
            for (owner, _), cls in zip(batch, states[:, 0, :], strict=True):
                sums[owner] += cls
        norms = np.linalg.norm(sums, axis=1, keepdims=True)
        if not np.isfinite(norms).all() or (norms <= 0).any():
            raise ValueError("本地模型返回了无效向量。")
        return (sums / norms).tolist()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="安装或检查本地中文向量模型。默认仅离线检查。")
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--mirror", action="store_true", help="安装时用 hf-mirror.com 下载同一版本")
    args = parser.parse_args()
    try:
        if args.install:
            install("hf-mirror.com" if args.mirror else "huggingface.co")
        provider = LocalVectors()
        print(provider.EMBED, provider.session.get_providers(), len(provider.embeddings(["检索测试"])[0]))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
