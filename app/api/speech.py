"""Reads Genie's answers aloud with an ElevenLabs voice.

The key stays on the server. If there is no key, no credit left, or ElevenLabs is slow, the browser
uses its own voice instead, so a spoken answer never depends on this.
"""

import logging
from datetime import timedelta
from typing import Literal

import httpx2
from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import UserDep
from app.config import get_settings
from app.db import session_scope, utcnow
from app.errors import TwiggyError
from app.models import SpokenText

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice}"
MODEL = "eleven_flash_v2_5"  # the quickest one that speaks Hindi, at half the price of the others
TIMEOUT = 8


class SpeechIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    language: Literal["en", "hi"] = "en"


def _reserve(user_id: int, characters: int) -> None:
    """Every character costs credit, so there is a daily limit for each user and for the whole site."""
    settings = get_settings()
    with session_scope() as session:
        used = select(func.coalesce(func.sum(SpokenText.characters), 0)).where(
            SpokenText.at > utcnow() - timedelta(days=1)
        )
        if (
            session.scalar(used) + characters > settings.voice_characters_a_day
            or session.scalar(used.where(SpokenText.user_id == user_id)) + characters
            > settings.voice_characters_a_day_each
        ):
            raise TwiggyError("VOICE_LIMIT", "The voice has reached its limit for today.", 429)
        session.add(SpokenText(user_id=user_id, characters=characters))


@router.post("/speech")
def speech(data: SpeechIn, user: UserDep) -> Response:
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        raise TwiggyError("VOICE_UNAVAILABLE", "The voice isn't set up.", 503)
    _reserve(user.id, len(data.text))
    try:
        answer = httpx2.post(
            URL.format(voice=settings.elevenlabs_voice_id),
            params={"output_format": "mp3_44100_64"},
            headers={"xi-api-key": settings.elevenlabs_api_key},
            json={"text": data.text, "model_id": MODEL, "language_code": data.language},
            timeout=TIMEOUT,
        )
        answer.raise_for_status()
    except httpx2.HTTPError as error:
        log.warning("ElevenLabs failed: %s", getattr(error, "response", None) or type(error).__name__)
        raise TwiggyError("VOICE_UNAVAILABLE", "The voice isn't available right now.", 503) from None
    return Response(answer.content, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
