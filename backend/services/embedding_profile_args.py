"""Parameter für ``embed_text`` aus einem Embedding-Profil (neue und ältere Feldnamen)."""

from typing import Any, Optional


def embedding_kwargs(embedding_profile: Optional[Any]) -> dict:
    if embedding_profile is None:
        return {}
    profile_provider = getattr(embedding_profile, "embedding_provider", None) or getattr(
        embedding_profile, "provider", None
    )
    profile_base_url = getattr(embedding_profile, "embedding_base_url", None) or getattr(
        embedding_profile, "base_url", None
    )
    profile_path = getattr(embedding_profile, "embedding_path", None) or getattr(
        embedding_profile, "path", None
    )
    profile_api_key = getattr(embedding_profile, "embedding_api_key", None)
    if profile_api_key is None:
        profile_api_key = getattr(embedding_profile, "api_key", None)
    profile_dimension = getattr(embedding_profile, "embedding_dimension", None) or getattr(
        embedding_profile, "dimension", None
    )
    profile_context = getattr(embedding_profile, "embedding_context_length", None) or getattr(
        embedding_profile, "context_length", None
    )
    return {
        "provider": profile_provider,
        "base_url": profile_base_url,
        "path": profile_path,
        "api_key": profile_api_key,
        "dimension": profile_dimension,
        "context_length": profile_context,
    }
