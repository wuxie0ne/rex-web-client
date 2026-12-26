"""Disposable ADE fixtures and desktop and touch workflows for two local hosts."""

import asyncio
import uuid
from contextlib import asynccontextmanager, redirect_stdout
from contextvars import ContextVar

from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright

import server
from ade.endpoint import Endpoint
from tests.ui import browser_env


async def launch_terminal(socket, label, *argv, cwd=None):
    endpoint = Endpoint.from_config({"socket": str(socket)})
    body = {
        "action": "create",
        "key": str(uuid.uuid4()),
        "label": label,
        "argv": list(argv),
    }
    if cwd is not None:
        body["cwd"] = str(cwd)
    row = await endpoint.request("terminals", body)
    return "term:" + row["id"]


async def terminals(socket):
    endpoint = Endpoint.from_config({"socket": str(socket)})
    rows = (await endpoint.request("terminals"))["terminals"]
    return {"term:" + row["id"]: row for row in rows}


# Scope browser helpers to the active disposable gateway, including nested fixtures.
browser_logins = ContextVar("browser_logins")


@asynccontextmanager
async def workspace(registry):
    app = TestServer(server.make_app(registry=registry), shutdown_timeout=1)
    with redirect_stdout(None):
        await app.start_server()
    logins = app.app[server.LOGINS]
    logins.origin = str(app.make_url("/")).rstrip("/")
    token = browser_logins.set(logins)
    try:
        yield logins.origin
    finally:
        browser_logins.reset(token)
        await app.close()


async def run_scenarios(cases, run, engine="chromium"):
    """Reuse the browser process, giving each scenario a private server and files."""
    async with (
        async_playwright() as p,
        await getattr(p, engine).launch(
            env=browser_env() if engine == "chromium" else None
        ) as browser,
    ):
        for case in cases:
            print(f"Checking {case}", flush=True)
            from tests.ade_fixture import web_ade

            async with web_ade() as (root, _):
                await run(case, browser, root, root / "host.sock")


@asynccontextmanager
async def display_workspace():
    from tests.ade_fixture import web_ade

    async with (
        web_ade() as (root, url),
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        yield browser, url, root / "host.sock"


async def main():
    from tests.ade_fixture import paired_ade
    from tests.local_checks import DESKTOP, MOBILE, PAIR, scenarios

    cases = scenarios(PAIR).cases
    async with (
        async_playwright() as p,
        await p.chromium.launch(env=browser_env()) as browser,
    ):
        for case in cases:
            async with paired_ade("B", "C") as (root, url):
                sockets = {"B": root / "left/host.sock", "C": root / "right/host.sock"}
                if case in DESKTOP:
                    from tests import workspace_e2e

                    await launch_terminal(sockets["C"], "existing", "cat")
                    await workspace_e2e.test(browser, url, sockets, [case])
                elif case in MOBILE:
                    from tests import mobile_e2e

                    await mobile_e2e.test(browser, sockets, [case])
                else:
                    from tests import verification_e2e

                    await getattr(verification_e2e, case)(browser, sockets, root)


if __name__ == "__main__":
    asyncio.run(main())
