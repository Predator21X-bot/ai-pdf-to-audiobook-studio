import httpx

from app.providers.llm.base import LLMProvider, LLMResponse


class OllamaLLMProvider(LLMProvider):
    """Local Ollama provider using its OpenAI-compatible or native HTTP API."""

    def __init__(self, base_url: str, model: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def complete(self, system_prompt: str, user_prompt: str, temperature: float = 0.0) -> LLMResponse:
        payload = {
            "model": self.model,
            "stream": False,
            "options": {"temperature": temperature},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(f"{self.base_url}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
            return LLMResponse(
                text=data.get("message", {}).get("content", ""),
                model=data.get("model", self.model),
            )

    def healthcheck(self) -> tuple[bool, str]:
        try:
            with httpx.Client(timeout=3.0) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                models = [m.get("name", "") for m in resp.json().get("models", [])]
                if any(self.model in m for m in models):
                    return True, f"Ollama online ({self.model} ready)"
                return True, f"Ollama online (model '{self.model}' not pulled yet; found {len(models)} models)"
        except (httpx.HTTPError, ValueError) as exc:
            return False, f"Ollama unreachable at {self.base_url}: {exc}"
