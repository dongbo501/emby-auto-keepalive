"""Container-local operator access to the currently armed capture fixture."""

import argparse
import asyncio
import json
import os
import socket
from pathlib import Path

SOCKET = Path("/tmp/keepalive-demo.sock")


async def listen(collector):
    async def handle(reader, writer):
        try:
            cmd = (await asyncio.wait_for(reader.readline(), 3)).strip()
            demo = collector.demo
            if cmd == b"start":
                reply = demo.start()
            elif cmd == b"stop":
                reply = demo.stop()
            elif cmd == b"status":
                reply = demo.credentials()
            elif cmd == b"events":
                reply = [
                    r for r in collector.records if demo.run_id and r.get("demo_run") == demo.run_id
                ]
            else:
                reply = {"error": "未知指令"}
            writer.write(json.dumps(reply, ensure_ascii=False).encode() + b"\n")
            await asyncio.wait_for(writer.drain(), 5)
        except (ConnectionError, TimeoutError, ValueError):
            pass
        finally:
            writer.close()

    SOCKET.unlink(missing_ok=True)
    server = await asyncio.start_unix_server(handle, path=SOCKET, limit=1024)
    os.chmod(SOCKET, 0o600)
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "status", "events"))
    args = parser.parse_args()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(10)
        client.connect(str(SOCKET))
        client.sendall(args.action.encode() + b"\n")
        with client.makefile("r") as stream:
            print(stream.readline().strip())


if __name__ == "__main__":
    main()
