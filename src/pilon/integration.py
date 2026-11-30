"""Bridge typed SDK extractors to the existing Extract/Induct workflow."""
from .contracts import ExtractionResult, FactContract, Signal, canonical_json


def signal_from_record(record: dict, *, namespace: str = "default") -> Signal:
    """Preserve original text; additional source context participates in caching."""
    fields = {'id', 'namespace', 'source', 'category', 'role', 'text', 'product_id', 'variant_id'}
    known = {key: value for key, value in record.items() if key in fields}
    known.setdefault('namespace', namespace)
    extra = {key: value for key, value in record.items() if key not in fields}
    known['context'] = canonical_json(extra) if extra else ''
    return Signal.from_dict(known)


class LegacyExtractorAdapter:
    """Use an SDK extractor as ``loop.extraction.extract(extractor=...)``.

    A fact contract and effective extractor spec are explicit. Optional runtime
    supplies durable per-source execution. Existing publication checks still run.
    The legacy projection writes parent products; variants/conflicts require a
    caller that can represent them and are rejected here, never silently promoted.
    """
    def __init__(self, extractor, fact: FactContract, *, runtime=None, spec=None,
                 normalization_rules=None, namespace="default"):
        if runtime is not None and spec is None:
            raise ValueError('Durable extraction requires an ExtractorSpec')
        self.extractor = extractor
        self.fact = fact
        self.runtime = runtime
        self.spec = spec
        self.normalization_rules = normalization_rules
        self.namespace = namespace

    def __call__(self, candidate, record):
        if candidate['key'] != self.fact.key:
            raise ValueError('Adapter fact does not match the requested candidate')
        signal = signal_from_record(record, namespace=self.namespace)
        if signal.variant_id is not None or record.get('owner_type') == 'PRODUCTVARIANT':
            raise ValueError('Legacy projection does not support variant assignments')
        if self.runtime:
            result = self.runtime.run(signal, self.fact, self.extractor, spec=self.spec,
                                      normalization_rules=self.normalization_rules)
        else:
            result = self.extractor.extract(signal, self.fact)
        if not isinstance(result, ExtractionResult):
            raise ValueError('Extractor must return ExtractionResult')
        result = ExtractionResult.from_dict(ExtractionResult.model_dump(result, mode='json')).verify(signal, self.fact)
        if result.decision == 'unknown':
            return []
        if result.decision == 'conflict':
            raise ValueError('An unresolved source conflict cannot become a legacy assignment')
        if result.decision == 'absent':
            raise ValueError('Legacy projection requires an explicit negative-value mapping; absent is not a positive assignment')
        value = result.value if isinstance(result.value, str) else canonical_json(result.value)
        return [dict(label=self.fact.key, value=value, quote=p.quote, start=p.start,
                     end=p.end, product_id=p.product_id, record_id=p.record_id)
                for p in result.evidence]
