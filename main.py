"""Entry point for the Urban Company MCP server (stdio, or SSE when enabled)."""

from dotenv import load_dotenv

from src import config
from src.server import mcp


def main() -> None:
    load_dotenv()
    if config.serve_sse():
        mcp.run(transport="sse")
    else:
        mcp.run()


if __name__ == "__main__":
    main()
