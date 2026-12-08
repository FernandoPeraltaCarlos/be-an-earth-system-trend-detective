"""Run inside the pinned Hermes image, without credentials or network calls."""
import asyncio
import unittest
import sys

sys.path.insert(0, "/opt/earth-agent")


class RuntimeImports(unittest.TestCase):
    def test_mcp_server_loads_only_backend_tools(self):
        from mcp_backend import mcp
        tools = asyncio.run(mcp.list_tools())
        self.assertEqual({tool.name for tool in tools},
                         {"available_queries", "query_nasa_backend"})

    def test_api_adapter_dependencies_are_installed(self):
        from gateway.platforms.api_server import check_api_server_requirements
        self.assertTrue(check_api_server_requirements())


if __name__ == "__main__":
    unittest.main()
