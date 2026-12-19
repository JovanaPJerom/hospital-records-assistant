"""Thin wrapper over the local Ollama server. Nothing leaves the machine."""
import json
import time

from app.config import settings


class LLMUnavailable(RuntimeError):
    pass


class LLMClient:
    def __init__(self, host: str | None = None, model: str | None = None):
        self.host = host or settings.ollama_host
        self.model = model or settings.llm_model
        self._client = None
        self._avail = None

    @property
    def client(self):
        if self._client is None:
            try:
                import ollama
                self._client = ollama.Client(host=self.host, timeout=settings.llm_timeout_s)
            except Exception as e:  # pragma: no cover
                raise LLMUnavailable(f"cannot create Ollama client: {e}") from e
        return self._client

    def chat(self, system: str, user: str, json_schema: dict | None = None, temperature: float = 0.0) -> str:
        try:
            resp = self.client.chat(
                model=self.model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                format=json_schema if json_schema else None,
                options={"temperature": temperature, "num_ctx": 4096},
            )
        except Exception as e:
            raise LLMUnavailable(f"Ollama call failed (is `ollama serve` running and `{self.model}` pulled?): {e}") from e
        return resp["message"]["content"]

    def available(self, ttl: float = 20.0) -> bool:
        """Cheap cached check that the Ollama server answers (so chat never waits on a dead server)."""
        now = time.time()
        if self._avail is not None and now - self._avail[1] < ttl:
            return self._avail[0]
        try:
            self.client.list()
            ok = True
        except Exception:
            ok = False
        self._avail = (ok, now)
        return ok

    def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        try:
            r = self.client.embed(model=model or settings.embed_model, input=texts)
            return r["embeddings"]
        except Exception as e:
            raise LLMUnavailable(f"embedding failed (run `ollama pull {model or settings.embed_model}`): {e}") from e

    def chat_json(self, system: str, user: str, json_schema: dict) -> dict:
        return json.loads(self.chat(system, user, json_schema=json_schema))
