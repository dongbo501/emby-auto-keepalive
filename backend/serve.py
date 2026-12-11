import asyncio
import contextlib
import logging
import os
import signal
import socket

import uvicorn

from . import demo_control
from .capture import Collector, listener
from .main import create_app


class Listener(uvicorn.Server):
    # Both ASGI apps share the same event loop and one shutdown coordinator.
    @contextlib.contextmanager
    def capture_signals(self):
        yield


async def main():
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for name in ("httpx", "httpcore", "apscheduler"):
        logging.getLogger(name).setLevel(logging.WARNING)
    capture = Collector()
    capture.ready = False
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    services = []
    with contextlib.ExitStack() as stack:
        for port, app in [(18080, create_app(collector=capture)), (18096, listener(capture))]:
            sock = stack.enter_context(socket.socket())
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", port))
            sock.listen(128)
            server = Listener(
                uvicorn.Config(
                    app,
                    access_log=False,
                    proxy_headers=False,
                    timeout_graceful_shutdown=12,
                    timeout_keep_alive=5,
                )
            )
            services.append((server, sock))
        local_control = await demo_control.listen(capture)
        wait = asyncio.create_task(stop.wait())
        jobs = [asyncio.create_task(s.serve(sockets=[sock])) for s, sock in services]
        try:
            await asyncio.wait([*jobs, wait], return_when=asyncio.FIRST_COMPLETED)
        finally:
            local_control.close()
            await local_control.wait_closed()
            demo_control.SOCKET.unlink(missing_ok=True)
            for service, _ in services:
                service.should_exit = True
            wait.cancel()
            await asyncio.gather(*jobs)
        if not all(s.started for s, _ in services):
            raise RuntimeError("HTTP 服务启动失败")


if __name__ == "__main__":
    asyncio.run(main())
