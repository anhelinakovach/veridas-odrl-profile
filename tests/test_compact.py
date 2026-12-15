import copy
import json

import pytest
from rdflib import URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import RDF

import veridas_odrl as v

ODRL = v.ODRL
EXAMPLES = sorted((v.ROOT / "examples").glob("*.jsonld"))


def graph_of(document, tmp_path, name="policy.jsonld"):
    path = tmp_path / name
    path.write_text(json.dumps(document))
    return v.load_policy(path)


def test_shared_properties_are_the_ones_of_the_information_model():
    names = {str(p)[len(str(ODRL)):] for p in v.shared_properties()}
    assert {"action", "target", "output", "assigner", "assignee"} <= names
    assert len(names) == 17
    assert v.function_properties() < v.shared_properties()


def test_compact_policy_expands_to_the_atomic_policy(tmp_path):
    atomic = json.loads((v.ROOT / "examples" / "01-k-anonymization.jsonld").read_text())
    shared = copy.deepcopy(atomic)
    permission = shared["permission"][0]
    shared["assigner"], shared["assignee"] = permission.pop("assigner"), permission.pop("assignee")
    expanded = v.expand_compact(graph_of(shared, tmp_path))
    reference = v.expand_compact(graph_of(atomic, tmp_path, "atomic.jsonld"))
    assert isomorphic(expanded, reference)
    assert not list(expanded.objects(URIRef(shared["uid"]), ODRL.assignee))


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_expansion_is_idempotent(path):
    once = v.expand_compact(v.load_policy(path))
    assert isomorphic(v.expand_compact(once), once)


def test_nested_duty_inherits_the_parties_of_its_permission():
    graph = v.expand_compact(v.load_policy(v.ROOT / "examples" / "01-k-anonymization.jsonld"))
    (permission,) = graph.subjects(RDF.type, ODRL.Permission)
    (duty,) = graph.objects(permission, ODRL.duty)
    for prop in (ODRL.assigner, ODRL.assignee):
        assert graph.value(duty, prop) == graph.value(permission, prop)


def test_duty_with_its_own_party_keeps_it():
    graph = v.expand_compact(v.load_policy(v.ROOT / "examples" / "02-aggregation.jsonld"))
    (duty,) = graph.subjects(RDF.type, ODRL.Duty)
    assert str(graph.value(duty, ODRL.assignee)).endswith("/provider")
    assert str(graph.value(duty, ODRL.assigner)).endswith("/consumer")


def test_shared_party_and_rule_party_give_two_obligated_parties(tmp_path):
    document = json.loads((v.ROOT / "examples" / "02-aggregation.jsonld").read_text())
    document["assignee"] = "https://example.org/parties/consumer"
    graph = v.expand_compact(graph_of(document, tmp_path))
    (duty,) = graph.subjects(RDF.type, ODRL.Duty)
    assert len(list(graph.objects(duty, ODRL.assignee))) == 2
    conforms, messages = v.validate_odrl(graph_of(document, tmp_path))
    assert not conforms
