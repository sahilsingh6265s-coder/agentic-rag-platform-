"""Conservative checks for extractive policy answers."""

import re

CITATION = re.compile(r"\[[^\[\]\r\n]+#chunk-\d+\]")


def evidence_units(text: str) -> list[str]:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    units = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", line).strip()
        if line and not line.startswith("#"):
            units.extend(re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", line))
    return units


def normalize(text: str) -> str:
    return " ".join(text.replace("**", "").replace("`", "").casefold().split()).rstrip(".!?")


def verify_answer(answer: str, evidence: dict[str, str], *, attribute_uncited: bool = True) -> dict:
    if set(CITATION.findall(answer)) - evidence.keys():
        raise RuntimeError("LLM returned a citation that was not present in the retrieved context.")
    indexed = {token: {normalize(unit) for unit in evidence_units(text)} for token, text in evidence.items()}
    accepted = []
    unsupported = 0
    for unit in evidence_units(answer):
        explicit = list(dict.fromkeys(CITATION.findall(unit)))
        claim = CITATION.sub("", unit).strip()
        if not claim:
            continue
        # An uncited exact excerpt can be attributed to the particular chunk containing it.
        candidates = explicit or (evidence if attribute_uncited else ())
        matching = [token for token in candidates if normalize(claim) in indexed[token]]
        if not matching or (explicit and matching != explicit):
            unsupported += 1
            continue
        accepted.append({"claim": claim, "citations": explicit or matching[:1]})
    return {"claims": accepted, "unsupported_claims_removed": unsupported}
