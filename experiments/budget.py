"""Shared, crash-durable budget for the experiment's text-only OpenRouter calls.

All workers in a campaign must use the same local SQLite file. Opening an
existing ledger may lower its cap. No reservation expires. A crash retains its
full exposure, including across restarts. Replay reads only successful calls.
Use a dedicated Standard credits key without separately billed BYOK providers.
"""
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.request import Request

from pilon.providers import (
    BudgetExceeded, ProviderError, _MAX_RESPONSE_BYTES, _json_loads, _pairs,
    _reject_constant, _transport,
)


ROOT = "https://openrouter.ai/api/v1"
MILLION = Decimal(1_000_000)
SCALE = Decimal(1_000_000_000)  # integer nanodollars, commitments rounded up
TIER_PRICES = {"cheap": (Decimal("0.25"), Decimal(1)), "strong": (Decimal(1), Decimal(4))}
_SLUG = r"[a-z0-9][a-z0-9_.-]*"


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ProviderError("Missing or unsupported numeric billing field.")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ProviderError("Invalid billing field.") from None
    if not number.is_finite() or number < 0 or number > 1_000_000:
        raise ProviderError("Billing field is outside supported bounds.")
    return number


def _units(amount, rounding=ROUND_CEILING):
    return int((amount * SCALE).to_integral_value(rounding=rounding))


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _tokens(value):
    return type(value) is int and 0 <= value <= 2**31 - 1


class BudgetLedger:
    """Aggregate billed charges and holds atomically across threads/processes."""

    def __init__(self, path, cap_usd=7):
        amount = _number(cap_usd)
        if amount > 7:
            raise BudgetExceeded("The campaign inference cap is at most 7 USD.")
        if str(path) == ":memory:":
            raise ValueError("A persistent campaign ledger path is required.")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        cap = _units(amount, ROUND_FLOOR)
        with self._transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS campaign (id INTEGER PRIMARY KEY CHECK(id=1), "
                       "cap INTEGER NOT NULL, halt TEXT)")
            db.execute("INSERT INTO campaign(id,cap) VALUES(1,?) ON CONFLICT(id) DO UPDATE "
                       "SET cap=MIN(campaign.cap, excluded.cap)", (cap,))
            db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                id INTEGER PRIMARY KEY, cache_key TEXT NOT NULL, stage TEXT NOT NULL,
                mode TEXT NOT NULL, state TEXT NOT NULL, reserve INTEGER NOT NULL,
                price TEXT NOT NULL, started REAL NOT NULL, retry_of INTEGER,
                billed TEXT, charge INTEGER, elapsed REAL, input_tokens INTEGER,
                output_tokens INTEGER, reasoning_tokens INTEGER, error TEXT, result TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS attempts_key ON attempts(cache_key,id)")
            db.execute("CREATE TABLE IF NOT EXISTS cache_hits "
                       "(attempt_id INTEGER NOT NULL, stage TEXT NOT NULL, seen REAL NOT NULL)")

    @contextmanager
    def _transaction(self, *, write=True):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()  # SQLite rolls back any uncommitted transaction

    def _cached(self, db, key, stage):
        found = db.execute("SELECT id,result FROM attempts WHERE cache_key=? AND state='success' "
                           "ORDER BY id DESC LIMIT 1", (key,)).fetchone()
        if found is not None:
            value = _json_loads(found["result"])
            db.execute("INSERT INTO cache_hits VALUES(?,?,?)", (found["id"], stage, time.time()))
            return value

    def _warm_hit(self, key, stage):
        with self._transaction() as db:
            return self._cached(db, key, stage)

    def _reserve(self, key, stage, mode, reserve, price):
        with self._transaction() as db:
            if mode == "warm":
                cached = self._cached(db, key, stage)
                if cached is not None:
                    return None, cached
            cap, halt = db.execute("SELECT cap,halt FROM campaign").fetchone()
            if halt:
                raise BudgetExceeded(f"Campaign halted: {halt}.")
            prior = db.execute("SELECT id,state FROM attempts WHERE cache_key=? "
                               "ORDER BY id DESC LIMIT 1", (key,)).fetchone()
            if prior and prior["state"] == "inflight":
                raise BudgetExceeded("Identical request already has an outstanding reservation.")
            committed = db.execute("SELECT COALESCE(SUM(COALESCE(charge,reserve)),0) FROM attempts").fetchone()[0]
            if committed + reserve > cap:
                raise BudgetExceeded("Worst-case cost exceeds remaining campaign credit.")
            retry = prior["id"] if prior and prior["state"] == "failed" else None
            row = db.execute("""INSERT INTO attempts(cache_key,stage,mode,state,reserve,price,started,retry_of)
                VALUES(?,?,?,'inflight',?,?,?,?)""", (key, stage, mode, reserve, _json(price), time.time(), retry))
            return row.lastrowid, None

    def _finish(self, attempt, billed, tokens, elapsed, result, error, halt):
        with self._transaction() as db:
            row = db.execute("SELECT reserve FROM attempts WHERE id=? AND state='inflight'", (attempt,)).fetchone()
            if row is None:
                raise RuntimeError("Attempt already settled or missing.")
            charge = _units(billed) if billed is not None else None
            if billed is not None and billed > Decimal(row["reserve"])/SCALE:
                halt = "provider charge exceeded the reservation"
            if halt:
                db.execute("UPDATE campaign SET halt=COALESCE(halt,?) WHERE id=1", (halt,))
                result, error = None, halt
            state = "failed" if error else "success"
            db.execute("""UPDATE attempts SET state=?, billed=?, charge=?, input_tokens=?, output_tokens=?,
                reasoning_tokens=?, elapsed=?, result=?, error=? WHERE id=?""",
                (state, None if billed is None else str(billed), charge, *tokens, elapsed,
                 None if result is None else _json(result), error, attempt))
        return halt

    def receipts(self):
        """Redacted per-attempt provenance, priced bounds, timing and billing."""
        with self._transaction(write=False) as db:
            rows = db.execute("""SELECT id,cache_key,stage,mode,state,price,started,retry_of,reserve,billed,
                input_tokens,output_tokens,reasoning_tokens,elapsed,error FROM attempts ORDER BY id""")
            return [dict(dict(row), price=json.loads(row["price"]), reserve_usd=row["reserve"]/int(SCALE))
                    for row in rows]

    def report(self):
        with self._transaction(write=False) as db:
            cap, halt = db.execute("SELECT cap,halt FROM campaign").fetchone()
            rows = list(db.execute("SELECT stage,mode,state,reserve,charge,billed,input_tokens,output_tokens,"
                                   "reasoning_tokens,retry_of,elapsed FROM attempts"))
            hits = list(db.execute("SELECT stage FROM cache_hits"))

        def summarize(group, hit_count):
            unknown = [row for row in group if row["billed"] is None]
            known = sum((Decimal(row["billed"]) for row in group if row["billed"] is not None), Decimal(0))
            committed = sum(row["reserve"] if row["charge"] is None else row["charge"] for row in group)
            elapsed = sorted(row["elapsed"] for row in group if row["elapsed"] is not None)
            return dict(
                attempts=len(group), cache_hits=hit_count, retries=sum(row["retry_of"] is not None for row in group),
                cold_attempts=sum(row["mode"] == "cold" for row in group),
                warm_attempts=sum(row["mode"] == "warm" for row in group),
                inflight_calls=sum(row["state"] == "inflight" for row in group),
                inflight_reserved_usd=sum(row["reserve"] for row in group if row["state"] == "inflight")/int(SCALE),
                failed_calls=sum(row["state"] == "failed" for row in group),
                unknown_cost_calls=len(unknown), known_billed_usd=float(known),
                billed_usd=None if unknown else float(known), committed_usd=committed/int(SCALE),
                unknown_reserved_usd=sum(row["reserve"] for row in unknown)/int(SCALE),
                token_reported_calls=sum(row["input_tokens"] is not None and row["output_tokens"] is not None
                                         for row in group),
                input_tokens=sum(row["input_tokens"] or 0 for row in group),
                output_tokens=sum(row["output_tokens"] or 0 for row in group),
                reasoning_tokens=sum(row["reasoning_tokens"] or 0 for row in group),
                p50_latency_s=elapsed[math.ceil(0.50*len(elapsed))-1] if elapsed else None,
                p95_latency_s=elapsed[math.ceil(0.95*len(elapsed))-1] if elapsed else None)

        totals = summarize(rows, len(hits))
        stages = {row["stage"] for row in rows}
        by_stage = {s: summarize([r for r in rows if r["stage"] == s], sum(h["stage"] == s for h in hits))
                    for s in sorted(stages)}
        by_cache_mode = {mode: summarize([r for r in rows if r["mode"] == mode], len(hits) if mode == "warm" else 0)
                         for mode in ("cold", "warm")}
        cap_usd = cap/int(SCALE)
        return dict(totals, cap_usd=cap_usd, remaining_usd=max(0, cap_usd-totals["committed_usd"]),
                    halted=bool(halt), halt_reason=halt, by_stage=by_stage, by_cache_mode=by_cache_mode)


class OpenRouterGateway:
    """Pinned, text-only structured chat. Inject a single-attempt transport for offline tests."""

    def __init__(self, ledger, *, model, provider, tier, source_hash, prompt_version,
                 max_output_tokens=1024, cache_mode="warm", transport=None):
        if (not isinstance(model, str) or not re.fullmatch(_SLUG + "/" + _SLUG, model)
                or model.startswith("openrouter/") or model.endswith("-latest")):
            raise ValueError("Supply the canonical author/model slug.")
        if not isinstance(provider, str) or not re.fullmatch(_SLUG + "(?:/" + _SLUG + ")*", provider):
            raise ValueError("Supply a concrete endpoint routing tag.")
        if tier not in TIER_PRICES or cache_mode not in ("cold", "warm"):
            raise ValueError("Unknown budget tier or cache mode.")
        if not isinstance(source_hash, str) or not re.fullmatch("[a-f0-9]{64}", source_hash):
            raise ValueError("source_hash must be the lowercase SHA-256 digest of the source.")
        if not isinstance(prompt_version, str) or not prompt_version.strip():
            raise ValueError("A prompt version is required.")
        if not _tokens(max_output_tokens) or max_output_tokens == 0:
            raise ValueError("A positive completion token cap is required.")
        self.ledger, self.model, self.provider, self.tier = ledger, model, provider, tier
        self.source_hash, self.prompt_version = source_hash, prompt_version
        self.max_output_tokens, self.cache_mode = max_output_tokens, cache_mode
        self._transport = _transport if transport is None else transport

    def _send(self, request):
        try:
            status, raw = self._transport(request, 60)
            if type(status) is not int or status != 200 or not isinstance(raw, bytes) or len(raw) > _MAX_RESPONSE_BYTES:
                raise ValueError
            response = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_float=Decimal,
                                  parse_constant=_reject_constant)
            if not isinstance(response, dict):
                raise ValueError
            return response
        except Exception:
            raise ProviderError("No verifiable provider response.") from None

    def _public(self, route):
        data = self._send(Request(ROOT + route, headers={"Accept": "application/json"})).get("data")
        if not isinstance(data, dict):
            raise ProviderError("Missing public model or endpoint metadata.")
        return data

    def verify(self):
        """Fetch current canonical identity, pinned endpoint prices and token limits, without auth."""
        model = self._public("/model/" + self.model)
        if model.get("canonical_slug") != self.model or not isinstance(model.get("id"), str):
            raise ProviderError("No exact canonical model match.")
        catalog = self._public("/models/" + self.model + "/endpoints")
        if catalog.get("id") not in (self.model, model["id"]) or not isinstance(catalog.get("endpoints"), list):
            raise ProviderError("Model endpoint catalog mismatch.")
        matches = []
        for endpoint in catalog["endpoints"]:
            tag = endpoint.get("tag") if isinstance(endpoint, dict) else None
            if not isinstance(tag, str):
                raise ProviderError("Missing endpoint routing tag.")
            # A base provider tag can match every variant on OpenRouter.
            if tag == self.provider or ("/" not in self.provider and tag.startswith(self.provider + "/")):
                matches.append(endpoint)
        if len(matches) != 1 or matches[0]["tag"] != self.provider:
            raise ProviderError("No unambiguous exact endpoint match.")
        endpoint = matches[0]
        name, params = endpoint.get("provider_name"), endpoint.get("supported_parameters")
        if (not isinstance(name, str) or not name or not isinstance(params, list)
                or not all(p in params for p in ("structured_outputs", "max_tokens", "temperature"))):
            raise ProviderError("Endpoint lacks verified structured chat support.")
        prices = endpoint.get("pricing")
        if not isinstance(prices, dict):
            raise ProviderError("Missing endpoint pricing.")
        rates = {field: _number(value) for field, value in prices.items()}
        pin, pout = rates.get("prompt"), rates.get("completion")
        cin, cout = TIER_PRICES[self.tier]
        if (not pin or not pout or pin*MILLION > cin or pout*MILLION > cout):
            raise ProviderError("Missing, zero or over-tier token prices.")
        for field, rate in rates.items():
            if field in ("prompt", "completion") or rate == 0:
                continue
            if field == "input_cache_read" and rate <= pin:
                continue
            raise ProviderError("Endpoint has an unsupported additional charge.")
        context = endpoint.get("context_length")
        prompt_cap, output_cap = endpoint.get("max_prompt_tokens"), endpoint.get("max_completion_tokens")
        prompt_cap = context if prompt_cap is None else prompt_cap
        output_cap = context if output_cap is None else output_cap
        if (not all(_tokens(n) and n > 0 for n in (context, prompt_cap, output_cap))
                or self.max_output_tokens > min(context, output_cap)):
            raise ProviderError("Missing or incompatible verified token limits.")
        return dict(model=self.model, model_id=model["id"], endpoint=self.provider, provider_name=name,
                    tier=self.tier, rates_usd_per_unit={k: str(v) for k, v in rates.items()},
                    max_input_tokens=min(context, prompt_cap), max_output_tokens=self.max_output_tokens,
                    price_ceiling_per_million=[str(cin), str(cout)], checked_at=time.time())

    def _request_body(self, messages, schema):
        if (not isinstance(messages, list) or not messages or not isinstance(schema, dict)
                or schema.get("type") != "object"):
            raise ProviderError("Expected text messages and an object JSON schema.")
        for message in messages:
            if (not isinstance(message, dict) or set(message) != {"role", "content"}
                    or message["role"] not in ("system", "developer", "user", "assistant")
                    or not isinstance(message["content"], str)):
                raise ProviderError("Only role and text content are supported.")
        pin, pout = TIER_PRICES[self.tier]
        routing = dict(only=[self.provider], order=[self.provider], allow_fallbacks=False,
                       require_parameters=True, max_price=dict(prompt=float(pin), completion=float(pout), request=0))
        body = dict(model=self.model, provider=routing, messages=messages, temperature=0, max_tokens=self.max_output_tokens,
                    stream=False, response_format=dict(type="json_schema", json_schema=dict(
                        name="pilon_response", strict=True, schema=schema)))
        try:
            wire = _json(body).encode("utf-8")
        except (ValueError, TypeError, RecursionError):
            raise ProviderError("Invalid JSON request.") from None
        if len(wire) > 2_000_000:
            raise BudgetExceeded("Request exceeds the local two-megabyte input limit.")
        return wire

    def chat(self, stage, messages, schema):
        if not isinstance(stage, str) or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", stage):
            raise ValueError("Supply a short stage identifier.")
        wire = self._request_body(messages, schema)
        metadata = _json(["pilon-openrouter-v1", stage, self.source_hash, self.prompt_version, self.tier])
        key = hashlib.sha256(metadata.encode("utf-8") + b"\0" + wire).hexdigest()
        if self.cache_mode == "warm":
            cached = self.ledger._warm_hit(key, stage)
            if cached is not None:
                return cached
        secret = os.environ.get("OPENROUTER_API_KEY")
        if not secret or not re.fullmatch(r"[!-~]+", secret):
            raise ProviderError("Missing or invalid OPENROUTER_API_KEY.")
        price = self.verify()
        # Reserve the full advertised endpoint input limit. Message bytes are an
        # estimate and cannot bound provider-added schema/template tokens.
        pin, pout = TIER_PRICES[self.tier]
        reserve = _units((pin*price["max_input_tokens"] + pout*self.max_output_tokens)/MILLION)
        price.update(source_hash=self.source_hash, prompt_version=self.prompt_version)
        request = Request(ROOT + "/chat/completions", data=wire, method="POST",
                          headers={"Authorization": "Bearer " + secret, "Content-Type": "application/json",
                                   "Accept": "application/json"})
        attempt, cached = self.ledger._reserve(key, stage, self.cache_mode, reserve, price)
        if attempt is None:
            return cached
        started = time.monotonic()
        billed, result = None, None
        error, halt = "interrupted or invalid provider response", "completion or billing unknown"
        tokens = (None, None, None)
        try:
            response = self._send(request)
            usage = response.get("usage")
            if not isinstance(usage, dict) or usage.get("is_byok") is not False:
                raise ProviderError("Missing Standard credit usage.")
            billed = _number(usage.get("cost"))
            prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
            details = usage.get("completion_tokens_details")
            reasoning = details.get("reasoning_tokens") if isinstance(details, dict) else None
            if (not _tokens(prompt) or not _tokens(completion) or (details is not None and not isinstance(details, dict))
                    or (reasoning is not None and not _tokens(reasoning))):
                raise ProviderError("Incomplete token accounting.")
            tokens = (prompt, completion, reasoning)
            if (prompt > price["max_input_tokens"] or completion > self.max_output_tokens
                    or (reasoning is not None and reasoning > completion)):
                halt = "reported tokens exceeded a verified bound"
                raise ProviderError("Reported tokens exceeded a verified bound.")
            if (response.get("model") not in (self.model, price["model_id"])
                    or response.get("provider") not in (self.provider, price["provider_name"])):
                halt = "provider or model identity mismatch"
                raise ProviderError("Provider or model identity mismatch.")
            rates = price["rates_usd_per_unit"]
            verified_cost = Decimal(rates["prompt"])*prompt + Decimal(rates["completion"])*completion
            if _units(billed) > _units(verified_cost):
                halt = "charge exceeds verified pricing for reported tokens"
                raise ProviderError("Unmatched provider charge.")
            choices = response.get("choices")
            halt = "unverified completion status"
            if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
                raise ProviderError("Missing completion.")
            finish = choices[0].get("finish_reason")
            if finish not in ("stop", "length", "content_filter", "tool_calls", "function_call", "error"):
                raise ProviderError("Unknown provider finish reason.")
            halt = None  # A known billed truncation/refusal can be retried under a fresh reservation.
            if "error" in response or finish != "stop":
                raise ProviderError("Missing, refused or incomplete completion.")
            message = choices[0].get("message")
            if (not isinstance(message, dict) or message.get("role", "assistant") != "assistant"
                    or message.get("refusal") or message.get("tool_calls") or message.get("function_call")
                    or not isinstance(message.get("content"), str)):
                raise ProviderError("Completion did not return plain JSON content.")
            result = _json_loads(message["content"])
            if not isinstance(result, dict):
                raise ProviderError("Completion must be a JSON object.")
            error = None
        except (ValueError, RecursionError, ProviderError):
            result, error = None, "invalid or incomplete provider response"
        finally:
            stop = self.ledger._finish(attempt, billed, tokens, time.monotonic()-started, result, error, halt)
        if stop:
            raise BudgetExceeded(f"Campaign halted: {stop}.")
        if error:
            raise ProviderError(error)
        return result
