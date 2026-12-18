import json
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws
from pywebpush import WebPushException

from app.alerts import polly, webpush
from app.config import Settings


@pytest.mark.parametrize("fallback", [False, True])
async def test_polly_voices_and_stream(
    monkeypatch: pytest.MonkeyPatch, fallback: bool, caplog: pytest.LogCaptureFixture
) -> None:
    settings = Settings(POLLY_VOICE_ID="Kajal", _env_file=None)
    monkeypatch.setattr(polly, "get_settings", lambda: settings)
    stream = BytesIO(b"voice")
    synth = Mock(return_value={"AudioStream": stream})
    if fallback:
        error = ClientError({"Error": {"Code": "ServiceFailureException"}}, "SynthesizeSpeech")
        synth.side_effect = [error, {"AudioStream": stream}]
    monkeypatch.setattr(polly, "_client", lambda service: SimpleNamespace(synthesize_speech=synth))
    assert await polly.synthesize("Private message") == b"voice"
    assert stream.closed
    common = {"LanguageCode": "en-IN", "OutputFormat": "mp3", "Text": "Private message"}
    expected = [dict(common, Engine="neural", VoiceId="Kajal")]
    if fallback:
        expected.append(dict(common, Engine="standard", VoiceId="Raveena"))
        assert "Raveena" in caplog.text and "Private message" not in caplog.text
    assert [call.kwargs for call in synth.call_args_list] == expected


async def test_polly_retries_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    synth = Mock(side_effect=OSError("network"))
    monkeypatch.setattr(polly, "_client", lambda service: SimpleNamespace(synthesize_speech=synth))
    with pytest.raises(OSError):
        await polly.synthesize("Test")
    assert synth.call_count == 2


async def test_s3_audio_and_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(S3_BUCKET="test-alert-bucket", AWS_REGION="ap-southeast-2", _env_file=None)
    monkeypatch.setattr(polly, "get_settings", lambda: settings)
    monkeypatch.setattr(polly, "_speech", lambda *args: b"speech")
    polly._client.cache_clear()
    with mock_aws():
        try:
            s3 = boto3.Session(region_name=settings.AWS_REGION).client("s3")
            s3.create_bucket(
                Bucket=settings.S3_BUCKET,
                CreateBucketConfiguration={"LocationConstraint": settings.AWS_REGION},
            )
            key = await polly.save_alert_audio("m", "a", "Test")
            assert key == "alerts/m/a.mp3"
            obj = s3.get_object(Bucket=settings.S3_BUCKET, Key=key)
            assert obj["ContentType"] == "audio/mpeg"
            assert obj["Body"].read() == b"speech"
            url = urlsplit(await polly.presigned_audio_url(key))
            assert url.scheme == "https" and url.path == f"/{key}"
            query = parse_qs(url.query)
            assert query["X-Amz-Expires"] == ["3600"]
            assert query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
        finally:
            polly._client.cache_clear()


async def test_webpush_options(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(VAPID_PRIVATE_KEY="fake", VAPID_SUBJECT="mailto:a@test.dev", _env_file=None)
    monkeypatch.setattr(webpush, "get_settings", lambda: settings)
    send = Mock()
    monkeypatch.setattr(webpush, "webpush", send)
    subscription = {"endpoint": "https://push.test/device"}
    assert await webpush.send_push(subscription, {"urgent": False}) == "sent"
    kwargs = send.call_args.kwargs
    assert kwargs["subscription_info"] == subscription
    assert json.loads(kwargs["data"]) == {"urgent": False}
    assert kwargs["ttl"] == 300 and kwargs["headers"]["Urgency"] == "high"
    assert kwargs["vapid_private_key"] == "fake"
    assert kwargs["vapid_claims"] == {"sub": "mailto:a@test.dev"}


@pytest.mark.parametrize("code", [404, 410, 403, 500, None])
async def test_only_expired_subscriptions_are_gone(
    monkeypatch: pytest.MonkeyPatch, code: int | None
) -> None:
    response = SimpleNamespace(status_code=code) if code else None
    send = Mock(side_effect=WebPushException("failure", response=response))
    monkeypatch.setattr(webpush, "webpush", send)
    if code in (404, 410):
        assert await webpush.send_push({}, {}) == "gone"
    else:
        with pytest.raises(WebPushException):
            await webpush.send_push({}, {})
