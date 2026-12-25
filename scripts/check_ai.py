"""Ask the configured AI provider for one embedding and one short answer (used by start_local.py).

Exit code 0: it works. 3: the provider refused the request, for example because of a wrong key.
1: a temporary or unknown problem. Prints a reason without the key or any provider text.
"""

from __future__ import annotations

from knowflow_api.ai.base import ChatTurn, GenerationRequest, ProviderError
from knowflow_api.ai.gemini import GeminiClient, GeminiEmbeddings, GeminiGeneration
from knowflow_api.core.config import ConfigError, load_settings


def main() -> int:
    try:
        settings = load_settings()
        client = GeminiClient(settings)
        GeminiEmbeddings(client, settings).embed_query("What is a knowledge base?")
        request = GenerationRequest("Answer in one word.", [ChatTurn("user", "Say hello.")], 1024)
        GeminiGeneration(client, settings).generate(request)
    except ConfigError as exc:
        print(exc)
        return 1
    except ProviderError as exc:
        print(exc)
        return 1 if exc.retryable else 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
