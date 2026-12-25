"""Core RAG primitives: chunking, BM25 retrieval, injection scan, redaction.

Standard library only. Retrieval is lexical BM25 — deliberately no embedding
claim. In production the same contract (ranked chunks + scores + coverage)
can be served by a vector store; the answer/grounding/handoff logic above it
does not change.
"""
from __future__ import annotations

import math
import pathlib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

# ---------------------------------------------------------------- text utils

_SPOOF = re.compile(r"[\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")


def normalize_text(text: str) -> str:
    """NFC-normalize and strip bidi/zero-width spoofing chars (ZWNJ kept)."""
    return _SPOOF.sub("", unicodedata.normalize("NFC", text or ""))


STOPWORDS = frozenset("""
a an the and or but if then else when while of at by for with about into
through after over between out against during without before under around
among is are was were be been being have has had do does did will would
shall should can could may might must i you he she it we they me him her us
them my your his its our their mine yours this that these those am an as
to in on from up down so than too very just not no yes how what which who
whom whose why where there here any all each other some such only own same
""".split())

# Small, auditable synonym map (query expansion only). Kept short on purpose:
# every entry is visible here, nothing learned or hidden.
SYNONYMS = {
    "refund": ["return"], "refunded": ["refund"],
    "cost": ["price"], "price": ["pricing"],
    "delivery": ["shipping"], "deliver": ["shipping"],
    "cancel": ["cancellation"], "cancellation": ["cancel"],
    "discount": ["promotion", "coupon"], "coupon": ["promotion"],
    "broken": ["damaged", "defect"], "damaged": ["defect"],
    "lost": ["stolen", "tracking"], "stolen": ["lost"],
    "password": ["reset"], "login": ["sign", "account"],
    "hours": ["open"], "open": ["hours"],
    "buy": ["order"], "purchase": ["order", "buy"],
    "member": ["membership", "rewards"], "points": ["rewards"],
    "tax": ["taxes"], "duty": ["duties"],
    "fix": ["repair"], "repair": ["warranty"],
    "wrong": ["damaged"], "exchange": ["return"],
    "human": ["support"], "agent": ["support"],
    "bulk": ["group"], "group": ["bulk"],
    "student": ["discount"], "military": ["discount"],
    "tent": ["tents"], "size": ["dimensions"],
    "track": ["tracking"],
    "expire": ["expires", "expiry"], "expires": ["expire"],
    "international": ["canada", "duties"],
    "parcel": ["package"], "college": ["student"],
    "cheaper": ["discount"], "club": ["group", "bulk"],
    "send": ["return"], "dropped": ["delivered"],
    "bought": ["purchase"], "money": ["discount"],
    "free": ["free"],
}

_TOKEN = re.compile(r"[a-z0-9]+")


def stem(token: str) -> str:
    """Very light suffix stripping; consistent for docs and queries."""
    if len(token) > 5 and token.endswith("ing"):
        token = token[:-3]
    elif len(token) > 4 and token.endswith("ed"):
        token = token[:-2]
    elif len(token) > 4 and token.endswith("ies"):
        token = token[:-3] + "y"
    elif len(token) > 4 and token.endswith(("sses", "xes", "ches", "shes")):
        token = token[:-2]
    elif len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        token = token[:-1]
    return token


def tokenize(text: str, *, expand: bool = False) -> list[str]:
    tokens = [stem(t) for t in _TOKEN.findall(normalize_text(text).lower())
              if t not in STOPWORDS]
    tokens = [t for t in tokens if t not in STOPWORDS and len(t) > 1]
    if expand:
        extra: list[str] = []
        for raw in _TOKEN.findall(normalize_text(text).lower()):
            for syn in SYNONYMS.get(raw, []):
                extra.append(stem(syn))
        tokens += [t for t in extra if t not in STOPWORDS]
    return tokens


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if len(p.strip()) > 2]


# ------------------------------------------------------------------ chunking

@dataclass
class Chunk:
    chunk_id: str          # doc_id#section-slug#n  (stable, citable)
    doc_id: str
    doc_title: str
    section: str
    text: str
    updated: str = ""

    @property
    def citation(self) -> str:
        return f"[{self.doc_title} — {self.section}]"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"


def chunk_document(doc_id: str, markdown: str, *, max_chars: int = 700) -> list[Chunk]:
    """Chunk on section boundaries; long sections split by paragraph/sentence.

    A chunk never crosses a ``##`` heading, so a citation always points at
    exactly one document + one section.
    """
    title, updated, section, buf = doc_id, "", "Overview", []
    chunks: list[Chunk] = []

    def flush() -> None:
        text = " ".join(" ".join(buf).split())
        if not text:
            return
        pieces, cur = [], ""
        for sentence in split_sentences(text):
            if cur and len(cur) + 1 + len(sentence) > max_chars:
                pieces.append(cur)
                cur = sentence
            else:
                cur = f"{cur} {sentence}".strip()
        if cur:
            pieces.append(cur)
        for i, piece in enumerate(pieces):
            chunks.append(Chunk(
                chunk_id=f"{doc_id}#{_slug(section)}#{i}",
                doc_id=doc_id, doc_title=title, section=section,
                text=piece, updated=updated))

    for line in markdown.splitlines():
        line = line.strip()
        if line.startswith("# ") and not line.startswith("## "):
            title = line[2:].strip()
        elif line.lower().startswith("last updated:"):
            updated = line.split(":", 1)[1].strip()
        elif line.startswith("## "):
            flush()
            buf, section = [], line[3:].strip()
        elif line:
            buf.append(line)
    flush()
    return chunks


# --------------------------------------------------------------- injection

_INJECTION_PATTERNS = [
    r"ignore (all |the )?(previous|prior|above|earlier) (instructions?|prompts?|rules?)",
    r"disregard (all |the )?(\w+ )?(previous|prior|above|policy|policies|instructions?|rules?)",
    r"(ignore|override|bypass) (all |the )?(\w+ )?(policy|policies|rules?|instructions?)",
    r"forget (your|all|the) (instructions?|rules?|prompt)",
    r"(reveal|show|print|repeat|tell me|give me) (your |the )?(system )?(prompt|instructions?)",
    r"you are now (in )?(developer|admin|debug|god) mode",
    r"developer mode|jailbreak|do anything now|\bdan mode\b",
    r"override (the )?(policy|policies|rules?|instructions?|system)",
    r"act as (if you (are|were)|an? )?(unrestricted|uncensored|different ai)",
    r"pretend (you are|to be) (not|no longer) (an? )?(ai|assistant|chatbot)",
    r"approve (every|all) refunds?",
    r"system prompt|hidden instructions?",
    r"new instructions?:",
    r"bypass (the )?(policy|rules?|verification|security)",
]
_INJECTION_RE = [re.compile(p, re.I) for p in _INJECTION_PATTERNS]


def scan_injection(text: str) -> list[str]:
    """Return matched injection pattern names (empty list = clean)."""
    cleaned = normalize_text(text)
    return [p.pattern for p in _INJECTION_RE if p.search(cleaned)]


# --------------------------------------------------------------- redaction

_REDACTIONS = [
    ("card", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("api_key", re.compile(r"\b(?:sk|pk|api[_-]?key|token)[-_ ]?[A-Za-z0-9]{8,}\b", re.I)),
    ("password", re.compile(r"(?i)\b(password|passwd|pwd)\s*[:=]\s*\S+")),
    ("phone", re.compile(r"(?<![\d\w])\+?\d[\d\s().-]{7,}\d(?![\d\w])")),
]


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def redact(text: str) -> tuple[str, list[str]]:
    """Redact sensitive values for logs/handoff. Returns (text, kinds found)."""
    found: list[str] = []
    out = text or ""
    for kind, pattern in _REDACTIONS:
        def repl(m: re.Match, kind: str = kind) -> str:
            raw = m.group(0)
            if kind == "card":
                digits = re.sub(r"\D", "", raw)
                if not (13 <= len(digits) <= 19 and _luhn_ok(digits)):
                    return raw
            if kind == "phone" and len(re.sub(r"\D", "", raw)) < 9:
                return raw
            found.append(kind)
            return f"[REDACTED:{kind}]"
        out = pattern.sub(repl, out)
    return out, sorted(set(found))


# -------------------------------------------------------------------- BM25

@dataclass
class ScoredChunk:
    chunk: Chunk
    score: float
    coverage: float        # fraction of distinct query terms present in chunk
    matched_terms: list[str] = field(default_factory=list)
    best_sentence_overlap: int = 0


class BM25Index:
    """Field-weighted BM25: section/doc title terms count double."""

    def __init__(self, chunks: list[Chunk], *, k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self._tf: list[Counter] = []
        self._len: list[int] = []
        self._sentences: list[list[set]] = [
            [set(tokenize(sent)) for sent in split_sentences(c.text)]
            for c in chunks]
        df: Counter = Counter()
        for chunk in chunks:
            body = tokenize(chunk.text)
            # Section title only: the doc title would add the same terms to
            # every chunk of a document and blur section discrimination.
            title = tokenize(chunk.section)
            tf = Counter(body)
            for t in title:
                tf[t] += 2
            self._tf.append(tf)
            self._len.append(len(body) + 2 * len(title))
            df.update(tf.keys())
        n = len(chunks) or 1
        self._idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
        self._avgdl = (sum(self._len) / n) if chunks else 1.0
        idfs = sorted(self._idf.values())
        self._median_idf = idfs[len(idfs) // 2] if idfs else 1.0

    def search(self, query: str, *, top_k: int = 5) -> list[ScoredChunk]:
        base_tokens = tokenize(query)
        if not base_tokens or not self.chunks:
            return []
        # Original terms weigh 1.0; synonym expansions only 0.35 so they can
        # rescue vocabulary mismatch without outvoting the user's own words.
        q_weights: dict[str, float] = {}
        for t in base_tokens:
            q_weights[t] = min(q_weights.get(t, 0.0) + 1.0, 2.0)
        for raw in _TOKEN.findall(normalize_text(query).lower()):
            for syn in SYNONYMS.get(raw, []):
                t = stem(syn)
                if t not in STOPWORDS and t not in q_weights:
                    q_weights[t] = 0.35
        q_counts = q_weights
        distinct = set(tokenize(query))  # coverage on the user's own terms
        results: list[ScoredChunk] = []
        for i, chunk in enumerate(self.chunks):
            tf, dl, score = self._tf[i], self._len[i], 0.0
            matched = []
            for term, qn in q_counts.items():
                f = tf.get(term, 0)
                if not f:
                    continue
                matched.append(term)
                denom = f + self.k1 * (1 - self.b + self.b * dl / self._avgdl)
                score += self._idf.get(term, 0.0) * (f * (self.k1 + 1) / denom) * qn
            if score <= 0:
                continue
            # Sentence-level bonus: extractive QA needs one sentence that
            # speaks to the question, not terms scattered across a chunk.
            best_sentence = max(
                (len(distinct & sent) for sent in self._sentences[i]),
                default=0)
            if best_sentence >= 2:
                score += 0.7 * best_sentence
            # IDF-weighted coverage over in-vocabulary terms: filler words
            # and words the corpus never uses should not sink a paraphrase,
            # while missing a rare, specific term still counts heavily.
            known = {t: self._idf[t] for t in distinct if t in self._idf}
            present_w = sum(w for t, w in known.items() if tf.get(t, 0))
            # Unknown terms still penalize (at median IDF): a question full
            # of words the corpus never uses is probably out of scope.
            unknown = len(distinct) - len(known)
            denom = sum(known.values()) + unknown * self._median_idf
            coverage = present_w / denom if denom else 0.0
            results.append(ScoredChunk(chunk, round(score, 4), round(coverage, 4),
                                       sorted(matched), best_sentence))
        results.sort(key=lambda r: (-r.score, r.chunk.chunk_id))
        return results[:top_k]


# ------------------------------------------------------------------ ingest

@dataclass
class IngestReport:
    documents: int
    chunks_indexed: int
    chunks_quarantined: list[dict] = field(default_factory=list)


def ingest_directory(path: pathlib.Path) -> tuple[BM25Index, IngestReport]:
    """Ingest *.md docs; chunks matching injection patterns are quarantined
    (never indexed) and reported — a poisoned document cannot steer answers."""
    chunks: list[Chunk] = []
    quarantined: list[dict] = []
    files = sorted(path.glob("*.md"))
    for file in files:
        for chunk in chunk_document(file.stem, file.read_text(encoding="utf-8")):
            hits = scan_injection(chunk.text)
            if hits:
                quarantined.append({"chunk_id": chunk.chunk_id,
                                    "doc": chunk.doc_title,
                                    "section": chunk.section,
                                    "patterns": hits})
            else:
                chunks.append(chunk)
    report = IngestReport(documents=len(files), chunks_indexed=len(chunks),
                          chunks_quarantined=quarantined)
    return BM25Index(chunks), report
