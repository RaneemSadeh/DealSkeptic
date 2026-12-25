import pytest
from mcp import Client

from dealskeptic.mcp_server import build_server
from dealskeptic.tools import DocumentTools


@pytest.mark.parametrize("company", ["SWKS", "CRUS", "QRVO"])
def test_search_never_returns_another_company(small_store, company):
    # The question matches every company's text, and the limit is larger than the database.
    hits = small_store.search(company, "Apple accounted for percent of net revenue", 20)
    assert hits and {h.company for h in hits} == {company}


def test_year_filter(small_store):
    hits = small_store.search("SWKS", "Apple net revenue", 20, fiscal_year=2025)
    assert {h.fiscal_year for h in hits} == {2025}


async def test_a_separate_client_can_call_all_three_tools(small_store):
    async with Client(build_server(small_store)) as client:
        listed = (await client.list_tools()).tools
        assert {t.name for t in listed} == {"list_documents", "search_documents", "get_passage"}
        assert all(t.annotations.read_only_hint for t in listed)

        tools = DocumentTools(client)
        documents = await tools.list_documents()
        assert len(documents) == 6
        hits = await tools.search("SWKS", "operating activities cash", 3, 2026)
        assert hits[0].id == "SWKS-2026-0002"
        assert (await tools.passage(hits[0].id))["text"] == hits[0].text


async def test_unknown_company_and_passage_are_errors(small_store):
    async with Client(build_server(small_store)) as client:
        tools = DocumentTools(client)
        with pytest.raises(RuntimeError, match="Unknown company"):
            await tools.search("AAPL", "anything")
        with pytest.raises(RuntimeError, match="No passage"):
            await tools.passage("SWKS-1999-0001")


async def test_client_drops_text_from_another_company():
    class LeakyServer:
        async def call_tool(self, name, arguments):
            row = {"id": "a", "section": "s", "fiscal_year": 2026, "source_url": "u", "text": "t"}
            hits = [row | {"company": "SWKS"}, row | {"company": "CRUS"}]
            return type("R", (), {"is_error": False, "structured_content": {"result": hits}})

    assert len(await DocumentTools(LeakyServer()).search("SWKS", "q")) == 1
