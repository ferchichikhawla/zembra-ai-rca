"""
Shared Groq client manager with cooldown / circuit breaker capability
to prevent flooding Groq API with requests and logging excessive 429 rate limits.
"""
import os
import time
import logging
from typing import Optional, Any

logger = logging.getLogger("groq_client_manager")

# Global variables for cooldown
_cooldown_until = 0.0
_cooldown_duration = 300.0  # 5 minutes cooldown by default
_client = None

def get_groq_client() -> Optional[Any]:
    """
    Retrieve or initialize the Groq client, respecting active cooldowns.
    Returns None if Groq is cooling down or API key is not configured.
    """
    global _client
    
    # Check if cooldown is active
    now = time.time()
    if now < _cooldown_until:
        remaining = int(_cooldown_until - now)
        logger.debug(f"Groq API is on cooldown. Remaining: {remaining}s")
        return None

    if _client is not None:
        return _client

    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        return None

    try:
        from groq import Groq
        _client = Groq(api_key=api_key)
        return _client
    except Exception as e:
        logger.warning(f"Failed to initialize Groq client: {e}")
        return None

def check_cooldown() -> bool:
    """Return True if Groq is on cooldown (meaning we should NOT call it)."""
    return time.time() < _cooldown_until

def get_cooldown_remaining() -> float:
    """Get the remaining cooldown time in seconds."""
    return max(0.0, _cooldown_until - time.time())

def handle_groq_error(e: Exception) -> None:
    """
    Inspect the exception. If it's a rate limit error (status 429 or message containing 429),
    trigger the cooldown period to prevent subsequent requests.
    """
    global _cooldown_until
    
    error_msg = str(e).lower()
    status_code = getattr(e, "status_code", None)
    is_rate_limit = (
        status_code == 429 or
        "rate_limit_exceeded" in error_msg or
        "rate limit reached" in error_msg or
        "429" in error_msg or
        type(e).__name__ in ("RateLimitError",)
    )
    
    if is_rate_limit:
        now = time.time()
        _cooldown_until = now + _cooldown_duration
        logger.warning(
            f"Groq API rate limit (429) hit! Cooling down Groq client for {_cooldown_duration} seconds "
            f"(until {time.strftime('%H:%M:%S', time.localtime(_cooldown_until))})."
        )
    else:
        logger.error(f"Groq API error encountered: {e}")
