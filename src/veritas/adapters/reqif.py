"""
ReqIF ingestion (ARCHITECTURE §21.2).

"Where exactly does this live? DOORS? Polarion? Cameo?" — the answer is that
VERITAS does not integrate with those tools one at a time. It integrates with
**ReqIF (OMG Requirements Interchange Format)**, which every one of them already
exports and imports, because the automotive and aerospace industries forced them
to. IBM DOORS/DOORS Next, Siemens Polarion, PTC Codebeamer, Dassault, Jama and
Cameo all speak it.

That choice is the whole enterprise-integration strategy in one decision:
integrate with the *standard the incumbents were compelled to support*, not with
the incumbents. It is also the same move Claim IR makes one layer up — be the
neutral format their customers ask them to emit (§16.4).

This module is a real ReqIF 1.2 reader: it parses SPEC-OBJECTS, resolves
attribute definitions, and yields (id, text, attributes) tuples. It does not
attempt to be a ReqIF *writer*: findings go back as SARIF or as a ReqIF-compatible
`veritas:finding` attribute payload, which round-trips through the tools without
requiring VERITAS to own the requirement record.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

NS = {
    "reqif": "http://www.omg.org/spec/ReqIF/20110401/reqif.xsd",
    "xhtml": "http://www.w3.org/1999/xhtml",
}


class UnsafeXMLError(ValueError):
    """A ReqIF input declared a DTD. Refused before parsing."""


def _parse_xml_no_dtd(path: "str | Path") -> "ET.ElementTree":
    """Parse XML with document type definitions explicitly refused.

    ReqIF files arrive from external tools -- untrusted input. XML with a DTD is
    the vector for both XXE (``<!ENTITY x SYSTEM "file:///etc/passwd">`` -> file
    disclosure / SSRF) and the billion-laughs entity-expansion DoS. CPython's
    stdlib ElementTree happens to disable external-entity resolution by default,
    so these are currently blocked -- but relying on an *incidental default* for
    a security property is exactly the kind of unstated assumption this project
    exists to make explicit. A future interpreter change, or a switch to a
    different parser, could silently re-open the hole.

    This makes the safety an enforced invariant instead: an expat parser with a
    ``StartDoctypeDeclHandler`` raises the moment a ``<!DOCTYPE>`` is seen, so a
    malicious document is rejected before any entity is defined, let alone
    expanded. No third-party dependency (defusedxml) is added -- that would break
    the zero-dependency runtime; stdlib expat's own hook is sufficient.

    Pinned by test_reqif_rejects_xxe and test_reqif_rejects_billion_laughs.
    """
    from xml.parsers import expat

    path = Path(path)
    data = path.read_bytes()

    # First, a fast structural refusal: expat with a doctype hook. This catches
    # the DTD before ElementTree ever sees it.
    scanner = expat.ParserCreate()

    def _forbid_dtd(name, sysid, pubid, has_internal_subset):
        raise UnsafeXMLError(
            f"ReqIF input {path.name!r} declares a DTD (<!DOCTYPE {name}>); "
            f"DTDs are refused because they are the vector for XXE and "
            f"entity-expansion attacks. Supply DTD-free XML."
        )

    scanner.StartDoctypeDeclHandler = _forbid_dtd
    try:
        scanner.Parse(data, True)
    except expat.ExpatError:
        # Malformed XML: let ElementTree produce the canonical ParseError below,
        # so callers see one consistent error type for bad (non-malicious) XML.
        pass
    # Safe to hand to ElementTree now: no DTD survived the scan above.
    return ET.ElementTree(ET.fromstring(data.decode("utf-8", errors="replace")))


@dataclass
class Requirement:
    identifier: str
    text: str
    attributes: Dict[str, str] = field(default_factory=dict)
    long_name: str = ""

    @property
    def sentences(self) -> List[str]:
        """Split into candidate statements. Conservative: a sentence boundary is
        a period followed by whitespace and a capital, so "250 MPa." mid-clause
        does not split."""
        parts = re.split(r"(?<=[.;])\s+(?=[A-Z(])", self.text.strip())
        return [p.strip() for p in parts if p.strip()]


def _text_of(node: Optional[ET.Element]) -> str:
    if node is None:
        return ""
    return " ".join("".join(node.itertext()).split())


def parse_reqif(path: str | Path) -> List[Requirement]:
    """Parse a ReqIF 1.x file into requirements.

    Robust to the two things every real ReqIF file does: XHTML-wrapped values,
    and attribute definitions referenced by ref rather than inlined.
    """
    root = _parse_xml_no_dtd(path).getroot()
    # Namespaces are handled structurally by `_local()`, which strips any
    # `{uri}` prefix from every tag, so the parser is namespace-agnostic by
    # construction. `_detect_ns` was called here and its result thrown away --
    # a dead assignment that implied a namespace-aware path which does not
    # exist. Removed. If namespace-qualified matching is ever needed, it must be
    # wired through `_local`, not reintroduced as an unused local.

    # attribute definition id -> long name
    defs: Dict[str, str] = {}
    for d in root.iter():
        tag = _local(d.tag)
        if tag.startswith("ATTRIBUTE-DEFINITION-"):
            ident = d.get("IDENTIFIER")
            if ident:
                defs[ident] = d.get("LONG-NAME") or ident

    out: List[Requirement] = []
    for so in root.iter():
        if _local(so.tag) != "SPEC-OBJECT":
            continue
        ident = so.get("IDENTIFIER") or ""
        attrs: Dict[str, str] = {}
        for val in so.iter():
            lt = _local(val.tag)
            if not lt.startswith("ATTRIBUTE-VALUE-"):
                continue
            ref = None
            for r in val.iter():
                if _local(r.tag).startswith("ATTRIBUTE-DEFINITION-") and (r.text or "").strip():
                    ref = (r.text or "").strip()
                    break
            name = defs.get(ref or "", ref or lt)
            if lt == "ATTRIBUTE-VALUE-XHTML":
                body = None
                for c in val.iter():
                    if _local(c.tag) == "THE-VALUE":
                        body = c
                        break
                attrs[name] = _text_of(body)
            else:
                v = val.get("THE-VALUE")
                if v is None:
                    for c in val.iter():
                        if _local(c.tag) == "THE-VALUE":
                            v = _text_of(c)
                            break
                attrs[name] = v or ""
        text = _pick_text(attrs)
        out.append(Requirement(ident, text, attrs, so.get("LONG-NAME") or ""))
    return out


_TEXT_KEYS = ("ReqIF.Text", "Text", "Description", "Object Text", "Requirement Text", "Specification")


def _pick_text(attrs: Dict[str, str]) -> str:
    for k in _TEXT_KEYS:
        for a, v in attrs.items():
            if a.strip().lower() == k.lower() and v.strip():
                return v.strip()
    # Fall back to the longest non-empty attribute — deterministic tie-break by key.
    best = ""
    for a in sorted(attrs):
        if len(attrs[a]) > len(best):
            best = attrs[a]
    return best.strip()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _detect_ns(root: ET.Element) -> str:
    """Deprecated: namespace handling is structural via `_local()`.

    Kept as a no-op shim only so any out-of-tree caller does not break on
    upgrade; it is not used internally. Returns the root namespace URI if a
    caller genuinely wants it, but nothing in VERITAS consumes the result.
    """
    if root.tag.startswith("{"):
        return root.tag[1:].split("}")[0]
    return ""


# --------------------------------------------------------------------------
# Finding payload (round-trips through the incumbent tools)
# --------------------------------------------------------------------------


def finding_attribute(cert_dicts: List[Dict[str, Any]]) -> Dict[str, str]:
    """Render findings as a single ReqIF string attribute.

    Written as a *string* attribute rather than a custom type on purpose: a
    string attribute survives every ReqIF round-trip in every tool. Owning the
    requirement record is not the goal; being visible inside it is.
    """
    lines = []
    for c in cert_dicts:
        lines.append(f"[{c['verdict']}/{c['assurance']}] {c.get('rendered', '')} :: {c.get('reading', '')}")
    return {"veritas.findings": "\n".join(lines), "veritas.checked": "true"}


SAMPLE_REQIF = """<?xml version="1.0" encoding="UTF-8"?>
<REQ-IF xmlns="http://www.omg.org/spec/ReqIF/20110401/reqif.xsd">
  <CORE-CONTENT><REQ-IF-CONTENT>
    <SPEC-TYPES>
      <SPEC-OBJECT-TYPE IDENTIFIER="T1" LONG-NAME="Requirement">
        <SPEC-ATTRIBUTES>
          <ATTRIBUTE-DEFINITION-XHTML IDENTIFIER="AD-TEXT" LONG-NAME="ReqIF.Text"/>
        </SPEC-ATTRIBUTES>
      </SPEC-OBJECT-TYPE>
    </SPEC-TYPES>
    <SPEC-OBJECTS>
      <SPEC-OBJECT IDENTIFIER="REQ-001" LONG-NAME="Beam strength">
        <VALUES>
          <ATTRIBUTE-VALUE-XHTML>
            <DEFINITION><ATTRIBUTE-DEFINITION-XHTML-REF>AD-TEXT</ATTRIBUTE-DEFINITION-XHTML-REF></DEFINITION>
            <THE-VALUE><xhtml:div xmlns:xhtml="http://www.w3.org/1999/xhtml">The yield strength of Beam 42 shall be at least 250 MPa.</xhtml:div></THE-VALUE>
          </ATTRIBUTE-VALUE-XHTML>
        </VALUES>
      </SPEC-OBJECT>
      <SPEC-OBJECT IDENTIFIER="REQ-002" LONG-NAME="Beam load">
        <VALUES>
          <ATTRIBUTE-VALUE-XHTML>
            <DEFINITION><ATTRIBUTE-DEFINITION-XHTML-REF>AD-TEXT</ATTRIBUTE-DEFINITION-XHTML-REF></DEFINITION>
            <THE-VALUE><xhtml:div xmlns:xhtml="http://www.w3.org/1999/xhtml">The yield strength of Beam 42 shall not exceed 200 MPa.</xhtml:div></THE-VALUE>
          </ATTRIBUTE-VALUE-XHTML>
        </VALUES>
      </SPEC-OBJECT>
    </SPEC-OBJECTS>
  </REQ-IF-CONTENT></CORE-CONTENT>
</REQ-IF>
"""
