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
