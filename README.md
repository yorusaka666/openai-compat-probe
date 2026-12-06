# openai-compat-probe

Zero-dependency Python 3 CLI utility for checking any OpenAI-compatible HTTP endpoint:

- Lists available models via `GET /models` (anonymous or with Bearer token)
- Inspects browser CORS preflight headers (`OPTIONS /chat/completions`)
- Measures streaming time-to-first-token (TTFT) and total latency on `POST /chat/completions`

## Requirements

- Python 3.9+ (standard library only)

## Usage

Check `/models` and CORS headers without an API key:

```bash
python3 probe.py --base-url https://api.openai.com/v1
```

Test a live streaming completion and measure TTFT:

```bash
export OPENAI_API_KEY="sk-..."
python3 probe.py --base-url http://localhost:11434/v1 --model llama3.2 --stream
```

Options:

- `--base-url` (required): API base URL (with or without trailing `/v1`)
- `--api-key`: Bearer token (defaults to `OPENAI_API_KEY` environment variable)
- `--model`: Model ID to run a chat completion check against
- `--stream`: Measure streaming SSE TTFT instead of non-streaming latency
- `--origin`: Custom `Origin` header for CORS preflight check (default: `https://example.com`)
- `--timeout`: Request timeout in seconds (default: `30`)

## Tests

```bash
python3 -m unittest discover -s tests -v
```
