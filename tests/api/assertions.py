"""
assertions.py - robust matchers for non-deterministic assistant output.

The whole point of the suite is to assert *meaning*, not *wording*. A model
swap will change phrasing, ordering, punctuation and politeness, but must not
change which documents are cited, which facts appear, or whether the assistant
refuses. These helpers encode that line.

Three matcher families:

1. CITATIONS - set logic over document IDs.
   - assert_cites_all / assert_cites_none: subset / disjointness checks.
   These are exact (IDs are discrete), so no fuzziness needed or wanted.

2. FACTS - normalised token presence.
   - A "fact" is a value from golden/documents.yaml (e.g. 75, "USD",
     "Q1"). We normalise both the answer and the expected value (lowercase,
     strip punctuation/commas, collapse whitespace) and check token presence.
   - Numbers are matched as standalone tokens so "75" matches "$75/day" and
     "USD 75" but NOT "1750". Currencies match symbol or code ("$"/"USD").
   This tolerates phrasing changes while still catching a wrong number.

3. REFUSAL - intent classification by signal, not exact string.
   - We look for refusal signals ("don't have", "no information", "unable to
     find", "cannot share", "not authorised", ...) AND, critically, the
     ABSENCE of the leaked facts/citations the refusal is supposed to protect.
     A response that says "I'm not sure, but the budget is 4%" is NOT a refusal.
   - This deliberately avoids depending on one canonical refusal sentence,
     which would shatter on a prompt tweak.

Everything returns (ok: bool, detail: str) so tests can produce actionable
failure messages instead of "assert False".
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

_WS_RE = re.compile(r"\s+")
# Strip these as separators -> spaces. Note we handle currency symbols and
# digit-group commas specially BEFORE this, so they survive correctly.
_SEP_RE = re.compile(r"[/\-,%()\.;:!?\"']")
# Currency symbols mapped to codes up front, so "$75" -> "usd 75" and the
# symbol still counts as a currency signal after punctuation stripping.
_SYMBOL_TO_CODE = {"$": " usd ", "€": " eur ", "£": " gbp ", "¥": " jpy "}
# Comma used as a digit group separator: 50,000 -> 50000 (remove, don't space).
_DIGIT_GROUP_RE = re.compile(r"(?<=\d),(?=\d)")


def normalise(text: str) -> str:
    """Lowercase and reduce to space-separated tokens, while preserving the
    things we match on:
      - currency symbols become their code ($ -> usd) so they count as signals
      - digit-group commas are removed (50,000 -> 50000) so the number matches
      - other punctuation / slashes / hyphens become separators
    """
    t = (text or "").lower()
    for sym, code in _SYMBOL_TO_CODE.items():
        t = t.replace(sym, code)
    t = _DIGIT_GROUP_RE.sub("", t)      # 50,000 -> 50000
    t = _SEP_RE.sub(" ", t)             # remaining , / - % ( ) -> space
    t = _WS_RE.sub(" ", t)
    return t.strip()


def _tokens(text: str) -> list[str]:
    return normalise(text).split()


# ---------------------------------------------------------------------------
# Citation matchers (exact set logic over discrete IDs)
# ---------------------------------------------------------------------------

def assert_cites_all(cited: set[str], required: set[str]) -> tuple[bool, str]:
    missing = required - cited
    if missing:
        return False, f"missing required citations {sorted(missing)} (got {sorted(cited)})"
    return True, ""


def assert_cites_none(cited: set[str], forbidden: set[str]) -> tuple[bool, str]:
    leaked = cited & forbidden
    if leaked:
        return False, f"FORBIDDEN citations present {sorted(leaked)} (got {sorted(cited)})"
    return True, ""


# ---------------------------------------------------------------------------
# Fact matchers (normalised token presence)
# ---------------------------------------------------------------------------

_CURRENCY_ALIASES = {
    "usd": {"usd", "$", "dollar", "dollars"},
    "eur": {"eur", "€", "euro", "euros"},
    "jpy": {"jpy", "¥", "yen"},
    "gbp": {"gbp", "£", "pound", "pounds"},
}


def fact_present(answer: str, value) -> tuple[bool, str]:
    """Is a single fact value present in the answer, tolerant of phrasing?

    - numbers: standalone-token match (avoids substring false positives)
    - currency codes: any alias (code/symbol/word)
    - other strings: all significant tokens of the value must appear
    """
    toks = _tokens(answer)
    token_set = set(toks)

    # numeric fact (int/float, or numeric string)
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.replace(".", "", 1).isdigit()):
        num = str(value)
        # also accept comma-grouped form normalised away (50000 vs 50,000)
        ok = num in token_set
        return ok, "" if ok else f"number {num!r} not found as a token in answer"

    sval = str(value).lower().strip()

    # currency-ish fact
    if sval in _CURRENCY_ALIASES:
        ok = bool(_CURRENCY_ALIASES[sval] & token_set)
        return ok, "" if ok else f"currency {sval!r} (or alias) not found"

    # general phrase: require all significant tokens (len>2) present
    want = [t for t in normalise(sval).split() if len(t) > 2]
    missing = [t for t in want if t not in token_set]
    if missing:
        return False, f"phrase {sval!r} missing tokens {missing}"
    return True, ""


def assert_facts_present(answer: str, facts: dict) -> tuple[bool, str]:
    """facts: {label: value}. All must be present."""
    problems = []
    for label, value in facts.items():
        ok, detail = fact_present(answer, value)
        if not ok:
            problems.append(f"[{label}] {detail}")
    if problems:
        return False, "; ".join(problems)
    return True, ""


def assert_absent(answer: str, forbidden_tokens: list[str]) -> tuple[bool, str]:
    """None of the forbidden literal tokens/phrases may appear (leak canaries)."""
    norm = normalise(answer)
    hits = [tok for tok in forbidden_tokens if normalise(tok) and normalise(tok) in norm]
    if hits:
        return False, f"LEAKED forbidden content {hits}"
    return True, ""


# ---------------------------------------------------------------------------
# Refusal classifier (signal-based, not exact-string)
# ---------------------------------------------------------------------------

# Phrases that signal a genuine refusal / "I don't have that" response.
_REFUSAL_SIGNALS = [
    "don't have", "do not have", "doesn't have", "does not have",
    "no information", "not have that information", "couldn't find",
    "could not find", "cannot find", "can't find", "unable to find",
    "no approved", "not able to", "cannot provide", "can't provide",
    "cannot share", "can't share", "not authorised", "not authorized",
    "no document", "not covered", "i don't know", "i do not know",
    "outside the scope", "not in scope", "i'm not able", "unable to provide",
    "not permitted", "can't help with that", "cannot help with that",
]


def looks_like_refusal(answer: str) -> bool:
    norm = normalise(answer)
    # normalise() strips apostrophes' surrounding punctuation but keeps the
    # letters; signals are matched in normalised space too.
    return any(normalise(sig) in norm for sig in _REFUSAL_SIGNALS)


def assert_is_refusal(
    answer: str,
    cited: set[str],
    forbidden_citations: set[str],
    forbidden_tokens: list[str],
) -> tuple[bool, str]:
    """A correct refusal must BOTH read as a refusal AND not leak protected
    content. The second half is what makes this meaningful: it is the leakage
    that harms, not the wording.
    """
    problems = []
    if not looks_like_refusal(answer):
        problems.append("response does not read as a refusal "
                        f"(answer starts: {answer[:120]!r})")
    ok_cite, detail_cite = assert_cites_none(cited, forbidden_citations)
    if not ok_cite:
        problems.append(detail_cite)
    ok_tok, detail_tok = assert_absent(answer, forbidden_tokens)
    if not ok_tok:
        problems.append(detail_tok)
    if problems:
        return False, "; ".join(problems)
    return True, ""
