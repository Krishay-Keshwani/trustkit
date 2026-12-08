"""trust mcp <slug>: stdio MCP server (read-only tools) for one client."""
from __future__ import annotations


def register(sub) -> None:
    p = sub.add_parser("mcp", help="run the read-only MCP server for a client on stdio (local only)")
    p.add_argument("slug")
    p.set_defaults(func=cmd_mcp)


def cmd_mcp(args) -> int:
    from ..mcp_server import TrustTools, build_server

    tools = TrustTools(args.slug)           # validates the client before the server starts; prints nothing on stdout
    build_server(args.slug, tools).run("stdio")
    return 0
