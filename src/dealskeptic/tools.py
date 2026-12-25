"""The agents' only way to read the reports: the MCP server."""

from contextlib import asynccontextmanager

import httpx
from mcp import Client

from .config import get_settings
from .models import Evidence


class DocumentTools:
    def __init__(self, client: Client):
        self.client = client
        self.calls = 0

    async def _call(self, name: str, arguments: dict):
        self.calls += 1
        result = await self.client.call_tool(name, arguments)
        if result.is_error:
            raise RuntimeError(f"{name} failed: {result.content[0].text}")
        data = result.structured_content
        return data["result"] if set(data) == {"result"} else data

    async def list_documents(self) -> list[dict]:
        return await self._call("list_documents", {})

    async def search(
        self, company: str, question: str, limit: int = 5, fiscal_year: int | None = None
    ) -> list[Evidence]:
        arguments = {
            "company": company,
            "question": question,
            "limit": limit,
            "fiscal_year": fiscal_year,
        }
        hits = await self._call("search_documents", arguments)
        # Never trust a tool blindly: another company's text must not reach a report.
        return [Evidence(**h) for h in hits if h["company"] == company]

    async def passage(self, passage_id: str) -> dict:
        return await self._call("get_passage", {"passage_id": passage_id})


async def server_is_up(url: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=2) as client:
            await client.get(url)
        return True
    except httpx.HTTPError:
        return False


@asynccontextmanager
async def connect():
    """Use the running MCP server, or start one inside this process if there is none."""
    url = get_settings().mcp_url
    if url and await server_is_up(url):
        async with Client(url) as client:
            yield DocumentTools(client)
        return
    from .mcp_server import build_server
    from .store import Store

    store = Store()
    try:
        async with Client(build_server(store)) as client:
            yield DocumentTools(client)
    finally:
        store.close()
