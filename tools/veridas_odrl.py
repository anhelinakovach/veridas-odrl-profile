import json
from datetime import timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from urllib.request import urlopen
import hashlib

import pyshacl
from pyld import jsonld
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF, RDFS, SH, XSD

ROOT = Path(__file__).resolve().parent.parent
VERIDAS = Namespace("https://w3id.org/veridas/ns#")
ODRL = Namespace("http://www.w3.org/ns/odrl/2/")
PROFILE_IRI = "https://w3id.org/veridas/odrl-profile"
CACHE = ROOT / ".cache" / "odrl"
POE = "https://raw.githubusercontent.com/w3c/poe/944ab42f8f1440cecaa4f57ebc13018312b00c6b/"
ODRL_REPO = "https://raw.githubusercontent.com/w3c/odrl/912607fcca547be67ad7a03728d7d7245d6ea4dc/"
# Files of the W3C ODRL repositories that validation reads, pinned by commit and SHA-256.
ODRL_FILES = {
    "ODRL22.ttl": (POE + "vocab/ODRL22.ttl", "c22a8b8548f18a5c2c1d6e8d79d7801aa073b96b5559c23f0e692074b26a26a5"),
    "odrl-shapes.ttl": (POE + "semantics/shacl/shapesv2.ttl", "6c521e80750370cae155ac915d2465a9fa4a21cc61cfc5e43f77205d6bd1c0b8"),
    "odrl-core-profile-22.ttl": (ODRL_REPO + "core-profile/odrl-core-profile-22.ttl",
                                 "362a5919715b41dd67d6e777b3ef3fe4836b72c375c5ef3a444bb6a88fc2cb04"),
}
RULE_LINKS = (ODRL.permission, ODRL.prohibition, ODRL.obligation)

LOCAL_CONTEXTS = {
    "http://www.w3.org/ns/odrl.jsonld": ROOT / "tools" / "contexts" / "odrl.jsonld",
    PROFILE_IRI + "/context.jsonld": ROOT / "vocab" / "context.jsonld",
}


def document_loader(url, options=None):
    path = LOCAL_CONTEXTS.get(url)
    if path is None:
        raise jsonld.JsonLdError("context not available offline", "loading document failed", {"url": url})
    return {"contentType": "application/ld+json", "contextUrl": None, "documentUrl": url,
            "document": json.loads(path.read_text())}


def load_profile():
    graph = Graph()
    graph.parse(ROOT / "vocab" / "veridas-profile.ttl", format="turtle")
    return graph


def load_shapes():
    graph = Graph()
    graph.parse(ROOT / "vocab" / "shapes.ttl", format="turtle")
    return graph


def load_policy(path):
    document = json.loads(Path(path).read_text())
    nquads = jsonld.to_rdf(document, {"format": "application/n-quads", "documentLoader": document_loader})
    graph = Graph()
    graph.parse(data=nquads, format="nt")
    return graph


def _turtle(path):
    graph = Graph()
    graph.parse(path, format="turtle")
    return graph


def odrl_file(name):
    """Path of a pinned ODRL file, downloaded once into the cache and checked against its digest."""
    url, digest = ODRL_FILES[name]
    path = CACHE / name
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        with urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("unexpected content of " + url)
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return path


@lru_cache(maxsize=None)
def odrl_vocabulary():
    return _turtle(odrl_file("ODRL22.ttl"))


@lru_cache(maxsize=None)
def odrl_shapes():
    return _turtle(odrl_file("odrl-shapes.ttl"))


def _sub_properties(root):
    vocabulary, found, pending = odrl_vocabulary(), set(), [root]
    while pending:
        for sub in vocabulary.subjects(RDFS.subPropertyOf, pending.pop()):
            if sub not in found:
                found.add(sub)
                pending.append(sub)
    return frozenset(found)


@lru_cache(maxsize=None)
def function_properties():
    return _sub_properties(ODRL.function)


@lru_cache(maxsize=None)
def shared_properties():
    return frozenset({ODRL.action}) | _sub_properties(ODRL.relation) | function_properties()


def expand_compact(policy_graph):
    """Expands the shared properties of a compact policy into its rules (ODRL Information Model, Compact Policy)."""
    expanded = Graph()
    expanded += policy_graph
    policies = {s for link in RULE_LINKS for s in expanded.subjects(link, None)}
    for policy in policies:
        rules = [rule for link in RULE_LINKS for rule in expanded.objects(policy, link)]
        for prop in shared_properties():
            for value in list(expanded.objects(policy, prop)):
                for rule in rules:
                    expanded.add((rule, prop, value))
                expanded.remove((policy, prop, value))
    for permission in set(expanded.objects(None, ODRL.permission)):
        for duty in expanded.objects(permission, ODRL.duty):
            if not any((duty, prop, None) in expanded for prop in function_properties()):
                for prop in function_properties():
                    for value in expanded.objects(permission, prop):
                        expanded.add((duty, prop, value))
    return expanded


def _hierarchy():
    graph = Graph()
    for triple in odrl_vocabulary().triples((None, RDFS.subClassOf, None)):
        graph.add(triple)
    return graph


def _type_constraints(graph):
    for link in (ODRL.refinement, ODRL.constraint):
        for node in set(graph.objects(None, link)):
            if (node, ODRL.leftOperand, None) in graph:
                graph.add((node, RDF.type, ODRL.Constraint))


def _messages(report):
    return sorted(str(m) for m in report.objects(None, SH.resultMessage))


def validate(policy_graph):
    data = Graph()
    data += expand_compact(policy_graph)
    data += load_profile()
    conforms, report, _ = pyshacl.validate(data, shacl_graph=load_shapes(), inference="none")
    return conforms, _messages(report)


def validate_odrl(policy_graph):
    data = Graph()
    data += expand_compact(policy_graph)
    data += load_profile()
    data += _hierarchy()
    _type_constraints(data)
    conforms, report, _ = pyshacl.validate(data, shacl_graph=odrl_shapes(), inference="none")
    return conforms, _messages(report)


U32 = 1 << 32
COMPARISONS = ("eq", "gteq", "lteq")


def _literal(value):
    lexical = str(value)
    if value.datatype == XSD.integer:
        return int(lexical)
    if value.datatype == XSD.decimal:
        return format(Decimal(lexical).normalize(), "f")
    if value.datatype == XSD.hexBinary:
        return lexical.lower()
    if value.datatype == RDF.JSON:
        return json.loads(lexical)
    if value.datatype == XSD.dateTime:
        instant = value.toPython()
        if getattr(instant, "utcoffset", lambda: None)() == timedelta(0):
            return instant.strftime("%Y-%m-%dT%H:%M:%S") + ("Z" if instant.microsecond == 0 else instant.strftime(".%fZ"))
    return lexical


def _value(graph, node):
    if isinstance(node, Literal):
        return _literal(node)
    if node == RDF.nil or (node, RDF.first, None) in graph:
        return [_value(graph, item) for item in Collection(graph, node)]
    return str(node)


def parameter_operands(profile, action):
    slots = [(int(profile.value(slot, VERIDAS.slotPosition)), profile.value(slot, VERIDAS.slotOperand))
             for slot in profile.objects(action, VERIDAS.parameterSlot)]
    return [operand for _, operand in sorted(slots)]


def _refined_actions(graph, profile):
    for rule, _, node in graph.triples((None, ODRL.action, None)):
        action = graph.value(node, RDF.value) or node
        operands = parameter_operands(profile, action)
        if operands:
            by_operand = {graph.value(r, ODRL.leftOperand): graph.value(r, ODRL.rightOperand)
                          for r in graph.objects(node, ODRL.refinement)}
            yield rule, action, operands, by_operand


def extract_theta(policy_graph):
    """The parameters of every duty of the profile: the program digest and the vector of the other slots."""
    graph, profile = expand_compact(policy_graph), load_profile()
    vectors = []
    for rule, action, operands, by_operand in _refined_actions(graph, profile):
        right = {operand: None if by_operand.get(operand) is None else _value(graph, by_operand[operand])
                 for operand in operands}
        for operand, value in right.items():
            if ((operand, VERIDAS.listValued, Literal(True)) in profile and value is not None
                    and (operand, VERIDAS.orderSignificant, Literal(True)) not in profile):
                right[operand] = sorted(value)
        vectors.append({"rule": str(rule) if isinstance(rule, URIRef) else None, "action": str(action),
                        "program": right.pop(VERIDAS.program, None),
                        "theta": [[str(operand), value] for operand, value in right.items()]})
    return vectors


def _u32(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < U32


def _names(value):
    return isinstance(value, list) and all(isinstance(x, str) and x for x in value)


def _json_findings(theta):
    """The findings on the right operands that are JSON literals, whose structure SHACL does not reach."""
    p = {operand.removeprefix(str(VERIDAS)): value for operand, value in theta}
    found = []
    hierarchy, qis = p.get("generalization"), p.get("quasiIdentifiers")
    if hierarchy is not None:
        if not isinstance(hierarchy, dict):
            found.append("generalization must be a JSON object")
        else:
            for name, widths in hierarchy.items():
                if not (isinstance(widths, list) and 1 <= len(widths) <= 3 and all(_u32(w) and w > 0 for w in widths)):
                    found.append(f"generalization of {name} must list one to three positive widths below 2^32")
            if _names(qis) and set(hierarchy) != set(qis):
                found.append("generalization must give the widths of exactly the quasi-identifiers")
    scope = p.get("recordScope")
    if scope is not None:
        if not (isinstance(scope, list) and 1 <= len(scope) <= 2):
            found.append("recordScope must be a JSON array of one or two clauses")
        else:
            for clause in scope:
                if not (isinstance(clause, dict) and set(clause) == {"attribute", "operator", "value"}
                        and isinstance(clause["attribute"], str) and clause["operator"] in COMPARISONS
                        and _u32(clause["value"])):
                    found.append("a clause of recordScope must have an attribute, an operator among eq, gteq and lteq, and a value below 2^32")
    ranges = p.get("valueRanges")
    if ranges is not None:
        if not (isinstance(ranges, list) and 1 <= len(ranges) <= 4):
            found.append("valueRanges must be a JSON array of one to four ranges")
        else:
            for r in ranges:
                if not (isinstance(r, dict) and set(r) == {"attribute", "min", "max"} and isinstance(r["attribute"], str)
                        and _u32(r["min"]) and _u32(r["max"]) and r["min"] <= r["max"]):
                    found.append("a range of valueRanges must have an attribute and integers min <= max below 2^32")
    for operand, bound in (("quasiIdentifiers", 3), ("groupKey", 4)):
        if _names(p.get(operand)) and len(p[operand]) > bound:
            found.append(f"{operand} must list at most {bound} attributes")
    return found


def validate_json(policy_graph):
    found = [m for vector in extract_theta(policy_graph) for m in _json_findings(vector["theta"])]
    return not found, sorted(found)


def main(paths):
    status = 0
    for path in paths:
        graph = load_policy(path)
        findings = [("profile", validate(graph)), ("json", validate_json(graph)), ("odrl", validate_odrl(graph))]
        ok = all(conforms for _, (conforms, _) in findings)
        print(("ok   " if ok else "FAIL ") + str(path))
        for label, (conforms, messages) in findings:
            for message in messages:
                print("     [" + label + "] " + message)
        status |= 0 if ok else 1
    return status


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
