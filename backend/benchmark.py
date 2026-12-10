"""Local contention experiment with configurable illustrative model pricing."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, time

from .assistant import parse
from .booking import BookingEngine, BookingError, HOLD_SECONDS
from .catalog import TRAINS, today


def percentile(values, p):
    return sorted(values)[round((len(values) - 1) * p)]


def run_benchmark(requests=1000, model_cost=0.0002692):
    day = str(today())
    services = [(train, coach) for train, details in TRAINS.items() for coach in details[-1]]
    results = []
    workers = 32
    with TemporaryDirectory(prefix="berthwise-benchmark-") as temporary:
        for mode in ("always_model", "hybrid"):
            clock = [time()]
            engine = BookingEngine(Path(temporary) / f"{mode}.db", clock=lambda: clock[0])
            engine.seed(day)

            def request(index):
                train, coach = services[index % len(services)]
                ambiguous = index % 5 == 0
                # Run the local parser for the hybrid rules path. Model calls are counted,
                # and priced separately, so this benchmark never fans out to a cloud provider.
                if mode == "hybrid" and not ambiguous:
                    parse("Find one ticket from Vizag to Hyderabad today", {})
                try:
                    engine.reserve(f"bench-{index}", "request", train, day, coach, 1)
                    outcome = "held"
                except BookingError:
                    outcome = "unavailable"
                return outcome, (perf_counter() - started) * 1000, mode == "always_model" or ambiguous

            started = perf_counter()
            with ThreadPoolExecutor(max_workers=workers) as pool:
                burst = [pool.submit(request, index) for index in range(requests)]
                rows = [job.result() for job in burst]
            elapsed = perf_counter() - started
            audit = engine.audit(day)
            waitlisted = []
            for index, (train, coach) in enumerate(services):
                owner = f"queue-{index}"
                try:
                    engine.reserve(owner, "waitlist", train, day, coach, 1, waitlist=True)
                    waitlisted.append(owner)
                except BookingError:
                    continue
            cancelled = 0
            for index, (outcome, _, _) in enumerate(rows):
                if outcome == "held" and index % 8 == 0:
                    owner = f"bench-{index}"
                    booking = engine.tickets(owner)[0]
                    engine.confirm(owner, booking["pnr"])
                    engine.cancel(owner, booking["pnr"])
                    cancelled += 1
            clock[0] += HOLD_SECONDS
            expired = engine.recover()
            promotions = sum(engine.tickets(owner)[0]["status"] == "CONFIRMED" for owner in waitlisted)
            recovery = engine.audit(day)
            outcomes = Counter(row[0] for row in rows)
            latencies = [row[1] for row in rows]
            model_calls = sum(row[2] for row in rows)
            results.append(dict(mode=mode, requests=requests, model_calls=model_calls,
                                estimated_cost_per_1000=round(model_calls / requests * 1000 * model_cost, 5),
                                p50_ms=round(percentile(latencies, .5), 2), p95_ms=round(percentile(latencies, .95), 2),
                                throughput=round(requests / elapsed, 2), held=outcomes["held"],
                                unavailable=outcomes["unavailable"], audit=audit, recovery_audit=recovery,
                                cancelled=cancelled, expired=expired, promoted=promotions))
    return {"results": results, "workers": workers,
            "latency_scope": "Local response time includes worker queuing and excludes model network latency.",
            "cost_scope": "Illustrative cost estimated from modeled calls. No external requests were made.",
            "assumed_cost_per_call": model_cost}
