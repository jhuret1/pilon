"""Warm pilot overlay. Original campaign, request body, receipts and replay remain authoritative."""
from contextlib import ExitStack
from decimal import Decimal
import hashlib
import html
import json
from pathlib import Path
import sys
from threading import local
from unittest.mock import patch

from . import campaign
from .budget import BudgetExceeded, OpenRouterGateway, ProviderError, _json, _units


BASE, EXPANDED = 4096, 12288
STAGES = ('b1_single_pass', 'p0_semantic_review')
POLICY = dict(version=1, base_cap=BASE, expanded_cap=EXPANDED, max_expanded_attempts=1, expanded_post_timeout_s=180,
              cache_mode='warm', stages=list(STAGES), schema='explicit equivalent types on new P0 enum nodes',
              eligibility='Verified original paid failed receipt, complete input/output usage at exactly 4096, '
                          'matching key and no halt. New receipts additionally require finish_reason=length. '
                          'Older receipts did not retain finish_reason and are identified by their billing signature.')
NOTE = ("Le plafond de sortie est adaptatif pour B1 et P0. Chaque appel commence avec 4 096 jetons. "
        "Un échec facturé au plafond peut donner lieu à une seule tentative de 12 288 jetons. "
        "Le journal adaptive-policy.json distingue les reçus historiques, les réponses en cache et "
        "les nouvelles dépenses. Les coûts du rapport principal correspondent aux appels de cette exécution.")


def _wire_key(gateway, stage, messages, schema):
    metadata = _json(['pilon-openrouter-v1', stage, gateway.source_hash, gateway.prompt_version, gateway.tier])
    return hashlib.sha256(metadata.encode() + b'\0' + gateway._request_body(messages, schema)).hexdigest()


def _typed_schema(node):
    if isinstance(node, list):
        return [_typed_schema(x) for x in node]
    if not isinstance(node, dict):
        return node
    result = {k: _typed_schema(v) for k, v in node.items()}
    if 'enum' in result and 'type' not in result and all(v is None or isinstance(v, str) for v in result['enum']):
        result['type'] = ['string', 'null'] if None in result['enum'] else 'string'
    return result


class GuardedRunLedger(campaign.RunLedger):
    """Atomic no-resubmission guard inside the original gateway reservation transaction."""

    def __init__(self, path, cap_usd):
        super().__init__(path, cap_usd)
        self._active = local()
        with self._transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS adaptive_finish (id INTEGER PRIMARY KEY, reason TEXT NOT NULL)')

    def _cached(self, db, key, stage):
        answer = super()._cached(db, key, stage)
        if answer is None and db.execute('SELECT 1 FROM attempts WHERE cache_key=? LIMIT 1', (key,)).fetchone():
            raise ProviderError('Existing non-successful attempt. Automatic resubmission at this cap is blocked.')
        return answer

    def _reserve(self, *args):
        attempt, value = super()._reserve(*args)
        self._active.attempt = attempt
        if attempt is not None:
            # A crash before receiving the provider response remains explicit.
            with self._transaction() as db:
                db.execute('INSERT INTO adaptive_finish VALUES(?,?)', (attempt, 'unknown'))
        return attempt, value

    def record_finish(self, reason):
        with self._transaction() as db:
            db.execute('UPDATE adaptive_finish SET reason=? WHERE id=?', (reason, self._active.attempt))

    def inspect(self, *keys):
        with self._transaction(write=False) as db:
            halt = db.execute('SELECT halt FROM campaign WHERE id=1').fetchone()[0]
            result = []
            for key in keys:
                rows = db.execute('SELECT a.id,a.cache_key,a.stage,a.state,a.reserve,a.charge,a.billed,'
                                  'a.input_tokens,a.output_tokens,a.reasoning_tokens,a.error,a.price,'
                                  'f.reason AS finish FROM attempts a LEFT JOIN adaptive_finish f ON f.id=a.id '
                                  'WHERE a.cache_key=? ORDER BY a.id', (key,))
                result.append([dict(r) for r in rows])
        return halt, result


class _ObservedGateway(OpenRouterGateway):
    def _send(self, request):
        response = super()._send(request)
        if request.get_method() == 'POST':
            choices = response.get('choices')
            reason = None
            if isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict):
                reason = choices[0].get('finish_reason')
            self.ledger.record_finish('length' if reason == 'length' and 'error' not in response else 'other')
        return response


def _eligible(rows, gateway):
    if len(rows) != 1:
        return False
    r = rows[0]
    p = json.loads(r['price'])
    return (r['state'] == 'failed' and r['error'] == 'invalid or incomplete provider response'
            and r['finish'] in (None, 'length') and r['billed'] is not None
            and Decimal(r['billed']) > 0 and r['charge'] == _units(Decimal(r['billed']))
            and 0 <= r['charge'] <= r['reserve'] and type(r['input_tokens']) is int
            and 0 <= r['input_tokens'] <= p['max_input_tokens'] and r['output_tokens'] == BASE
            and (r['reasoning_tokens'] is None or 0 <= r['reasoning_tokens'] <= BASE)
            and p['max_output_tokens'] == BASE and p['model'] == gateway.model
            and p['endpoint'] == gateway.provider and p['source_hash'] == gateway.source_hash
            and p['prompt_version'] == gateway.prompt_version and p['tier'] == gateway.tier)


class AdaptiveGateway:
    @classmethod
    def make(cls, ledger, *, audit, **kwargs):
        if not isinstance(ledger, GuardedRunLedger):
            raise TypeError('Adaptive execution requires GuardedRunLedger.')
        if kwargs.get('max_output_tokens') != BASE or kwargs.get('cache_mode') != 'warm':
            raise ValueError('Adaptive pilot requires the original 4096-token warm configuration.')
        obj = cls()
        obj.base = _ObservedGateway(ledger, **kwargs)
        obj.high = _ObservedGateway(ledger, **dict(kwargs, max_output_tokens=EXPANDED))
        transport = obj.high._transport
        obj.high._transport = lambda request, timeout: transport(
            request, POLICY['expanded_post_timeout_s'] if request.get_method() == 'POST' else timeout)
        obj.ledger, obj.audit = ledger, audit
        return obj

    def chat(self, stage, messages, schema):
        if stage not in STAGES:
            raise ValueError('Stage outside adaptive pilot policy.')
        request_hash = campaign.manifest.identity([stage, messages, schema])
        base_key = _wire_key(self.base, stage, messages, schema)
        if stage == 'p0_semantic_review' and not self.ledger.inspect(base_key)[1][0]:
            schema = _typed_schema(schema)
            base_key = _wire_key(self.base, stage, messages, schema)
        high_key = _wire_key(self.high, stage, messages, schema)
        owned_before = set(self.ledger.ids)
        selected = BASE
        ok = False
        try:
            halt, (original, upgraded) = self.ledger.inspect(base_key, high_key)
            if halt:
                raise BudgetExceeded('Shared campaign ledger is halted.')
            if not original and upgraded:
                raise ProviderError('Expanded receipt has no original lineage.')
            if any(row['state'] == 'success' for row in original) or not original:
                try:
                    reply = self.base.chat(stage, messages, schema)
                except ProviderError:
                    halt, (original,) = self.ledger.inspect(base_key)
                    if halt or not _eligible(original, self.base):
                        raise
                else:
                    ok = True
                    return reply
            if not _eligible(original, self.base):
                raise ProviderError('Original receipt does not qualify for completion-cap escalation.')
            selected = EXPANDED
            # Standard body and native price reservation. GuardedRunLedger permits only a
            # cache hit or a first reservation on this cap, including racing submissions.
            reply = self.high.chat(stage, messages, schema)
            ok = True
            return reply
        finally:
            _, (original, upgraded) = self.ledger.inspect(base_key, high_key)
            ids = set(self.ledger.ids) - owned_before
            receipts = []
            for cap, group in ((BASE, original), (EXPANDED, upgraded)):
                for row in group:
                    receipts.append(dict({k: row[k] for k in ('id', 'cache_key', 'state', 'billed', 'charge',
                                         'reserve', 'input_tokens', 'output_tokens', 'reasoning_tokens', 'finish')},
                                         cap=cap, owned=row['id'] in ids))
            selected_rows = original if selected == BASE else upgraded
            success = next((r for r in reversed(selected_rows) if r['state'] == 'success'), {})
            def cost(owned):
                values = [r['billed'] for r in receipts if r['owned'] == owned]
                return str(sum((Decimal(v) for v in values), Decimal(0))) if None not in values else None
            self.audit(dict(stage=stage, request_sha256=request_hash, source_sha256=self.base.source_hash,
                            prompt_version=self.base.prompt_version, base_key=base_key, expanded_key=high_key,
                            selected_cap=selected, status='success' if ok else 'failed',
                            cache_hit=bool(ok and success and success['id'] not in ids),
                            prior_receipt_id=original[0]['id'] if original and selected == EXPANDED else None,
                            expanded_receipt_id=upgraded[-1]['id'] if upgraded else None,
                            receipts=receipts, incremental_billed_usd=cost(True), historical_billed_usd=cost(False)))


def _source_digest():
    return campaign.manifest.digest(Path(__file__))


def _report_note(directory, provenance):
    path = directory / 'report.json'
    if not path.is_file():
        return
    data = campaign.load(path)
    data['adaptive_output_policy'] = provenance
    data['caveats'].append(NOTE)
    campaign.save(path, data)
    path = directory / 'report.md'
    with path.open('a', encoding='utf-8') as stream:
        stream.write('\n\n' + NOTE + '\n')
    path = directory / 'report.html'
    doc = path.read_text(encoding='utf-8')
    path.write_text(doc.replace('</main>', '<p>' + html.escape(NOTE) + '</p></main>'), encoding='utf-8')


def run(args):
    if args.arm not in ('B1', 'P0') or args.cache_mode != 'warm' or args.max_output_tokens != BASE:
        raise ValueError('Use B1 or P0, warm replay and 4096 as the original output cap.')
    data = dict(version=1, arm=args.arm, policy=POLICY, implementation_sha256=_source_digest(), events=[])
    directory = None
    fresh_directory = campaign.fresh_directory
    def create(*a, **kw):
        nonlocal directory
        directory = fresh_directory(*a, **kw)
        campaign.save(directory / 'adaptive-policy.json', data)
        return directory
    def audit(event):
        data['events'].append(event)
        campaign.save(directory / 'adaptive-policy.json', data)
    def gateway(ledger, **kw):
        return AdaptiveGateway.make(ledger, audit=audit, **kw)
    try:
        with ExitStack() as stack:
            for name, value in (('RunLedger', GuardedRunLedger), ('OpenRouterGateway', gateway),
                                ('fresh_directory', create)):
                stack.enter_context(patch.object(campaign, name, value))
            return campaign.run(args)
    finally:
        if directory and (directory / 'run.json').is_file():
            meta = campaign.load(directory / 'run.json')
            meta['adaptive_policy_sha256'] = campaign.manifest.digest(directory / 'adaptive-policy.json')
            meta['adaptive_implementation_sha256'] = data['implementation_sha256']
            campaign.save(directory / 'run.json', meta)
            _report_note(directory, dict(policy=POLICY, adaptive_policy_sha256=meta['adaptive_policy_sha256'],
                                         implementation_sha256=data['implementation_sha256']))


def verify_sidecar(directory):
    data = campaign.load(directory / 'adaptive-policy.json')
    meta = campaign.load(directory / 'run.json')
    if (meta.get('adaptive_policy_sha256') != campaign.manifest.digest(directory / 'adaptive-policy.json')
            or data['implementation_sha256'] != _source_digest() or data['policy'] != POLICY
            or meta.get('adaptive_implementation_sha256') != data['implementation_sha256']
            or meta['config']['arm'] != data['arm']):
        raise ValueError('Adaptive policy, implementation or receipt sidecar changed.')
    return dict(arm=data['arm'], sha256=meta['adaptive_policy_sha256'],
                implementation_sha256=data['implementation_sha256'])


def main(argv=None):
    args = campaign.parser().parse_args(argv)
    try:
        if args.command == 'run':
            result = run(args)
        elif args.command == 'report':
            paths = [path.resolve() for path in args.run_dir]
            if len(set(paths)) != len(paths):
                raise ValueError('Duplicate run directory.')
            provenances = [verify_sidecar(p) for p in paths]
            rows = [r for p in paths for r in campaign.replay(p)]
            dest = campaign.fresh_directory(args.out, 'report')
            result = {k: str(v.resolve()) for k, v in campaign.export_report(rows, dest).items()}
            _report_note(dest, dict(policy=POLICY, runs=provenances))
        elif args.command == 'replay':
            verify_sidecar(args.run_dir)
            return campaign.main(argv)
        else:
            return campaign.main(argv)
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, ProviderError, OSError, RuntimeError, KeyError, ArithmeticError) as exc:
        print(f'Pilot halted: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
