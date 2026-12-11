"""Process-pool worker integration tests."""

import asyncio
import os
import sys
import threading
from datetime import date

import pytest

from deskpricer.schemas import GreeksRequest
from deskpricer.services import pricing_service, ql_runtime
from deskpricer.worker import execute_task


class TestWorkerExecuteTask:
    def test_price_vanilla_in_worker(self):
        payload = {
            "s": 100.0,
            "k": 100.0,
            "t": 0.25,
            "r": 0.05,
            "q": 0.0,
            "b": 0.0,
            "v": 0.20,
            "option_type": "call",
            "style": "european",
            "engine": "analytic",
            "steps": 500,
            "calendar_name": "null",
        }
        result = execute_task("price_vanilla", "2026-04-20", payload)
        assert result["price"] > 0
        assert 0 < result["delta"] < 1


class TestPricingServiceUsesWorkerPool:
    def test_run_greeks_via_service(self):
        async def _run():
            params = GreeksRequest(
                s=100.0,
                k=100.0,
                t=0.25,
                r=0.05,
                q=0.0,
                v=0.20,
                type="call",
                style="european",
                valuation_date=date(2026, 4, 20),
                calendar="null",
            )
            return await pricing_service.run_greeks(params)

        meta, inputs, outputs = asyncio.run(_run())
        assert meta["engine"] == "analytic"
        assert outputs["price"] > 0
        assert inputs["style"] == "european"

    def test_concurrent_greeks_requests(self):
        async def _run():
            params = GreeksRequest(
                s=100.0,
                k=100.0,
                t=0.25,
                r=0.05,
                q=0.0,
                v=0.20,
                type="call",
                style="european",
                valuation_date=date(2026, 4, 20),
                calendar="null",
            )

            async def _one():
                return await pricing_service.run_greeks(params)

            return await asyncio.gather(*(_one() for _ in range(4)))

        results = asyncio.run(_run())
        prices = [item[2]["price"] for item in results]
        assert len(set(prices)) == 1


@pytest.mark.skipif(
    sys.platform != "win32", reason="Windows passes standard handles to every child"
)
class TestWorkerStartsWithAReadPendingOnStdin:
    """Windows gives a child copies of its parent's standard handles, and a worker's
    interpreter flushes its standard input as it starts.  With a read still pending
    on that pipe the flush never returned: no worker started, and every MCP tool
    call timed out.  The pool is made after the pipe is in place, as in a server."""

    def test_pricing_task_completes(self, monkeypatch):
        import ctypes
        import msvcrt
        from ctypes import wintypes

        set_std_handle = ctypes.WinDLL("kernel32", use_last_error=True).SetStdHandle
        set_std_handle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
        read_end, write_end = os.pipe()
        set_std_handle(ql_runtime._STD_INPUT_HANDLE, msvcrt.get_osfhandle(read_end))

        reading = threading.Event()

        def read_one_byte():
            reading.set()
            os.read(read_end, 1)

        reader = threading.Thread(target=read_one_byte, daemon=True)
        reader.start()
        assert reading.wait(timeout=5)

        monkeypatch.delenv("DESKPRICER_INLINE", raising=False)
        monkeypatch.setenv("DESKPRICER_TASK_TIMEOUT", "30")
        ql_runtime.shutdown_pool()  # a fresh pool, as in a server that has not priced yet
        try:
            result = asyncio.run(
                ql_runtime.run_pricing_task(
                    "price_vanilla",
                    date(2026, 4, 20),
                    {
                        "s": 100.0,
                        "k": 100.0,
                        "t": 0.25,
                        "r": 0.05,
                        "q": 0.0,
                        "b": 0.0,
                        "v": 0.20,
                        "option_type": "call",
                        "style": "european",
                        "engine": "analytic",
                        "steps": 500,
                        "calendar_name": "null",
                    },
                )
            )
            assert result["price"] > 0
        finally:
            os.write(write_end, b"x")  # release the reader
            reader.join(timeout=5)
            os.close(write_end)
            os.close(read_end)
