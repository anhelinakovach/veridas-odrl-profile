import json

import pyshacl
import pytest
from rdflib import Graph, URIRef
from rdflib.namespace import RDF, RDFS, SKOS

import veridas_odrl as v

ODRL, VER = v.ODRL, v.VERIDAS
EXAMPLES = sorted((v.ROOT / "examples").glob("*.jsonld"))


def odrl_terms(graph):
    found = set()
    for triple in graph:
        for node in triple:
            if isinstance(node, URIRef) and str(node).startswith(str(ODRL)):
                found.add(node)
    return found


@pytest.fixture(scope="module")
def core():
    return v._turtle(v.odrl_file("odrl-core-profile-22.ttl"))


@pytest.fixture(scope="module")
def core_terms(core):
    return set(core.objects(URIRef("http://www.w3.org/ns/odrl/2/core"), SKOS.member))


@pytest.fixture(scope="module")
def adopted(core_terms):
    profile = v.load_profile()
    members = set(profile.objects(URIRef(v.PROFILE_IRI), SKOS.member))
    return {m for m in members if str(m).startswith(str(ODRL))}


def test_context_maps_only_terms_of_the_odrl_vocabulary():
    context = json.loads((v.ROOT / "tools" / "contexts" / "odrl.jsonld").read_text())["@context"]
    vocabulary = {str(s)[len(str(ODRL)):] for s in set(v.odrl_vocabulary().subjects())
                  if isinstance(s, URIRef) and str(s).startswith(str(ODRL))}
    for key, value in context.items():
        target = value.get("@id") if isinstance(value, dict) else value
        if isinstance(target, str) and target.startswith("odrl:"):
            assert target[5:] in vocabulary, key
            assert key == target[5:], key


def test_adopted_terms_are_defined_by_the_odrl_vocabulary_and_outside_the_core(adopted, core_terms):
    assert adopted
    for term in adopted:
        assert (term, RDF.type, None) in v.odrl_vocabulary(), term
        assert term not in core_terms, term


def test_terms_of_the_profile_are_core_or_adopted(core_terms, adopted):
    profile = v.load_profile()
    used = odrl_terms(profile) - {ODRL.Action, ODRL.LeftOperand, ODRL.RightOperand, ODRL.Operator}
    assert used - core_terms - adopted == set()


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_terms_of_an_example_are_core_or_adopted(path, core_terms, adopted):
    used = odrl_terms(v.expand_compact(v.load_policy(path)))
    assert used - core_terms - adopted == set()


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_example_conforms_to_the_odrl_information_model_shapes(path):
    conforms, messages = v.validate_odrl(v.load_policy(path))
    assert conforms, messages


def test_profile_actions_conform_to_the_action_shape_of_the_information_model():
    conforms, messages = v.validate_odrl(Graph())
    assert conforms, messages


def test_action_shape_rejects_an_action_without_inclusion():
    data = Graph()
    data += v.load_profile()
    data += v._hierarchy()
    data.remove((VER.kAnonymize, ODRL.includedIn, ODRL.anonymize))
    conforms, _, _ = pyshacl.validate(data, shacl_graph=v.odrl_shapes(), inference="none")
    assert not conforms


def test_every_action_of_the_profile_is_included_in_exactly_one_action():
    profile = v.load_profile()
    for action in profile.subjects(RDF.type, ODRL.Action):
        assert len(list(profile.objects(action, ODRL.includedIn))) == 1


def test_ontology_declares_every_property_it_uses():
    profile = v.load_profile()
    owl = "http://www.w3.org/2002/07/owl#"
    declared = set()
    for kind in ("AnnotationProperty", "ObjectProperty", "DatatypeProperty"):
        declared |= set(profile.subjects(RDF.type, URIRef(owl + kind)))
    builtin = {RDF.type, RDFS.label, RDFS.isDefinedBy, RDFS.domain, RDFS.range, URIRef(owl + "versionInfo"),
               URIRef(owl + "versionIRI")}
    used = {p for _, p, _ in profile}
    external_graph_terms = {ODRL.includedIn}
    assert used - declared - builtin - external_graph_terms == set()


def test_no_property_is_declared_both_as_object_and_datatype_property():
    profile = v.load_profile()
    owl = "http://www.w3.org/2002/07/owl#"
    objects = set(profile.subjects(RDF.type, URIRef(owl + "ObjectProperty")))
    data = set(profile.subjects(RDF.type, URIRef(owl + "DatatypeProperty")))
    assert objects.isdisjoint(data)


def test_ontology_holds_no_rdf_collection():
    profile = v.load_profile()
    assert (None, RDF.first, None) not in profile
    assert (None, RDF.rest, None) not in profile


def test_object_properties_have_no_datatype_or_list_range():
    profile = v.load_profile()
    for prop in profile.subjects(RDF.type, URIRef("http://www.w3.org/2002/07/owl#ObjectProperty")):
        for rng in profile.objects(prop, RDFS.range):
            assert not str(rng).startswith("http://www.w3.org/2001/XMLSchema#"), prop
            assert rng != RDF.List, prop
