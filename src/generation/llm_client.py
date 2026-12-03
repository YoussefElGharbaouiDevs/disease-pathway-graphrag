"""Small OpenAI-compatible chat client for cloud LLM providers (Groq by default).

Configuration comes from the project .env (or the environment):
    LLM_PROVIDER=groq            # or gemini
    GROQ_API_KEY=...             # never committed; .env is git-ignored
    LLM_MODEL=...                # optional; defaults per provider
    LLM_BASE_URL=...             # provider "local" only: an OpenAI-compatible server (vLLM, Ollama...)

The key is never logged, returned or written to results.

    python src/generation/llm_client.py --models     # list the models your key can use
"""
import argparse
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
PROVIDERS = {
    "groq": {"base_url": "https://api.groq.com/openai/v1", "key": "GROQ_API_KEY", "default_model": "openai/gpt-oss-120b"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "key": "GEMINI_API_KEY",
               "default_model": None},
    # A server on the same machine (vLLM, SGLang, Ollama, llama.cpp). No key needed unless the server asks.
    "local": {"base_url": None, "key": "LOCAL_LLM_API_KEY", "default_model": None, "key_optional": True},
}
SETTING_KEYS = ("LLM_PROVIDER", "LLM_MODEL", "LLM_BASE_URL") + tuple(p["key"] for p in PROVIDERS.values())


class LLMUnavailable(RuntimeError):
    """No usable configuration (missing key, unknown provider or model)."""


class LLMError(RuntimeError):
    """The provider refused or failed a request."""

    def __init__(self, message, status=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def read_settings(root=ROOT):
    values = {}
    path = Path(root) / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.lstrip().startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                if key.strip() in SETTING_KEYS:
                    values[key.strip()] = value.strip().strip('"').strip("'")
    for key in SETTING_KEYS:
        if os.environ.get(key):
            values[key] = os.environ[key]
    return values


class LLMClient:
    RETRY_STATUSES = (429, 500, 502, 503, 504)

    def __init__(self, provider=None, model=None, settings=None, timeout=90, retries=3, backoff=2.0, sleep=time.sleep,
                 base_url=None):
        settings = read_settings() if settings is None else settings
        self.provider = provider or settings.get("LLM_PROVIDER") or "groq"
        if self.provider not in PROVIDERS:
            raise LLMUnavailable(f"Unknown LLM provider {self.provider!r}; choose one of {sorted(PROVIDERS)}")
        spec = PROVIDERS[self.provider]
        self._key = settings.get(spec["key"]) or ("none" if spec.get("key_optional") else None)
        if not self._key:
            raise LLMUnavailable(f"{spec['key']} is not set in .env")
        self.model = model or settings.get("LLM_MODEL") or spec["default_model"]
        if not self.model:
            raise LLMUnavailable(f"Set LLM_MODEL in .env for provider {self.provider}")
        self.base_url = (base_url or spec["base_url"] or settings.get("LLM_BASE_URL") or "").rstrip("/")
        if not self.base_url:
            raise LLMUnavailable("Set LLM_BASE_URL in .env (or pass --base-url) for provider local")
        self.timeout = timeout
        self.retries, self.backoff, self._sleep = retries, backoff, sleep

    def describe(self):
        return {"provider": self.provider, "model": self.model, "base_url": self.base_url}

    def _request(self, path, body=None):
        request = Request(self.base_url + path, data=None if body is None else json.dumps(body).encode(),
                          method="GET" if body is None else "POST",
                          headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json",
                                   "User-Agent": "disease-pathway-graphrag/1.0"})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:300]
            if self._key != "none":                      # "none" is the placeholder for keyless local servers
                detail = detail.replace(self._key, "***")
            raise LLMError(f"{self.provider} returned HTTP {error.code}: {detail}", status=error.code,
                           retry_after=error.headers.get("retry-after")) from None
        except (URLError, TimeoutError) as error:
            raise LLMError(f"{self.provider} is unreachable: {error}") from None

    # Reasoning models spend part of the budget on hidden reasoning, so leave ample room for the answer.
    def chat(self, messages, temperature=0.0, max_tokens=6000, json_mode=True):
        body = {"model": self.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        for attempt in range(self.retries + 1):
            try:
                data = self._request("/chat/completions", body)
                break
            except LLMError as error:
                # Overload and rate limits are usually brief: wait and retry, then give up loudly.
                if error.status not in self.RETRY_STATUSES or attempt == self.retries:
                    raise
                wait = self.backoff * 2 ** attempt
                try:
                    wait = max(wait, min(float(error.retry_after), 20.0)) if error.retry_after else wait
                except ValueError:
                    pass
                self._sleep(wait)
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"{self.provider} returned no message content") from None
        if choice.get("finish_reason") == "length":
            raise LLMError(f"{self.provider} stopped at the token limit; the answer was cut off")
        return {"content": content, "usage": data.get("usage", {}), "model": data.get("model", self.model)}

    def list_models(self):
        return sorted(m["id"] for m in self._request("/models").get("data", []))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", action="store_true", help="List the models available to your key.")
    parser.add_argument("--test", action="store_true", help="Send one tiny JSON request and show the reply or the exact error.")
    args = parser.parse_args()
    # Listing models must work before a model is chosen.
    client = LLMClient(model="(not needed for listing)") if args.models else LLMClient()
    print(json.dumps(client.describe(), indent=2))
    if args.models:
        print("\n".join(client.list_models()))
    if args.test:
        try:
            print(client.chat([{"role": "user", "content": 'Reply with exactly this JSON: {"ok": true}'}])["content"])
        except LLMError as error:
            print("FAILED:", error)
