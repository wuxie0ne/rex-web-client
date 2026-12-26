"""Sign in to an isolated Go gateway. Requests opt in to the returned cookie."""

from urllib.parse import urlsplit

from aiohttp import ClientSession, DummyCookieJar

from tests.gateway import login_code, workspace


async def signed_in_client(case, root, config, *, ca=None):
    origin = await case.enterAsyncContext(workspace(root, config, ca=ca))
    client = await case.enterAsyncContext(
        ClientSession(origin, cookie_jar=DummyCookieJar())
    )
    headers = {"Host": urlsplit(origin).netloc, "Origin": origin}
    async with client.post(
        "/api/login", data=await login_code(), headers=headers
    ) as response:
        response.raise_for_status()
        (cookie,) = response.cookies.values()
        headers["Cookie"] = f"{cookie.key}={cookie.coded_value}"
    return client, headers
