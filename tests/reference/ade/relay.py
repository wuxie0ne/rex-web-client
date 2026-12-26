"""Shared lifetime of the two halves of a browser-to-host WebSocket relay."""

import asyncio


async def relay(send, receive):
    # The first close, error or caller cancellation ends both directions.
    # Always drain the sibling before releasing the underlying connection.
    jobs = [asyncio.create_task(send), asyncio.create_task(receive)]
    try:
        done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        for job in done:
            job.result()
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
