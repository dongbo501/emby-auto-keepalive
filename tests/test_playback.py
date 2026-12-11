import json

import httpx
import pytest

from backend.emby import Emby, EmbyError
from backend.playback import media_url, negotiate, watch_data
from backend.schema import Server


@pytest.mark.parametrize(
    "mode,method", [("direct", "DirectPlay"), ("remux", "DirectStream"), ("transcode", "Transcode")]
)
async def test_negotiation(mode, method):
    cfg = Server(
        name="a",
        url="https://example.com/emby",
        authentication="token",
        token="test",
        user_id="u",
        quality=mode,
    )

    def reply(req):
        return httpx.Response(
            200,
            json={
                "PlaySessionId": "play",
                "MediaSources": [
                    {
                        "Id": "src",
                        "Bitrate": 500000,
                        "MediaStreams": [{"Type": "Video", "Height": 720}],
                        "SupportsDirectPlay": True,
                        "SupportsDirectStream": True,
                        "SupportsTranscoding": True,
                        "TranscodingUrl": "/Videos/x/master.m3u8",
                    }
                ],
            },
        )

    async with Emby(cfg, "id", httpx.MockTransport(reply)) as c:
        session, url = await negotiate(c, "film")
        assert session["PlayMethod"] == method and url.startswith(cfg.url + "/Videos/")
        with pytest.raises(EmbyError):
            media_url(c, "https://wrong.example/x")


@pytest.mark.parametrize(
    "limits,media,accepted",
    [
        ({}, {}, True),
        ({}, {"Bitrate": 350_000_000, "MediaStreams": [{"Type": "Video", "Height": 8640}]}, True),
        ({"bitrate": 350_000_000}, {"Bitrate": 350_000_000}, True),
        ({"height": 8640}, {"MediaStreams": [{"Type": "Video", "Height": 8640}]}, True),
        ({"bitrate": 25_500_000}, {"Bitrate": 25_500_001}, False),
        ({"height": 4320}, {"MediaStreams": [{"Type": "Video", "Height": 8640}]}, False),
        ({"height": 1080}, {}, False),
        ({"bitrate": 8_000_000}, {}, False),
    ],
)
async def test_direct_play_optional_limits(limits, media, accepted):
    cfg = Server(
        name="test",
        url="http://example.test",
        user_id="u",
        token="t",
        authentication="token",
        quality="direct",
        **limits,
    )

    def reply(req):
        body = json.loads(req.content)
        profile = body["DeviceProfile"]
        for data, field in (
            (body, "MaxStreamingBitrate"),
            (profile, "MaxStreamingBitrate"),
            (profile, "MaxStaticBitrate"),
        ):
            if "bitrate" in limits:
                assert data[field] == limits["bitrate"]
            else:
                assert field not in data
        if "height" in limits:
            assert profile["CodecProfiles"][0]["Conditions"][0]["Value"] == str(limits["height"])
        else:
            assert "CodecProfiles" not in profile
        assert body["EnableDirectPlay"] and not body["EnableTranscoding"]
        return httpx.Response(
            200,
            json={
                "PlaySessionId": "p",
                "MediaSources": [{"Id": "src", "SupportsDirectPlay": True, **media}],
            },
        )

    async with Emby(cfg, "id", httpx.MockTransport(reply)) as client:
        if accepted:
            session, url = await negotiate(client, "movie")
            assert session["PlayMethod"] == "DirectPlay" and "Static=true" in url
        else:
            with pytest.raises(EmbyError, match="没有符合"):
                await negotiate(client, "movie")


async def test_unconfirmed_watch_change():
    cfg = Server(name="a", url="https://example.test", user_id="u")
    async with Emby(
        cfg,
        "d",
        httpx.MockTransport(
            lambda req: httpx.Response(
                200, json={"UserData": {"Played": True, "PlaybackPositionTicks": 100}}
            )
        ),
    ) as client:
        with pytest.raises(EmbyError, match="未确认"):
            await watch_data(client, "m", "unplayed")


async def test_timestamp_gaps_and_no_media(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from backend import playback

    clock = [0]
    chunks = []
    observed = []

    class Process:
        returncode = 0

        @property
        def stdout(self):
            return self

        async def readline(self):
            if chunks:
                wall, pts = chunks.pop(0)
                clock[0] += wall
                return f"out_time_us={pts}\n".encode()
            return b""

        async def wait(self):
            return self.returncode

    async def launch(*args, **kwargs):
        assert args[args.index("-i") - 1] == "-re"
        assert args[-5:] == ("-c", "copy", "-f", "null", "-")
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    monkeypatch.setattr(playback, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    chunks.extend([(0, 0), (8, 0), (1, 1000000), (1, 11000000)])
    seconds = await playback.read_stream("http://test/clip", 20, observed.append, "Test", 45)
    assert seconds == 2 and observed == [1, 2]
    with pytest.raises(EmbyError, match="读取"):
        await playback.read_stream("http://test/empty", 20, observed.append, "Test", 45)
