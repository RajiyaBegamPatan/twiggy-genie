"""Genie's voice and ears, both from ElevenLabs.

The key stays on the server. If there is no key, no credit left, or ElevenLabs is slow, the browser
uses its own speech features instead, so talking to Genie never depends on this.
"""

import logging
from collections.abc import Iterator
from datetime import timedelta
from typing import Literal

import anyio.to_thread
import httpx2
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import UserDep
from app.config import get_settings
from app.db import session_scope, utcnow
from app.errors import TwiggyError
from app.models import Recording, SpokenText

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice}/stream"
MODEL = "eleven_v4"  # their quickest one, eleven_flash_v2_5, garbled prices in Hinglish
TIMEOUT = 8

LISTEN_URL = "https://api.elevenlabs.io/v1/speech-to-text"
LISTEN_MODEL = "scribe_v2"  # works out the language by itself, also when Hindi and English are mixed
SOUND_TYPES = {"audio/webm", "audio/mp4", "audio/ogg", "audio/mpeg"}  # what browsers record
MOST_SOUND = 1_000_000  # bytes. The page stops recording after 20 seconds, which is far less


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
def speech(data: SpeechIn, user: UserDep) -> StreamingResponse:
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        raise TwiggyError("VOICE_UNAVAILABLE", "The voice isn't set up.", 503)
    _reserve(user.id, len(data.text))
    client = httpx2.Client(timeout=TIMEOUT)
    try:
        request = client.build_request(
            "POST",
            URL.format(voice=settings.elevenlabs_voice_id),
            params={"output_format": "mp3_44100_64"},
            headers={"xi-api-key": settings.elevenlabs_api_key},
            json={"text": data.text, "model_id": MODEL, "language_code": data.language},
        )
        answer = client.send(request, stream=True)
        answer.raise_for_status()
    except httpx2.HTTPError as error:
        client.close()
        log.warning("ElevenLabs failed: %s", getattr(error, "response", None) or type(error).__name__)
        raise TwiggyError("VOICE_UNAVAILABLE", "The voice isn't available right now.", 503) from None

    def sound() -> Iterator[bytes]:
        try:
            yield from answer.iter_bytes()
        except httpx2.HTTPError as error:
            log.warning("ElevenLabs stopped halfway: %s", type(error).__name__)
        finally:
            answer.close()
            client.close()

    # Passed on piece by piece, so Genie starts speaking while the rest is still being made.
    headers = {"Cache-Control": "no-store, no-transform"}
    return StreamingResponse(sound(), media_type="audio/mpeg", headers=headers)


def _count_recording(user_id: int) -> None:
    settings = get_settings()
    with session_scope() as session:
        today = select(func.count()).where(Recording.at > utcnow() - timedelta(days=1))
        if (
            session.scalar(today) >= settings.recordings_a_day
            or session.scalar(today.where(Recording.user_id == user_id)) >= settings.recordings_a_day_each
        ):
            raise TwiggyError("VOICE_LIMIT", "Listening has reached its limit for today.", 429)
        session.add(Recording(user_id=user_id))


def _hear(user_id: int, sound: bytes, kind: str) -> str:
    _count_recording(user_id)

    def ask(**extra: str) -> dict:
        answer = httpx2.post(
            LISTEN_URL,
            headers={"xi-api-key": get_settings().elevenlabs_api_key},
            data={"model_id": LISTEN_MODEL, "tag_audio_events": "false"} | extra,
            files={"file": ("speech", sound, kind)},
            timeout=TIMEOUT,
        )
        answer.raise_for_status()
        return answer.json()

    try:
        heard = ask()
        if heard.get("language_code") in ("ur", "urd"):
            # Spoken Hindi and Urdu sound alike. The rest of Genie reads Hindi letters, not Urdu ones.
            heard = ask(language_code="hi")
    except httpx2.HTTPError as error:
        log.warning("ElevenLabs didn't listen: %s", getattr(error, "response", None) or type(error).__name__)
        raise TwiggyError("VOICE_UNAVAILABLE", "Listening isn't available right now.", 503) from None
    return heard["text"].strip()[:1000]


@router.post("/listen")
async def listen(request: Request, user: UserDep) -> dict[str, str]:
    """Turns a short recording into text. The body is the sound itself."""
    if not get_settings().elevenlabs_api_key:
        raise TwiggyError("VOICE_UNAVAILABLE", "Listening isn't set up.", 503)
    kind = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if kind not in SOUND_TYPES:
        raise TwiggyError("BAD_SOUND", "Send a recording as webm, mp4, ogg or mp3.", 415)
    sound = bytearray()
    async for piece in request.stream():
        sound += piece
        if len(sound) > MOST_SOUND:
            raise TwiggyError("BAD_SOUND", "That recording is too long.", 413)
    if not sound:
        raise TwiggyError("BAD_SOUND", "The recording is empty.", 400)
    return {"text": await anyio.to_thread.run_sync(_hear, user.id, bytes(sound), kind)}
