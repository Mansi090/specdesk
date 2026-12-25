from httpx import AsyncClient


async def test_search_needs_a_login(client: AsyncClient) -> None:
    response = await client.get("/search", params={"q": "tensile strength"})
    assert response.status_code == 401
