"""Run inside a disposable console image with fresh /config and /data volumes.
Starts the real dual-port entry point and uses loopback-only protocol fixtures.
Default is a short smoke test. --soak uses wall clock time for 24 hours.
"""

import argparse
import http.cookiejar
import json
import re
import secrets
import subprocess
import tempfile
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4

WEB = "http://127.0.0.1:18080"
CAP = "http://127.0.0.1:18096"


class MediaFixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/Videos/m/stream":
            size = self.server.video.stat().st_size
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            start = int(match[1]) if match else 0
            end = min(int(match[2]), size - 1) if match and match[2] else size - 1
            self.send_response(206 if match else 200)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            if match:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with self.server.video.open("rb") as f:
                f.seek(start)
                left = end - start + 1
                try:
                    while left:
                        chunk = f.read(min(left, 65536))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            return
        responses = {
            "System/Info/Public": {"Version": "fixture"},
            "Users/u": {"Id": "u", "Name": "Local Test"},
            "Users/u/Views": {"Items": [{"Id": "lib", "Name": "Fixture"}]},
            "Users/u/Items": {
                "Items": [
                    {"Id": "m", "Name": "测试影片", "RunTimeTicks": self.server.duration * 10000000}
                ],
                "TotalRecordCount": 1,
            },
            "Users/u/Items/m": {"Id": "m", "UserData": {"Played": False, "PlaybackPositionTicks": 0}},
        }
        self.send(responses.get(path[1:], {}), 200 if path[1:] in responses else 404)

    def do_DELETE(self):
        self.server.events[urlsplit(self.path).path] += 1
        self.send({})

    def do_POST(self):
        path = urlsplit(self.path).path
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}")
        self.server.events[path] += 1
        if path == "/Users/AuthenticateByName":
            return self.send({"User": {"Id": "u"}, "AccessToken": "fixture-token"})
        if path == "/Items/m/PlaybackInfo":
            return self.send(
                {
                    "PlaySessionId": uuid4().hex,
                    "MediaSources": [
                        {
                            "Id": "s",
                            "Bitrate": 180000,
                            "SupportsDirectPlay": True,
                            "MediaStreams": [{"Type": "Video", "Height": 180}],
                        }
                    ],
                }
            )
        if path == "/push":
            return self.send({"code": 200})
        if path.startswith("/Sessions/Playing"):
            assert data["ItemId"] == "m" and data["PlaySessionId"]
            return self.send({})
        self.send({}, 404)


class Exercise:
    def __init__(self, soak):
        self.soak = soak
        self.start = time.monotonic()
        self.baseline = None
        self.log_bytes = 0
        self.password = secrets.token_hex(20)
        self.client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.proc = None
        self.states = {}
        self.samples = []
        self.last_sample = 0

    def call(self, path, method="GET", data=None):
        req = Request(
            WEB + "/api/" + path,
            data=json.dumps(data).encode() if data is not None else None,
            method=method,
            headers={"Content-Type": "application/json", "X-Console-Request": "1"},
        )
        try:
            with self.client.open(req, timeout=10) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code != 401 or path == "login":
                raise
            self.login()
            with self.client.open(req, timeout=10) as response:
                return json.load(response)

    def login(self):
        return self.call("login", "POST", {"username": "fixture", "password": self.password})

    def launch(self):
        self.proc = subprocess.Popen(
            ["python", "-B", "-m", "backend.serve"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )

        def drain(stream):
            for line in stream:
                self.log_bytes += len(line)

        threading.Thread(target=drain, args=(self.proc.stdout,), daemon=True).start()
        for _ in range(100):
            if self.proc.poll() is not None:
                raise RuntimeError("service exited during startup")
            try:
                self.call("session")
                return
            except URLError:
                time.sleep(0.15)
        raise RuntimeError("service startup timed out")

    def sample(self, force=False):
        now = time.monotonic()
        if not force and now - self.last_sample < 60 and self.samples:
            return
        sys = self.call("system")
        delta = now - self.last_sample if self.samples else 0
        tx = sys["write_transactions"]
        blocks = Counter()
        for line in (sys["io"] or "").splitlines():
            for part in line.split()[1:]:
                if "=" in part:
                    k, v = part.split("=")
                    blocks[k] += int(v)
        prev = self.samples[-1] if self.samples else {}
        result = {
            "elapsed_seconds": round(now - self.start),
            "wal_bytes": sys["wal_bytes"],
            "sqlite_transactions": tx,
            "transactions_per_minute": round(
                max(0, tx - prev.get("sqlite_transactions", tx)) * 60 / delta, 2
            )
            if delta
            else 0,
            "log_bytes": self.log_bytes,
            "tmp_files": sum(1 for f in Path("/tmp").rglob("*") if f.is_file()),
            "container_write_bytes": blocks.get("wbytes"),
            "container_write_ios": blocks.get("wios"),
            "block_writes_per_minute": round(
                max(0, blocks["wios"] - (prev.get("container_write_ios") or 0)) * 60 / delta, 2
            )
            if delta and sys["io"]
            else None,
        }
        print(json.dumps(result), flush=True)
        self.samples.append(result)
        self.last_sample = now

    def tick(self):
        with self.client.open(
            Request(CAP + "/lab/ping", headers={"User-Agent": "KeepAlive-Test/1"}), timeout=5
        ) as res:
            assert res.status == 200
        self.sample()
        time.sleep(2 if self.soak else 0.4)

    def wait_tasks(self, tids, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            rows = {r["id"]: r for r in self.call("tasks")}
            for tid in tids:
                row = rows[tid]
                if row["status"] == "failed":
                    raise AssertionError((row["stage"], row["code"], row["error"]))
            if all(rows[i]["status"] == "success" for i in tids):
                assert all(rows[i]["seconds"] >= rows[i]["target"] for i in tids)
                return
            self.tick()
        raise TimeoutError("playback timed out")

    def exercise(self, fixture):
        url = f"http://127.0.0.1:{fixture.server_port}"
        self.launch()
        assert not self.call("session")["initialized"], "acceptance requires empty disposable volumes"
        self.call("setup", "POST", {"username": "fixture", "password": self.password})
        self.call("settings", "PUT", {"heartbeat_seconds": 3, "flush_seconds": 60})
        self.call(
            "bark", "PUT", {"enabled": True, "url": url, "device_key": "fixture-key", "interval": 1}
        )
        form = {
            "name": "本地测试一",
            "url": url,
            "username": "fixture",
            "password": "fixture",
            "authorized": True,
            "min_minutes": 0,
            "target_minutes": 60 if self.soak else 0.1,
            "watch_action": "unplayed",
            "retries": 0,
        }
        sid = self.call("servers", "POST", form)["id"]
        assert self.call(f"servers/{sid}/check", "POST")["health"] == "正常"

        def queue(sid):
            return self.call(f"servers/{sid}/run", "POST")["id"]

        timeout = 3800 if self.soak else 50
        self.wait_tasks([queue(sid)], timeout)
        print("single_server_passed", flush=True)
        other = self.call("servers", "POST", form | {"name": "本地测试二"})["id"]
        self.wait_tasks([queue(sid), queue(other)], timeout)
        for _ in range(25):
            if fixture.events["/push"] >= 3:
                break
            time.sleep(0.3)
        assert fixture.events["/push"] == 3
        assert (
            fixture.events["/Sessions/Playing/Stopped"] == 3
            and fixture.events["/Sessions/Playing/Progress"] >= 3
        )
        print("concurrent_servers_notifications_passed", flush=True)
        tid = queue(sid)
        for _ in range(50):
            if self.call("tasks")[0]["status"] == "running":
                break
            time.sleep(0.15)
        else:
            raise AssertionError("no running task to interrupt")
        self.proc.kill()
        self.proc.wait()
        self.launch()
        self.login()
        recovered = next(t for t in self.call("tasks") if t["id"] == tid)
        assert recovered["status"] == "failed" and recovered["code"] == "interrupted"
        assert len(self.call("servers")) == 2
        print("crash_recovery_passed", flush=True)
        if self.soak:
            while time.monotonic() - self.start < 86400:
                self.tick()
        self.sample(force=True)
        print(
            json.dumps(
                {
                    "passed": True,
                    "soak": self.soak,
                    "events": dict(fixture.events),
                    "samples": len(self.samples),
                }
            ),
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--soak", action="store_true")
    args = parser.parse_args()
    test = Exercise(args.soak)
    with tempfile.TemporaryDirectory() as temp:
        video = Path(temp) / "fixture.mp4"
        duration = 3650 if args.soak else 20
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=gray:s=320x180:r=8",
                "-t",
                str(duration),
                "-c:v",
                "mpeg4",
                "-movflags",
                "+faststart",
                str(video),
            ],
            check=True,
        )
        fixture = ThreadingHTTPServer(("127.0.0.1", 0), MediaFixture)
        fixture.video, fixture.duration, fixture.events = video, duration, Counter()
        threading.Thread(target=fixture.serve_forever, daemon=True).start()
        try:
            test.exercise(fixture)
        finally:
            if test.proc and test.proc.poll() is None:
                test.proc.terminate()
                test.proc.wait(timeout=45)
            fixture.shutdown()
            fixture.server_close()


if __name__ == "__main__":
    main()
