"""Server-side provider adapters. Only dedicated RAG credentials are used."""
import json
import math
import os
import socket
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlsplit

from contracts import DEFINITIONS

OPENAI_URL = "https://api.openai.com/v1"
DEFAULT_EMBED = "text-embedding-3-small"
URL = (os.environ.get("RAG_MODEL_URL", "").strip() or OPENAI_URL).rstrip("/")
NAME = os.environ.get("RAG_MODEL_NAME", "")
EMBED = os.environ.get("RAG_EMBEDDING_MODEL", "").strip() or DEFAULT_EMBED
KEY = os.environ.get("RAG_MODEL_KEY", "")


class ProviderError(Exception):
    def __init__(self, kind, message, *, wait=1, request_id=""):
        super().__init__(message)
        self.kind, self.wait, self.request_id = kind, wait, request_id


def ready(*, text=True):
    address = urlsplit(URL)
    local = address.hostname in ("localhost", "127.0.0.1", "::1")
    if (
        (address.scheme != "https" and not (local and address.scheme == "http"))
        or (text and not NAME.strip())
        or not EMBED
        or not (KEY.strip() or local)
    ):
        required = "文本模型、向量模型和密钥" if text else "向量模型和密钥"
        raise ProviderError("rejected", f"模型配置不完整，请在服务端设置{required}。")


def retry_delay(value):
    try:
        return max(0, float(value))
    except (TypeError, ValueError):
        try:
            return max(0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 1


class FixedEndpoint(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_request(req, timeout):
    handlers = [FixedEndpoint()]
    if urlsplit(req.full_url).hostname in ("127.0.0.1", "localhost", "::1"):
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers).open(req, timeout=timeout)


def request_json(url, data, token):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None if data is None else json.dumps(data, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=body, headers=headers)
    with open_request(req, timeout=70) as resp:
        return json.load(resp)


def primary(path, body):
    ready(text=path != "/embeddings")
    try:
        return request_json(URL + path, body, KEY)
    except urllib.error.HTTPError as exc:
        try:
            error = json.loads(exc.read(65536)).get("error", {})
            code = error.get("code") if isinstance(error, dict) else None
            category = error.get("type") if isinstance(error, dict) else None
        except (ValueError, AttributeError):
            code = category = None
        rid = exc.headers.get("x-request-id", "")
        if exc.code == 429 and code == "credit_balance_exhausted":
            raise ProviderError("exhausted", "主模型明确返回余额耗尽。", request_id=rid) from exc
        if exc.code == 429 and (
            code in ("rate_limit_exceeded", "slow_down") or category == "rate_limit_error"
        ):
            raise ProviderError(
                "rate", "模型服务繁忙。", wait=retry_delay(exc.headers.get("Retry-After")), request_id=rid
            ) from exc
        if exc.code == 401:
            raise ProviderError("rejected", "API Key 验证失败，请核对后重启服务。", request_id=rid) from exc
        if exc.code == 429 and code == "insufficient_quota":
            raise ProviderError("rejected", "当前 API 项目可用额度不足，请检查账单和用量限制。", request_id=rid) from exc
        if exc.code == 403 or code == "model_not_found":
            target = "向量模型 " + EMBED if path == "/embeddings" else "文本模型 " + NAME
            raise ProviderError("rejected", f"无法访问{target}，请检查模型名称和项目权限。", request_id=rid) from exc
        if exc.code >= 500 or exc.code == 408:
            raise ProviderError("unknown", "主模型执行结果待核对。", request_id=rid) from exc
        raise ProviderError("rejected", "模型服务拒绝了请求，请检查服务端配置或配额。", request_id=rid) from exc
    except (OSError, socket.timeout) as exc:
        raise ProviderError("unknown", "连接中断，主模型执行结果待核对。") from exc
    except (ValueError, UnicodeError) as exc:
        raise ProviderError("invalid", "主模型响应无法解析。") from exc


def text_messages(kind, payload):
    step = DEFINITIONS[kind]
    system = step["instructions"] + "\n输出 JSON Schema：" + json.dumps(step["outputSchema"], ensure_ascii=False)
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)},
    ]


def chat(kind, payload):
    data = primary(
        "/chat/completions",
        {
            "model": NAME,
            "messages": text_messages(kind, payload),
            "response_format": {"type": "json_object"},
        },
    )
    try:
        return json.loads(data["choices"][0]["message"]["content"])
    except (KeyError, TypeError, IndexError, ValueError) as exc:
        raise ProviderError("invalid", "模型未返回可解析的步骤结果。") from exc


def embeddings(texts):
    data = primary("/embeddings", {"model": EMBED, "input": texts, "encoding_format": "float"})
    try:
        rows = sorted(data["data"], key=lambda item: item["index"])
        if [row["index"] for row in rows] != list(range(len(texts))):
            raise ValueError()
        vectors = []
        for row in rows:
            v = row["embedding"]
            if not v or any(type(x) not in (float, int) or not math.isfinite(x) for x in v):
                raise ValueError()
            norm = math.sqrt(sum(x * x for x in v))
            if not math.isfinite(norm) or not norm or (vectors and len(v) != len(vectors[0])):
                raise ValueError()
            vectors.append([x / norm for x in v])
        return vectors
    except (IndexError, TypeError, KeyError, ValueError, OverflowError) as exc:
        raise ProviderError("invalid", "向量数量、维度或数值无效。") from exc



import studio

class Service:
    text_messages=staticmethod(text_messages)
    def __init__(self,config):
        self.config=config
        self.URL=config['base']
        self.NAME=self.EMBED=config['model']
        self.provider=config['protocol']

    def ready(self,**_):
        if not self.config['enabled']:
            raise ProviderError('rejected','示例可直接回放。使用自己的资料，请在模型设置中启用文本生成。')
        try: studio.check(self.config)
        except ValueError as exc: raise ProviderError('rejected',str(exc)) from None

    def chat(self,kind,payload):
        self.ready()
        try: return studio.generate(self.config,text_messages(kind,payload))[0]
        except ValueError as exc: raise ProviderError('invalid',str(exc)) from None

    def embeddings(self,texts):
        self.ready()
        try: data=studio.request(self.config,'/embeddings',dict(model=self.EMBED,input=texts,encoding_format='float'))
        except ValueError as exc: raise ProviderError('invalid',str(exc)) from None
        try:
            rows = sorted(data["data"], key=lambda item: item["index"])
            if [row["index"] for row in rows] != list(range(len(texts))):
                raise ValueError()
            vectors = []
            for row in rows:
                v = row["embedding"]
                if not v or any(type(x) not in (float, int) or not math.isfinite(x) for x in v):
                    raise ValueError()
                norm = math.sqrt(sum(x * x for x in v))
                if not math.isfinite(norm) or not norm or (vectors and len(v) != len(vectors[0])):
                    raise ValueError()
                vectors.append([x / norm for x in v])
            return vectors
        except (IndexError, TypeError, KeyError, ValueError, OverflowError) as exc:
            raise ProviderError("invalid", "向量数量、维度或数值无效。") from exc
