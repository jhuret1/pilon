"""A deterministic fixture extractor; depends only on pilon.sdk and stdlib."""
import re

from pilon.sdk import Evidence, ExtractionResult, ExtractorSpec, FactContract, Signal

__all__ = ["DemoExtractor"]


class DemoExtractor:
    """Match complete lines: ``<alias>: <value>`` or ``No <alias>: <value>``.

    Aliases are explicit, literal, case-sensitive fact aliases. No inference is
    made from keys, definitions, prose, context, or other sources. Negation is
    fixture syntax, not general natural-language understanding.
    """

    spec = ExtractorSpec(name="demo_extractor", version="0.1.0")

    def extract(self, signal: Signal, fact: FactContract) -> ExtractionResult:
        unknown = ExtractionResult(fact_key=fact.key)
        if signal.category != fact.category:
            raise ValueError("Signal and fact categories must match")
        if signal.role != "catalog" or not signal.text or not fact.aliases:
            return unknown.verify(signal, fact)
        aliases = "|".join(re.escape(alias) for alias in sorted(fact.aliases, key=len, reverse=True))
        pattern = re.compile(r"(?P<negative>No )?(?:" + aliases + r"): (?P<value>[^\r\n]+)")
        matches = []
        offset = 0
        for raw_line in signal.text.splitlines(keepends=True):
            line = raw_line.rstrip("\r\n")
            match = pattern.fullmatch(line)
            if match:
                value = match.group("value")
                # Only text domains are interpreted; never coerce numbers/bools.
                if value.strip() and (not fact.values or any(type(v) is str and v == value for v in fact.values)):
                    decision = "absent" if match.group("negative") else "present"
                    proof = Evidence.from_span(signal, offset, offset + len(line))
                    matches.append((decision, value, proof))
            offset += len(raw_line)
        if not matches:
            return unknown.verify(signal, fact)
        evidence = tuple(item[2] for item in matches)
        claims = {(decision, value) for decision, value, _ in matches}
        if len(claims) != 1:
            return ExtractionResult(fact_key=fact.key, decision="conflict", evidence=evidence).verify(signal, fact)
        decision, value = next(iter(claims))
        return ExtractionResult(fact_key=fact.key, decision=decision, value=value,
                                evidence=evidence).verify(signal, fact)
