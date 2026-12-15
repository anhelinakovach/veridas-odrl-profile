import json

import pytest
from rdflib import Literal, Namespace, URIRef
from rdflib.namespace import RDF, RDFS, SKOS, XSD

import veridas_odrl as v

ODRL, VER = v.ODRL, v.VERIDAS
PROFILE = URIRef(v.PROFILE_IRI)
CORE_PARENTS = {ODRL.anonymize, ODRL.derive, ODRL.use}
OPERATORS = {ODRL.eq, ODRL.gteq, ODRL.lteq, ODRL.isAllOf}


@pytest.fixture(scope="module")
def profile():
    return v.load_profile()


def subjects(profile, rdf_type):
    return set(profile.subjects(RDF.type, rdf_type))


def test_actions_are_included_in_one_core_action(profile):
    actions = {a for a in subjects(profile, ODRL.Action) if str(a).startswith(str(VER))}
    assert len(actions) == 6
    for action in actions:
        parents = set(profile.objects(action, ODRL.includedIn))
        assert len(parents) == 1 and parents <= CORE_PARENTS


def slots(profile, action):
    return list(profile.objects(action, VER.parameterSlot))


def test_every_parameter_is_a_defined_left_operand(profile):
    for action in subjects(profile, ODRL.Action):
        operands = v.parameter_operands(profile, action)
        positions = sorted(int(profile.value(slot, VER.slotPosition)) for slot in slots(profile, action))
        assert positions == list(range(1, len(positions) + 1))
        assert operands[0] == VER.program
        assert len(operands) == len(set(operands))
        for operand in operands:
            assert (operand, RDF.type, ODRL.LeftOperand) in profile
            assert set(profile.objects(operand, VER.admittedOperator)) <= OPERATORS
            assert len(list(profile.objects(operand, VER.admittedOperator))) == 1
            typed = (operand, VER.rightOperandDatatype, None) in profile
            classed = (operand, VER.rightOperandClass, None) in profile
            assert typed != classed
        optional = {profile.value(s, VER.slotOperand) for s in slots(profile, action)
                    if (s, VER.slotOptional, Literal(True)) in profile}
        assert optional <= set(operands) - {VER.program}


def test_every_left_operand_is_used_by_an_action(profile):
    used = set()
    for action in subjects(profile, ODRL.Action):
        used |= set(v.parameter_operands(profile, action))
    assert subjects(profile, ODRL.LeftOperand) == used


def test_terms_are_documented_and_collected(profile):
    terms = {s for s in profile.subjects(RDFS.isDefinedBy, PROFILE)}
    members = set(profile.objects(PROFILE, SKOS.member))
    assert terms == {m for m in members if str(m).startswith(str(VER)) and not str(m).endswith("Collection")}
    for term in terms:
        assert (term, SKOS.definition, None) in profile, term
        assert (term, RDFS.label, None) in profile, term
        assert (term, RDF.type, SKOS.Concept) in profile, term
        assert term in members, term


def test_profile_identifier_is_not_a_namespace():
    assert not v.PROFILE_IRI.startswith(str(VER)) and not str(VER).startswith(v.PROFILE_IRI)


def test_context_covers_actions_operands_and_classes(profile):
    context = json.loads((v.ROOT / "vocab" / "context.jsonld").read_text())["@context"]
    odrl_context = json.loads((v.ROOT / "tools" / "contexts" / "odrl.jsonld").read_text())["@context"]
    expected = {str(s).split("#")[1] for t in (ODRL.Action, ODRL.LeftOperand, ODRL.RightOperand)
                for s in subjects(profile, t) if str(s).startswith(str(VER))}
    expected |= {str(s).split("#")[1] for s in subjects(profile, URIRef("http://www.w3.org/2002/07/owl#Class"))
                 if str(s).startswith(str(VER))}
    assert expected <= set(context)
    adopted = {str(m)[len(str(ODRL)):] for m in profile.objects(PROFILE, SKOS.member) if str(m).startswith(str(ODRL))}
    shared = set(context) & set(odrl_context)
    assert shared == adopted | {"odrl"}
    for key in shared:
        assert context[key] == odrl_context[key], key
    for term in expected:
        assert context[term] == "veridas:" + term
