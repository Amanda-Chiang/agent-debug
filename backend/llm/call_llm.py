from typing import List, Dict, Optional
from .openai_client import get_openai_client

DEFAULT_MODEL = "gpt-4.1-mini"

def call_llm(
    messages: List[Dict[str, str]],
    model: str = DEFAULT_MODEL,
    temperature: float = 0.0,
    max_output_tokens: int = 800,
    metadata: Optional[Dict[str, str]] = None
) -> str:
    """
    messages format:
    [
        {"role": "system", "content": "..."},
        {"role": "user", "content": "..."},
        {"role": "assistant", "content": "..."},
    ]
    """

    client = get_openai_client()

    response = client.responses.create(
        model=model,
        input=messages,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        metadata=metadata or {}
    )

    return response.output_text
