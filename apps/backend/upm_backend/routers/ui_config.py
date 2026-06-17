"""Public-ish UI configuration the frontend needs at runtime (the static build can't bake
this in). Auth required, read-only. Currently just the basemap style for maps (§5/Phase 3)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from upm_backend.config import Settings, get_settings
from upm_backend.deps import UserContext, get_user_context

router = APIRouter(tags=["config"])


@router.get("/ui-config")
def ui_config(
    _: UserContext = Depends(get_user_context),
    settings: Settings = Depends(get_settings),
) -> dict:
    return {
        # None/"" => frontend renders the offline dark-canvas fallback.
        "basemap_style_url": settings.basemap_style_url or None,
        # When voice_base_url is set, the frontend uses our local STT/TTS proxy instead of
        # the browser Web Speech API (fully offline). Otherwise it falls back to the browser.
        "voice_in": bool(settings.voice_base_url),
        "voice_out": bool(settings.voice_base_url),
        # URL of an embedded kepler.gl container (explore-only twin window), or None.
        "kepler_url": settings.kepler_url or None,
    }
