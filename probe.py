#!/usr/bin/env python3
"""Zero-dependency CLI probe for OpenAI-compatible API endpoints."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


def normalize_base_url(base_url: str) -> str:
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        raise ValueError("base_url must not be empty")
    if not cleaned.startswith(("http://", "https://")):
        raise ValueError("base_url must start with http:// or https://")
    return cleaned


@dataclass
class ProbeResult:
    ok: bool
    status: int | None
    latency_ms: float
    detail: dict[str, Any]


def probe_models(base_url: str, api_key: str | None = None, timeout: float = 30.0) -> ProbeResult:
    url = f"{normalize_base_url(base_url)}/models"
    headers = {"Accept": "application/json", "User-Agent": "openai-compat-probe/0.1"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(url, headers=headers, method="GET")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed = (time.perf_counter() - t0) * 1000.0
            payload = json.loads(raw)
            items = payload.get("data", []) if isinstance(payload, dict) else []
            model_ids = [m.get("id") for m in items if isinstance(m, dict) and m.get("id")]
            return ProbeResult(
                ok=200 <= resp.status < 300,
                status=resp.status,
                latency_ms=round(elapsed, 1),
                detail={"count": len(model_ids), "sample": model_ids[:10]},
            )
    except urllib.error.HTTPError as err:
        elapsed = (time.perf_counter() - t0) * 1000.0
        body = err.read().decode("utf-8", errors="replace")[:300]
        return ProbeResult(
            ok=False,
            status=err.code,
            latency_ms=round(elapsed, 1),
            detail={"error": body},
        )
    except Exception as err:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return ProbeResult(
            ok=False,
            status=None,
            latency_ms=round(elapsed, 1),
            detail={"error": str(err)},
        )


def probe_cors(
    base_url: str,
    origin: str = "https://example.com",
    timeout: float = 15.0,
) -> ProbeResult:
    url = f"{normalize_base_url(base_url)}/chat/completions"
    headers = {
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "Authorization, Content-Type",
        "User-Agent": "openai-compat-probe/0.1",
    }
    req = urllib.request.Request(url, headers=headers, method="OPTIONS")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            elapsed = (time.perf_counter() - t0) * 1000.0
            allow_origin = resp.headers.get("Access-Control-Allow-Origin")
            allow_headers = resp.headers.get("Access-Control-Allow-Headers")
            allow_creds = resp.headers.get("Access-Control-Allow-Credentials")
            return ProbeResult(
                ok=resp.status in (200, 204) and bool(allow_origin),
                status=resp.status,
                latency_ms=round(elapsed, 1),
                detail={
                    "allow_origin": allow_origin,
                    "allow_headers": allow_headers,
                    "allow_credentials": allow_creds,
                },
            )
    except urllib.error.HTTPError as err:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return ProbeResult(
            ok=False,
            status=err.code,
            latency_ms=round(elapsed, 1),
            detail={"error": err.reason},
        )
    except Exception as err:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return ProbeResult(
            ok=False,
            status=None,
            latency_ms=round(elapsed, 1),
            detail={"error": str(err)},
        )


def probe_chat(
    base_url: str,
    model: str,
    api_key: str | None = None,
    stream: bool = False,
    timeout: float = 60.0,
) -> ProbeResult:
    url = f"{normalize_base_url(base_url)}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
        "User-Agent": "openai-compat-probe/0.1",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": "Reply with OK"}],
            "max_tokens": 16,
            "stream": stream,
        }
    ).encode("utf-8")

    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if not stream:
                raw = resp.read().decode("utf-8", errors="replace")
                elapsed = (time.perf_counter() - t0) * 1000.0
                payload = json.loads(raw)
                choices = payload.get("choices", []) if isinstance(payload, dict) else []
                text = ""
                if choices and isinstance(choices[0], dict):
                    text = str(choices[0].get("message", {}).get("content", "")).strip()
                return ProbeResult(
                    ok=200 <= resp.status < 300,
                    status=resp.status,
                    latency_ms=round(elapsed, 1),
                    detail={"model": model, "stream": False, "reply": text[:120]},
                )

            ttft_ms: float | None = None
            chunks: list[str] = []
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = event.get("choices", []) if isinstance(event, dict) else []
                if not choices or not isinstance(choices[0], dict):
                    continue
                delta = choices[0].get("delta") or {}
                piece = delta.get("content") or delta.get("reasoning_content")
                if piece:
                    if ttft_ms is None:
                        ttft_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    chunks.append(str(piece))

            elapsed = (time.perf_counter() - t0) * 1000.0
            return ProbeResult(
                ok=200 <= resp.status < 300,
                status=resp.status,
                latency_ms=round(elapsed, 1),
                detail={
                    "model": model,
                    "stream": True,
                    "ttft_ms": ttft_ms,
                    "reply": "".join(chunks).strip()[:120],
                },
            )
    except urllib.error.HTTPError as err:
        elapsed = (time.perf_counter() - t0) * 1000.0
        err_body = err.read().decode("utf-8", errors="replace")[:300]
        return ProbeResult(
            ok=False,
            status=err.code,
            latency_ms=round(elapsed, 1),
            detail={"model": model, "error": err_body},
        )
    except Exception as err:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return ProbeResult(
            ok=False,
            status=None,
            latency_ms=round(elapsed, 1),
            detail={"model": model, "error": str(err)},
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Probe an OpenAI-compatible HTTP endpoint.")
    parser.add_argument("--base-url", required=True, help="API base URL (e.g. https://api.openai.com/v1)")
    parser.add_argument("--api-key", default=os.environ.get("OPENAI_API_KEY"), help="Bearer API key")
    parser.add_argument("--model", help="Optional model ID to test /chat/completions")
    parser.add_argument("--stream", action="store_true", help="Use SSE streaming when testing --model")
    parser.add_argument("--origin", default="https://example.com", help="Origin header for CORS check")
    parser.add_argument("--timeout", type=float, default=30.0, help="Request timeout in seconds")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report: dict[str, Any] = {
        "base_url": normalize_base_url(args.base_url),
        "models": probe_models(args.base_url, api_key=args.api_key, timeout=args.timeout).__dict__,
        "cors": probe_cors(args.base_url, origin=args.origin, timeout=min(args.timeout, 15.0)).__dict__,
    }
    if args.model:
        report["chat"] = probe_chat(
            args.base_url,
            model=args.model,
            api_key=args.api_key,
            stream=args.stream,
            timeout=args.timeout,
        ).__dict__

    print(json.dumps(report, indent=2, ensure_ascii=False))
    all_ok = report["models"]["ok"] and (not args.model or report["chat"]["ok"])
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
