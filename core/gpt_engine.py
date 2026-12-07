"""OpenAI response adapter with explicit failure semantics."""

from __future__ import annotations

import logging
import os
from typing import Optional

try:
    from openai import OpenAI
except ImportError:  # Keep rules-based financial analysis available without the SDK.
    OpenAI = None

logger = logging.getLogger(__name__)


def get_client():
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key or OpenAI is None:
        return None
    try:
        return OpenAI(api_key=api_key)
    except Exception as exc:  # Do not expose credentials or provider details to users.
        logger.warning("AI client could not be initialised (%s).", type(exc).__name__)
        return None


def generate_gpt_response(prompt: str) -> Optional[str]:
    """Return generated text, or None when AI is unavailable or fails."""
    client = get_client()
    if client is None:
        return None

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a careful senior financial and business consultant. "
                        "Use only the supplied evidence, distinguish facts from hypotheses, "
                        "and explicitly identify missing information."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=700,
        )
        content = response.choices[0].message.content
        return content.strip() if isinstance(content, str) and content.strip() else None
    except Exception as exc:
        logger.warning("AI response generation failed (%s).", type(exc).__name__)
        return None
