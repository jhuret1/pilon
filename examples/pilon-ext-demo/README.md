# PILON independent extractor example

`pilon-ext-demo` is a separately installable distribution. Its package imports
only Python's standard library and `pilon.sdk`; it does not import PILON's legacy
runtime or internal modules. The `demo_extractor` entry point in `pilon.plugins`
resolves to the **class** `pilon_ext_demo:DemoExtractor`. `load_plugin` returns
that class without constructing it; call the returned factory yourself.

## Install and run from this checkout

Use Python 3.11 or newer. From the `pilon-community` repository root, with your
chosen virtual environment active, run these commands (PowerShell or POSIX):

```console
python -m pip install -e ".[dev,net]"
python -m pip install ./examples/pilon-ext-demo
python -m pilon_ext_demo
python -c "from pilon.sdk import list_plugins; print(list_plugins())"
python -c "import json; from pilon.sdk import load_plugin; from pilon.testing import verify_extractor_v1; report = verify_extractor_v1(load_plugin('demo_extractor')); print(json.dumps(report.to_dict(), indent=2)); raise SystemExit(0 if report.passed else 1)"
python -m pytest tests/test_sdk_testing.py tests/test_sdk_net.py -q
```

The first command installs the local SDK before resolving the demo dependency
`pilon-discovery>=0.4.0a1,<0.5`. Installing dependencies can contact the package
index; the demo and tests make no external API calls. The `net` extra is needed
only for HTTP helper tests, not for the extractor. The installed demo prints a
`present` result with value `16-inch` and a verified source citation.

To build the independent wheel and install it without resolving dependencies
again, use the same environment after the installation above:

```console
python -m pip wheel --no-deps --wheel-dir ./examples/pilon-ext-demo/dist ./examples/pilon-ext-demo
python -m pip install --no-deps --force-reinstall ./examples/pilon-ext-demo/dist/pilon_ext_demo-0.1.0-py3-none-any.whl
python -m pilon_ext_demo
```

The installation test builds a real wheel offline in a temporary directory,
installs it into a fresh target, removes its copied source tree, and starts an
isolated Python subprocess outside the repository. It checks installed metadata,
entry-point discovery, the uncalled class factory, contract conformity, and a
grounded extraction. It uses the test environment's installed SDK; separate main
packaging CI is responsible for testing installation of the PILON base wheel.

## Narrow, explicit fixture behavior

Construct a fact with `aliases=("Laptop size",)`. Matching is case-sensitive and
requires a complete line. Alias text is escaped literally, including punctuation.

| Source line(s) | Demo result |
| --- | --- |
| `Laptop size: 16-inch` | `present`, value `16-inch` |
| `No Laptop size: 16-inch` | `absent`, value `16-inch` |
| The same positive line twice | `present`, both source occurrences cited |
| A positive and negative line for the same value | `conflict`, both cited |
| Two different supported values | `conflict`, both cited |
| Empty source, missing alias, blank value, or unrecognized prose | `unknown` |
| Demand or external source | `unknown` |

The optional `No ` prefix is a deliberately defined fixture grammar. It does not
handle arbitrary negation, questions, product prose, or linguistic entailment.
The extractor does not derive aliases from a fact's key or definition and does
not inspect `context`. Claims are restricted to catalog sources. Catalog sources
need a `product_id` under the SDK contract.

Values are literal nonblank strings. An empty `FactContract.values` allows any
such string; a nonempty domain accepts only exact string members. Numeric and
boolean domain values are never coerced. Unsupported lines are ignored, including
values outside the domain. Multiple supported distinct values conservatively
produce `conflict`, even for facts allowing multiple values. This is intentionally
small example behavior, not a general catalog extraction policy.

Quotes preserve original case, whitespace, CRLF position, and Unicode. Offsets
are Python Unicode code-point offsets `[start, end)` into the unchanged text,
not UTF-8 byte offsets. Each citation uses `Evidence.from_span` and is revalidated
against the source. `semantic_status` stays `not_independently_verified`.

## Contract conformity versus semantic quality

`verify_extractor_v1(factory, cases=None)` returns an immutable
`ConformanceReport`, with `contract_version="1.0"`, `suite="pilon.extractor.v1"`,
`suite_version="1.0"`, `.passed`, `.checks`, `.failures`, and `.to_dict()`.
Each check has `name`, `passed`, and `detail`; failures do not include raw plugin
exception payloads. An empty supplied suite fails instead of passing vacuously.

The default fixtures include labels, negation, empty/missing content, Unicode,
repeated source lines, demand and external roles. They do **not** prescribe what
an arbitrary extractor must understand. Always returning a valid `unknown` can
pass. The suite validates immutable inputs, source/context preservation, result
shape, fact/domain/role rules, and every returned citation's identity, ownership,
document hash, quote and offsets. It repeats fact calls on one extractor and one
source, without requiring deterministic output or collapsing repeated fact keys.
The example's expected decisions are tested separately as fixture-specific tests.

Supply custom cases when your plugin needs its own source format:

```python
from pilon.sdk import FactContract, Signal, load_plugin
from pilon.testing import ExtractorCase, verify_extractor_v1

source = Signal(id="fixture", source="local", category="laptops", role="catalog",
                product_id="sku-1", text="Laptop size: 16-inch")
fact = FactContract(key="size", definition="Literal laptop size", category="laptops",
                    aliases=("Laptop size",), values=("16-inch", "14-inch"))
report = verify_extractor_v1(load_plugin("demo_extractor"), cases=[
    ExtractorCase(name="own-fixture", signal=source, facts=(fact, fact)),
])
assert report.passed, report.to_dict()
```

The report's `semantic_status="not_evaluated"` is deliberate. Passing establishes
neither extraction accuracy nor completeness, production readiness, entailment,
or security. It cannot cover unexercised behaviors, detect mutations undone before
return, stop a hanging plugin, or isolate side effects. Installed plugins are
trusted Python code. Use representative labelled cases and a separate semantic
evaluation for quality claims.

## Optional HTTP utility

This utility is separate from the demo extractor. `pilon.net` imports without
HTTP dependencies; constructing `HttpClient` requires the `net` extra. Its public
API is asynchronous and returns an `httpx.Response` for a 2xx response:

```python
import asyncio
import httpx
from pilon.net import HttpClient, RetryPolicy

async def main():
    # An injected transport keeps this example entirely offline.
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"ok": True}))
    async with HttpClient(transport=transport, policy=RetryPolicy(max_attempts=3)) as client:
        response = await client.get("https://example.test/fixture")
        assert response.json() == {"ok": True}

asyncio.run(main())
```

`request(method, url, *, headers=None, params=None, json=None, content=None)`,
`get(url, **kwargs)`, and `post(url, **kwargs)` are awaited. Close the client with
`async with` or `await client.aclose()`. Reuse it only within one event loop.

The defaults allow three total attempts, a 30-second total deadline, a 10-second
per-operation timeout, exponential waits starting at 0.25 seconds capped at two
seconds, and a maximum accepted `Retry-After` of ten seconds. Attempts must be
between 1 and 10; time settings are finite and at most 300 seconds. The total
deadline covers response reading and retry waits. Only GET and HEAD retry
timeout/network failures or status 408, 429, 500, 502, 503, or 504. POST and every
other allowed method get one attempt, even with an `Idempotency-Key` header.

`Retry-After` accepts delta-seconds and HTTP dates. If a valid server wait exceeds
its cap or the remaining deadline, the helper fails instead of retrying early.
Invalid headers use the normal backoff. Redirects fail without following their
destination. Environment proxies/netrc are disabled; URL credentials are rejected
and authorization headers are supplied explicitly per call. `HttpError` exposes
only `code`, `attempts`, and `status_code`, without request URLs, headers, bodies,
or underlying transport exceptions. Successful responses still contain normal
HTTPX request metadata, so callers should handle them appropriately.

The helper is not a URL allowlist, response size limit, rate limiter, or HTTP
cache. It does not retry application-level JSON errors. Injected transports must
cooperate with asyncio cancellation and implement no independent retries: a
blocking or cancellation-suppressing transport cannot obey the deadline. Caller
cancellation propagates. HTTPX's individual timeouts are inactivity limits; the
outer asyncio deadline supplies the total operation budget. See the upstream
[HTTPX timeout](https://www.python-httpx.org/advanced/timeouts/) and
[transport](https://www.python-httpx.org/advanced/transports/) documentation.
