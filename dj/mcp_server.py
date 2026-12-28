"""The DJ's MCP server: official mcp SDK, streamable HTTP, stateless, JSON responses, port 8081.

Port 8081 is not the port the edge proxy forwards to (8080), so a browser can never reach it; only the
MCP gateway (and anything else on the app network) can. Each tool of dj.djtools.DjTools is exposed
without its `caller` argument: the caller is built from the x-aw-caller-agent / x-aw-caller-run-id
headers the gateway forwards. Tools run in a worker thread so a wait_render does not block the others.
A library or validation error comes back as {"error": ...} content, not a protocol error, so the agent
can read it and adapt.
"""
import inspect
import threading

import anyio
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from dj import library
from dj.djtools import TOOLS, Caller

PORT = 8081
EDITOR_PORT = 8082
DJ_INSTRUCTIONS = ("Tools of the DJ: library, renders, lineups and the station queue. "
                   "Clearing a revision for air is an operator action and is not available here.")


def caller_of(ctx, default_slug: str = "dj") -> Caller:
    try:
        h = ctx.request_context.request.headers
        return Caller(slug=h.get("x-aw-caller-agent") or default_slug, run_id=h.get("x-aw-caller-run-id") or "")
    except Exception:       # no HTTP request behind the context (tests, stdio)
        return Caller(slug=default_slug)


def _wrap(fn, default_slug: str = "dj"):
    sig = inspect.signature(fn)
    params = [p for n, p in sig.parameters.items() if n != "caller"]
    params.append(inspect.Parameter("ctx", inspect.Parameter.KEYWORD_ONLY, annotation=Context))

    async def tool(**kw):
        ctx = kw.pop("ctx")
        caller = caller_of(ctx, default_slug)

        def run():
            try:
                return fn(caller, **kw)
            except (library.LibraryError, ValueError, KeyError, TypeError) as e:
                return {"error": "invalid", "message": str(e)[:500]}
        return await anyio.to_thread.run_sync(run)

    tool.__name__, tool.__doc__ = fn.__name__, fn.__doc__
    tool.__signature__ = sig.replace(parameters=params, return_annotation=dict)
    tool.__annotations__ = {p.name: p.annotation for p in params} | {"return": dict}
    return tool


def build(tools, host: str = "0.0.0.0", port: int = PORT, names=TOOLS, server_name: str = "dj",
          instructions: str = DJ_INSTRUCTIONS, default_slug: str = "dj") -> FastMCP:
    """One MCP server over `tools`, registering exactly the methods in `names` (what the server registers IS the
    permission: the DJ's 27 on 8081, the song editor's eight on 8082)."""
    mcp = FastMCP(server_name, instructions=instructions, host=host, port=port, stateless_http=True, json_response=True,
                  transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    for name in names:
        mcp.add_tool(_wrap(getattr(tools, name), default_slug), name=name, description=getattr(tools, name).__doc__)
    return mcp


def start(tools, host: str = "0.0.0.0", port: int = PORT, thread_name: str = "dj-mcp", **kw) -> threading.Thread:
    import uvicorn
    app = build(tools, host, port, **kw).streamable_http_app()
    t = threading.Thread(target=lambda: uvicorn.run(app, host=host, port=port, log_level="warning"),
                         name=thread_name, daemon=True)
    t.start()
    return t
