"""Serves the tools over stdio, one process for each agent session.

It only translates. Every call goes to the gate, which is the only way to a tool.
"""

import json

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from rootproof.core.cases.gate import Gate
from rootproof.core.masking import clean


def build(gate: Gate) -> Server:
    async def list_tools(context, params) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[
                types.Tool(name=t.name, description=t.description, input_schema=t.schema)
                for t in gate.tools.values()
            ]
        )

    async def call_tool(context, params) -> types.CallToolResult:
        steps = 0
        if (client := context.session.client_params) and (host := client.client_info):
            gate.agent_host = clean(f"{host.name}/{host.version}")[:100]

        def report(step: str) -> None:
            nonlocal steps
            steps += 1
            anyio.from_thread.run(context.session.report_progress, steps, None, step)

        ok, payload = await anyio.to_thread.run_sync(
            gate.call, params.name, params.arguments, report
        )
        text = types.TextContent(type="text", text=json.dumps(payload))
        return types.CallToolResult(content=[text], is_error=not ok)

    return Server("rootproof", on_list_tools=list_tools, on_call_tool=call_tool)


async def _serve(gate: Gate) -> None:
    server = build(gate)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def serve(gate: Gate) -> None:
    anyio.run(_serve, gate)
