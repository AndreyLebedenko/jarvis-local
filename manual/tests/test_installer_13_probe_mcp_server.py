import asyncio

from manual.installer_13_probe_mcp_server import probe_echo, probe_time, server


def test_the_probe_server_declares_exactly_the_two_tools_the_handoff_names():
    tools = asyncio.run(server.list_tools())

    assert sorted(tool.name for tool in tools) == ["probe_echo", "probe_time"]


def test_the_probe_tools_return_fixed_harmless_text():
    assert probe_echo("ping") == "probe_echo says: ping"
    assert "probe_time" in probe_time()
