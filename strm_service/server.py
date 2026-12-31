"""Two listeners, one lifespan and one owner of the encrypted 115 session."""
from contextlib import ExitStack
from socket import socket, SOL_SOCKET, SO_REUSEADDR

import uvicorn

from .web import app


async def dispatch(scope, receive, send):
    # The local socket, never Host or an incoming header, selects the application.
    if scope["type"] != "lifespan" and scope["server"][1] == 8788:
        await app.state.proxy(scope, receive, send)
    else:
        await app(scope, receive, send)


if __name__ == "__main__":
    with ExitStack() as stack:
        sockets = []
        for port in (8787, 8788):
            sock = stack.enter_context(socket())
            sock.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", port))
            sockets.append(sock)
        config = uvicorn.Config(dispatch, access_log=False, proxy_headers=False,
                                ws="websockets-sansio", log_level="warning")
        uvicorn.Server(config).run(sockets=sockets)
