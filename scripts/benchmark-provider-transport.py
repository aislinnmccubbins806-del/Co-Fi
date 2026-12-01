"""Measure local provider round trips; this is not a model benchmark.

Both paths talk to the same unmodified Python fixture in a temporary working
directory. The Rust path includes the private service and its event bridge.
No installed provider, account or network access is used.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent-cli" / "src"))
from companion_cli.hub.rust_provider_transport import RustProviderTransport
from companion_cli.hub.transport import JsonRpcProcess

FIXTURE = r'''
import json,sys
for line in sys.stdin:
 m=json.loads(line)
 if m['params'].get('burst'):
  for i in range(m['params']['burst']):
   print(json.dumps({'method':'update','params':{'text':m['params']['text'],'index':i}}),flush=True)
 if m['params']['event']:
  print(json.dumps({'method':'update','params':{'text':m['params']['text']}}),flush=True)
 result={'length':len(m['params']['text'])}
 if 'token' in m['params']: result['token']=m['params']['token']
 print(json.dumps({'id':m['id'],'result':result}),flush=True)
'''


def one_round_trip(transport: object, payload: dict, size: int, with_event: bool) -> float:
    start = time.perf_counter_ns()
    result = transport.request("measure", payload, timeout=10)
    if result != {"length": size}:
        raise RuntimeError("Fixture response did not match")
    if with_event:
        event = transport.events.get(timeout=10)
        if event.get("params", {}).get("text") != payload["text"]:
            raise RuntimeError("Fixture event did not match")
    return (time.perf_counter_ns() - start) / 1_000_000


def summarize(samples: list[float]) -> tuple[float, float]:
    samples.sort()
    return statistics.median(samples), samples[min(len(samples) - 1, (95 * len(samples) + 99) // 100 - 1)]


def measure(transport: object, count: int, size: int, with_event: bool) -> tuple[float, float]:
    payload = {"text": "x" * size, "event": with_event}
    samples = []
    for index in range(count + 5):
        duration = one_round_trip(transport, payload, size, with_event)
        if index >= 5:
            samples.append(duration)
    return summarize(samples)


def measure_sessions(transports: list[object], count: int, size: int) -> tuple[float, float, float]:
    """Each worker owns one transport; no context is sent between sessions."""
    payload = {"text": "x" * size, "event": True}
    ready = threading.Barrier(len(transports) + 1, timeout=20)
    start = threading.Event()
    def worker(transport: object) -> list[float]:
        try:
            for _ in range(5):
                one_round_trip(transport, payload, size, True)
            ready.wait()
            if not start.wait(20):
                raise RuntimeError("Benchmark start timed out")
            return [one_round_trip(transport, payload, size, True) for _ in range(count)]
        except BaseException:
            ready.abort()
            raise
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(transports)) as pool:
        futures = [pool.submit(worker, transport) for transport in transports]
        try:
            ready.wait()
            begin = time.perf_counter()
            start.set()
            samples = [sample for future in futures for sample in future.result()]
            elapsed = time.perf_counter() - begin
        finally:
            start.set()
    median, p95 = summarize(samples)
    return median, p95, len(samples) / elapsed


def measure_burst(transport: object, count: int, event_count: int) -> tuple[float, float]:
    """Measure an ordered stream of events followed by one response."""
    payload = {"text": "x" * 256, "event": False, "burst": event_count}
    samples = []
    for iteration in range(count + 5):
        start = time.perf_counter_ns()
        result = transport.request("measure", payload, timeout=10)
        if result != {"length": 256}:
            raise RuntimeError("Burst fixture response did not match")
        for index in range(event_count):
            event = transport.events.get(timeout=10)
            if event.get("params") != {"text": payload["text"], "index": index}:
                raise RuntimeError("Burst fixture events were missing or out of order")
        if iteration >= 5:
            samples.append((time.perf_counter_ns() - start) / 1_000_000)
    return summarize(samples)


def measure_inflight(transport: object, count: int, inflight: int) -> tuple[float, float, float]:
    """Concurrent calls share one session; unique tokens detect crossed replies."""
    def call(index: int) -> float:
        payload = {"text": "x" * 256, "event": False, "token": index}
        start = time.perf_counter_ns()
        result = transport.request("measure", payload, timeout=10)
        if result != {"length": 256, "token": index}:
            raise RuntimeError("Concurrent fixture reply did not match its request")
        return (time.perf_counter_ns() - start) / 1_000_000
    with concurrent.futures.ThreadPoolExecutor(max_workers=inflight) as pool:
        list(pool.map(call, range(-inflight, 0)))
        begin = time.perf_counter()
        samples = list(pool.map(call, range(count)))
        elapsed = time.perf_counter() - begin
    median, p95 = summarize(samples)
    return median, p95, len(samples) / elapsed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust-provider-service", required=True, type=Path, help="path to the built Rust provider service")
    parser.add_argument("--count", type=int, default=100, help="measured calls per case and per session (5 warmups excluded)")
    parser.add_argument("--sessions", type=int, default=4, help="independent sessions for the concurrent case (1-8)")
    parser.add_argument("--burst-events", type=int, default=16, help="ordered events per burst (1-100)")
    parser.add_argument("--inflight", type=int, default=8, help="concurrent requests per session (1-32)")
    args = parser.parse_args()
    if not 10 <= args.count <= 10_000:
        parser.error("--count must be between 10 and 10000")
    if not 1 <= args.sessions <= 8:
        parser.error("--sessions must be between 1 and 8")
    if not 1 <= args.burst_events <= 100:
        parser.error("--burst-events must be between 1 and 100")
    if not 1 <= args.inflight <= 32:
        parser.error("--inflight must be between 1 and 32")
    service = args.rust_provider_service.resolve(strict=True)
    if not service.is_file():
        parser.error("Rust service must be a file")
    print(f"Sequential fixture round trips in milliseconds; {args.count} samples per case; startup excluded")
    print("Transport  Payload  Event  Median    P95")
    with tempfile.TemporaryDirectory(prefix="cofai-transport-bench-") as directory:
        cwd = Path(directory)
        argv = [sys.executable, "-u", "-c", FIXTURE]
        for name, transport in (("Python", JsonRpcProcess(argv, cwd)),
                                ("Rust", RustProviderTransport(service, argv, cwd))):
            try:
                transport.start()
                for size in (256, 4096):
                    for with_event in (False, True):
                        median, p95 = measure(transport, args.count, size, with_event)
                        print(f"{name:<10} {size:>7}  {str(with_event):<5}  {median:>6.3f}  {p95:>6.3f}")
                median, p95 = measure_burst(transport, args.count, args.burst_events)
                print(f"{name} ordered burst ({args.burst_events} events, 256 bytes each): median {median:.3f} ms, P95 {p95:.3f} ms")
                median, p95, rate = measure_inflight(transport, args.count, args.inflight)
                print(f"{name} one session (up to {args.inflight} concurrent requests): median {median:.3f} ms, P95 {p95:.3f} ms, {rate:.1f} calls/sec")
            finally:
                transport.close()
        print(f"Concurrent fixture sessions: {args.sessions}, {args.count} calls per session; one event per call")
        print("Transport  Payload  Median    P95   Calls/sec")
        for name in ("Python", "Rust"):
            transports = []
            try:
                for _ in range(args.sessions):
                    transport = (JsonRpcProcess(argv, cwd) if name == "Python" else RustProviderTransport(service, argv, cwd))
                    transports.append(transport)
                    transport.start()
                for size in (256, 4096):
                    median, p95, rate = measure_sessions(transports, args.count, size)
                    print(f"{name:<10} {size:>7}  {median:>6.3f}  {p95:>6.3f}  {rate:>9.1f}")
            finally:
                for transport in transports:
                    transport.close()
    print("Includes local fixture processing; excludes real models, network and startup.")


if __name__ == "__main__":
    main()
