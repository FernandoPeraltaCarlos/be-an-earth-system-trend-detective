"""Only two model-visible tools; all requests go through the fixed backend bridge."""
import json
import os
from urllib.request import Request, urlopen
from mcp.server.mcpserver import MCPServer

mcp = MCPServer("earth_trends")
BASE = os.environ.get("EARTH_AGENT_BRIDGE_URL", "http://earth-trends-public-bridge:8080")


def call(path, body):
    request = Request(BASE + path, data=json.dumps(body, allow_nan=False).encode(),
                      headers={"Content-Type": "application/json", "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]})
    with urlopen(request, timeout=160) as response:
        return json.load(response)


@mcp.tool()
def available_queries() -> dict:
    """Read the NASA backend operation catalog, schemas, data sources and limitations.
    These are the only operations permitted. Never invent endpoints or parameters.
    """
    return call("/tools/catalog", {})


@mcp.tool()
def query_nasa_backend(operation: str, parameters: dict) -> dict:
    """Query the project's NASA backend using an operation from available_queries.
    Data and calculations must come only from this backend. Unknown operations fail closed.
    """
    return call("/tools/query", {"operation": operation, "parameters": parameters})


if __name__ == "__main__":
    mcp.run(transport="stdio")
