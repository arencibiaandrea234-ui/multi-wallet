# Unit test: does pause_event actually stop fetch_bitcoin_balances_bulk / fetch_tron_balances_bulk once started?
import asyncio, sys, os
sys.path.insert(0, "/app/backend")
os.environ.setdefault("ALCHEMY_API_KEY", "x")
import alchemy


async def main():
    async def fake_btc(addr, btc_price=None, providers=None):
        await asyncio.sleep(0.1)
        return {"tokens": [], "partial_errors": [], "error": None}

    async def fake_prices(_):
        return {}

    alchemy.fetch_bitcoin_balance = fake_btc
    alchemy.fetch_tron_balance = lambda addr, trx_price=None: fake_btc(addr)
    alchemy._fetch_prices_by_symbol = fake_prices
    for name, fn in [("btc", alchemy.fetch_bitcoin_balances_bulk), ("tron", alchemy.fetch_tron_balances_bulk)]:
        done = []
        ev = asyncio.Event(); ev.set()

        async def on_result(a, r):
            done.append(a)

        t = asyncio.create_task(fn([f"a{i}" for i in range(60)], on_result, pause_event=ev))
        await asyncio.sleep(0.35)
        ev.clear()
        at_pause = len(done)
        await asyncio.sleep(2.0)
        after = len(done)
        print(f"{name}: processed at pause={at_pause}, 2s later while paused={after} -> {'PAUSE WORKS' if after - at_pause <= 5 else 'PAUSE INEFFECTIVE'}")
        ev.set(); await t
        print(f"{name}: final {len(done)}")


asyncio.run(main())
