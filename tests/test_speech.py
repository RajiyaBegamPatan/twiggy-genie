"""The spoken answers. ElevenLabs itself is replaced by a stand-in."""

import json

import httpx2
import pytest

from app.api import speech
from app.config import Settings


@pytest.fixture
def voice(client, monkeypatch):
    """Set up the voice with these settings, and return (say, what ElevenLabs was sent)."""

    def set_up(status=200, **settings):
        sent = []
        chosen = Settings(_env_file=None, **{"elevenlabs_api_key": "secret-key"} | settings)
        monkeypatch.setattr(speech, "get_settings", lambda: chosen)

        def answer(request):
            sent.append(json.loads(request.content))
            return httpx2.Response(status, content=b"mp3")

        real = httpx2.Client
        fake = lambda **kw: real(transport=httpx2.MockTransport(answer), **kw)  # noqa: E731
        monkeypatch.setattr(speech.httpx2, "Client", fake)
        profile = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
        token = client.post("/api/eval/token", json=profile).json()["token"]

        def say(text, language="en"):
            headers = {"Authorization": f"Bearer {token}"}
            return client.post("/api/speech", json={"text": text, "language": language}, headers=headers)

        return say, sent

    return set_up


def test_reads_text_in_hindi_without_showing_the_key(voice):
    say, sent = voice()
    answer = say("Order kar doon?", "hi")
    assert answer.status_code == 200 and answer.content == b"mp3"
    assert answer.headers["content-type"] == "audio/mpeg"
    assert sent[0]["language_code"] == "hi"
    assert "secret-key" not in str(answer.headers) + answer.text


def test_needs_a_logged_in_user(client):
    client.cookies.clear()
    assert client.post("/api/speech", json={"text": "hello"}).status_code == 401


@pytest.mark.parametrize("status", [401, 429, 500])
def test_a_failure_is_a_plain_error_so_the_browser_voice_takes_over(voice, status):
    say, _ = voice(status=status)
    answer = say("hello")
    assert answer.status_code == 503 and "secret-key" not in answer.text


def test_no_key_means_no_call(voice):
    say, sent = voice(elevenlabs_api_key="")
    assert say("hello").status_code == 503 and not sent


def test_each_user_has_a_daily_limit(voice):
    say, sent = voice(voice_characters_a_day=10**6, voice_characters_a_day_each=10)
    assert say("12345678").status_code == 200
    assert say("12345678").status_code == 429 and len(sent) == 1


def test_the_whole_site_has_a_daily_limit(voice):
    say, sent = voice(voice_characters_a_day=0)
    assert say("hello").status_code == 429 and not sent


def test_long_text_is_refused(voice):
    say, sent = voice()
    assert say("a" * 601).status_code == 422 and not sent


@pytest.fixture
def ears(client, monkeypatch):
    """Set up listening with these answers from ElevenLabs, and return (hear, what it was sent)."""

    def set_up(*answers, status=200, **settings):
        sent, left = [], list(answers)
        chosen = Settings(_env_file=None, **{"elevenlabs_api_key": "secret-key"} | settings)
        monkeypatch.setattr(speech, "get_settings", lambda: chosen)

        def post(url, **request):
            sent.append(request)
            body = left.pop(0) if left else {}
            return httpx2.Response(status, json=body, request=httpx2.Request("POST", url))

        monkeypatch.setattr(speech.httpx2, "post", post)
        profile = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
        token = client.post("/api/eval/token", json=profile).json()["token"]

        def hear(sound=b"sound", kind="audio/webm;codecs=opus"):
            headers = {"Authorization": f"Bearer {token}", "Content-Type": kind}
            return client.post("/api/listen", content=sound, headers=headers)

        return hear, sent

    return set_up


def test_hears_mixed_hindi_and_english(ears):
    hear, sent = ears({"text": " हां order कर दो ", "language_code": "hin"})
    answer = hear()
    assert answer.json() == {"text": "हां order कर दो"}
    assert sent[0]["files"]["file"] == ("speech", b"sound", "audio/webm")
    assert "language_code" not in sent[0]["data"]


def test_urdu_letters_are_asked_for_again_in_hindi(ears):
    hear, sent = ears({"text": "ہاں", "language_code": "urd"}, {"text": "हाँ", "language_code": "hin"})
    assert hear().json() == {"text": "हाँ"} and sent[1]["data"]["language_code"] == "hi"


def test_silence_gives_no_words(ears):
    hear, _ = ears({"text": "", "language_code": "eng"})
    assert hear().json() == {"text": ""}


@pytest.mark.parametrize("status", [401, 429, 500])
def test_when_listening_fails_the_browser_takes_over(ears, status):
    hear, _ = ears(status=status)
    assert hear().status_code == 503 and "secret-key" not in hear().text


@pytest.mark.parametrize(
    ("sound", "kind", "status"),
    [(b"", "audio/webm", 400), (b"x", "text/html", 415), (b"x" * 1_000_001, "audio/webm", 413)],
)
def test_bad_recordings_are_refused_before_they_cost_anything(ears, sound, kind, status):
    hear, sent = ears()
    assert hear(sound, kind).status_code == status and not sent


def test_listening_has_daily_limits_and_needs_a_user(ears, client):
    good = {"text": "dosa", "language_code": "eng"}
    hear, sent = ears(good, good, recordings_a_day=10**6, recordings_a_day_each=1)
    assert [hear().status_code, hear().status_code] == [200, 429] and len(sent) == 1
    hear, sent = ears(good, recordings_a_day=0)
    assert hear().status_code == 429 and not sent
    client.cookies.clear()
    assert client.post("/api/listen", content=b"x", headers={"Content-Type": "audio/webm"}).status_code == 401


def test_no_key_means_no_listening(ears):
    hear, sent = ears(elevenlabs_api_key="")
    assert hear().status_code == 503 and not sent
