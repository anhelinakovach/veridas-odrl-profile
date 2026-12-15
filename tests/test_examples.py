import json
import shutil
from pathlib import Path

import pytest
from rdflib import Graph
from rdflib.compare import isomorphic

import generate_examples
import veridas_odrl as v

EXAMPLES = sorted((v.ROOT / "examples").glob("*.jsonld"))
NEGATIVE = json.loads((v.ROOT / "examples" / "negative" / "manifest.json").read_text())
CHECKERS = {"profile": v.validate, "json": v.validate_json, "odrl": v.validate_odrl}


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_example_conforms(path):
    conforms, messages = v.validate(v.load_policy(path))
    assert conforms, messages


@pytest.mark.parametrize("case", NEGATIVE, ids=lambda c: c["file"])
def test_negative_example_is_rejected_for_the_expected_reason(case):
    graph = v.load_policy(v.ROOT / "examples" / "negative" / case["file"])
    conforms, messages = CHECKERS[case["checker"]](graph)
    assert not conforms
    assert any(case["expect"] in m for m in messages), messages


def test_each_action_has_one_example():
    seen = []
    for path in EXAMPLES:
        seen += [vector["action"] for vector in v.extract_theta(v.load_policy(path))]
    profile = v.load_profile()
    actions = {str(a) for a in profile.subjects(v.RDF.type, v.ODRL.Action) if str(a).startswith(str(v.VERIDAS))}
    assert sorted(seen) == sorted(actions)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_example_follows_the_information_model(path):
    document = json.loads(path.read_text())
    assert document["@type"] == "Agreement"
    assert document["profile"] == v.PROFILE_IRI
    assert document["uid"].startswith("https://")
    assert "assigner" not in document and "assignee" not in document
    rules = document.get("permission", []) + document.get("obligation", [])
    for rule in rules:
        assert rule["assigner"] and rule["assignee"] and rule["target"]
        for nested in rule.get("duty", []):
            assert nested["@type"] == "Duty" and nested["target"] == rule["target"]
    for rule in document.get("obligation", []):
        assert rule["@type"] == "Duty"


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_derived_asset_is_named_by_output_except_for_quality_assertion(path):
    document = json.loads(path.read_text())
    duties = document.get("obligation", []) + [d for r in document.get("permission", []) for d in r.get("duty", [])]
    (duty,) = duties
    action = duty["action"]["rdf:value"]["@id"]
    assert ("output" in duty) == (action != "veridas:assertQuality")


def test_committed_examples_are_the_generated_ones(tmp_path):
    generate_examples.generate(tmp_path)
    committed = v.ROOT / "examples"
    names = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file())
    assert names == sorted(p.relative_to(committed) for p in committed.rglob("*") if p.is_file())
    for name in names:
        assert (tmp_path / name).read_text() == (committed / name).read_text(), name


def test_every_negative_example_is_listed_once():
    listed = sorted(case["file"] for case in NEGATIVE)
    present = sorted(p.name for p in (v.ROOT / "examples" / "negative").glob("n*.jsonld"))
    assert listed == present
    assert {case["checker"] for case in NEGATIVE} <= set(CHECKERS)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_example_passes_the_json_checks(path):
    conforms, messages = v.validate_json(v.load_policy(path))
    assert conforms, messages


def test_json_checks_bound_the_lists_of_attributes(tmp_path):
    document = json.loads((v.ROOT / "examples" / "02-aggregation.jsonld").read_text())
    document["obligation"][0]["action"]["refinement"][2]["rightOperand"] = {"@list": ["age", "sex", "race", "occupation", "id"]}
    path = tmp_path / "policy.jsonld"
    path.write_text(json.dumps(document))
    conforms, messages = v.validate_json(v.load_policy(path))
    assert not conforms and messages == ["groupKey must list at most 4 attributes"]
