"""Deterministic, LLM-free text retrieval: TF-IDF + cosine with a security-terms synonym table.

Pure stdlib. The same input always gives the same ranking, so answers are reproducible and
auditable. Nothing here invents text; it only ranks documents that already exist.
"""
from __future__ import annotations

import math
import re
from collections import Counter

# Multi-word phrases normalised to one canonical token *before* tokenising.
PHRASES: dict[str, str] = {
    "multi factor": "mfa", "multifactor": "mfa", "two factor": "mfa", "2 factor": "mfa", "2fa": "mfa",
    "second factor": "mfa", "single sign on": "sso", "single sign-on": "sso",
    "role based access": "rbac", "least privilege": "leastpriv", "need to know": "leastpriv",
    "pen test": "pentest", "penetration test": "pentest", "penetration testing": "pentest",
    "at rest": "atrest", "in transit": "intransit", "disaster recovery": "dr",
    "business continuity": "bcp", "incident response": "incident", "security incident": "incident",
    "data breach": "breach", "background check": "bgv", "background checks": "bgv",
    "background screening": "bgv", "background verification": "bgv", "criminal check": "bgv",
    "code review": "peerreview", "peer review": "peerreview", "pull request": "peerreview",
    "change management": "change", "change control": "change", "third party": "vendor",
    "third-party": "vendor", "supplier": "vendor", "audit log": "logging", "audit trail": "logging",
    "security awareness": "training", "awareness training": "training", "anti virus": "malware",
    "anti-virus": "malware", "antivirus": "malware", "endpoint protection": "endpoint",
    "risk assessment": "risk", "vulnerability scan": "vuln", "vulnerability management": "vuln",
    "patch management": "patch", "security patch": "patch", "key management": "keymgmt",
    "off boarding": "offboarding", "off-boarding": "offboarding", "termination": "offboarding",
    "on boarding": "onboarding", "on-boarding": "onboarding",
}

# Single-word groups: every member maps to the first (canonical) token.
GROUPS: list[list[str]] = [
    ["mfa", "authenticator", "otp", "totp"],
    ["encrypt", "encryption", "encrypted", "cipher", "aes", "cryptographic", "cryptography", "crypto", "kms"],
    ["logging", "log", "logs", "cloudtrail", "siem", "audit", "auditable"],
    ["incident", "breach", "ir", "csirt", "playbook"],
    ["vendor", "subprocessor", "subcontractor", "supplier", "tprm"],
    ["backup", "backups", "restore", "recovery", "dr", "bcp", "resilience", "rpo", "rto"],
    ["vuln", "vulnerability", "vulnerabilities", "cve", "scanning", "scan", "remediation"],
    ["patch", "patching", "update", "updates"],
    ["policy", "policies", "standard", "standards", "procedure", "procedures", "governance"],
    ["training", "awareness", "education"],
    ["employee", "employees", "personnel", "staff", "workforce", "worker", "workers", "hire", "hiring"],
    ["bgv", "screening", "screened"],
    ["endpoint", "laptop", "laptops", "workstation", "workstations", "device", "devices", "malware", "edr"],
    ["access", "privilege", "privileged", "admin", "administrator", "administrators", "rbac", "leastpriv"],
    ["review", "reviewed", "recertification", "recertify", "recertified", "attestation", "entitlement", "entitlements"],
    ["offboarding", "deprovision", "deprovisioning", "revoke", "revoked", "leaver", "leavers", "terminated"],
    ["change", "release", "deployment", "deploy", "merge", "peerreview", "approval"],
    ["network", "firewall", "segmentation", "storage", "bucket", "buckets", "public"],
    ["risk", "risks", "threat", "threats"],
    ["monitoring", "monitor", "detection", "alerting", "alert", "alerts", "guardduty", "ids", "ips"],
    ["pentest", "pentesting", "redteam"],
    ["sso", "saml", "oidc", "idp", "okta"],
    ["audit", "internal", "management"],
    ["atrest", "database", "databases", "volume", "volumes", "disk"],
    ["intransit", "tls", "ssl", "https", "transport"],
    ["privacy", "gdpr", "dpdp", "pii", "personal"],
]

STOPWORDS = frozenset("""a an and are as at be been being but by can could did do does done for from had has have having how i if in into is
it its may might must no not of on or our shall should so such that the their them then there these they this those to
us was we were what when where which who whom why will with would you your yours please describe explain provide detail
details whether any all each other also than about over under between within across per via etc eg ie
perform performed operate operated often frequently new prior basis formal formally periodically periodic provided provides
conduct conducted use used using utilize utilized require requires required least define defined currently available
do does""".split())

# Words so common in this domain that they carry no topical signal on their own.
GENERIC = frozenset("""security information control controls organization organisation company ensure ensured implement implemented
maintain maintained established process processes practice practices measure measures ensureing appropriate regularly
documented documentation program programme system systems service services customer customers""".split())

_CANON: dict[str, str] = {}
for _g in GROUPS:
    for _w in _g:
        _CANON.setdefault(_w, _g[0])

PHRASES = {k.replace("-", " "): v for k, v in PHRASES.items()}
_PHRASE_RE = re.compile(r"(?<![a-z0-9])(?:" + "|".join(sorted((re.escape(p) for p in PHRASES), key=len, reverse=True)) + r")(?![a-z0-9])", re.I)
_TOKEN = re.compile(r"[a-z0-9]+")


def _stem(w: str) -> str:
    for suf, rep in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[: len(w) - len(suf)] + rep
            break
    return w[:-1] if w.endswith("e") and len(w) > 4 else w


def tokenize(text: str) -> list[str]:
    text = _PHRASE_RE.sub(lambda m: " " + PHRASES[m.group(0)] + " ", text.lower().replace("-", " "))
    out = []
    for raw in _TOKEN.findall(text):
        if raw in STOPWORDS or len(raw) < 2:
            continue
        w = _CANON.get(raw) or _CANON.get(_stem(raw)) or _stem(raw)
        out.append(_CANON.get(w, w))
    return out


class Index:
    """TF-IDF index over documents. `fields` per doc: list of (text, weight)."""

    def __init__(self, docs: list[list[tuple[str, float]]]):
        self.n = len(docs)
        self.tf: list[dict[str, float]] = []
        for fields in docs:
            c: dict[str, float] = {}
            for text, weight in fields:
                for t in tokenize(text):
                    c[t] = c.get(t, 0.0) + weight
            self.tf.append(c)
        df: Counter = Counter()
        for c in self.tf:
            df.update(c.keys())
        self.idf = {t: math.log((1 + self.n) / (1 + d)) + 1.0 for t, d in df.items()}
        self.vecs = [self._vec(c) for c in self.tf]

    def _vec(self, counts: dict[str, float]) -> dict[str, float]:
        v = {t: (1 + math.log(f)) * self.idf[t] * (0.35 if t in GENERIC else 1.0)
             for t, f in counts.items() if t in self.idf and f > 0}
        norm = math.sqrt(sum(x * x for x in v.values()))
        return {t: x / norm for t, x in v.items()} if norm else {}

    def query_terms(self, text: str) -> set[str]:
        return {t for t in tokenize(text) if t in self.idf and t not in GENERIC}

    def search(self, query: str, k: int = 5) -> list[tuple[int, float, set[str]]]:
        """Return [(doc index, score 0-1, shared informative terms)] best first. Ties break by index.

        score = mean of (a) cosine similarity of TF-IDF vectors and (b) coverage: the IDF-weighted share of the
        query's informative terms found in the document. Query words the corpus has never seen count against
        coverage, so a question about an unknown topic cannot score high on a single shared word.
        """
        toks = tokenize(query)
        qv = self._vec({t: float(f) for t, f in Counter(toks).items()})
        if not qv:
            return []
        unknown_idf = max(self.idf.values(), default=1.0)
        informative = {t for t in toks if t not in GENERIC}
        denom = sum(self.idf.get(t, unknown_idf) for t in informative) or 1.0
        scored = []
        for i, dv in enumerate(self.vecs):
            cos = sum(w * dv.get(t, 0.0) for t, w in qv.items())
            shared = informative & set(self.tf[i])
            if cos > 0 and shared:
                cov = sum(self.idf[t] for t in shared) / denom
                scored.append((i, round((cos + cov) / 2, 6), shared))
        scored.sort(key=lambda x: (-x[1], x[0]))
        return scored[:k]
