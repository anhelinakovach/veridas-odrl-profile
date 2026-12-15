import copy
import json
import random
import re

import pytest

import veridas_odrl as v

EXAMPLES = sorted((v.ROOT / "examples").glob("*.jsonld"))
REQUIRED = {
    "kAnonymize": 5, "aggregateStatistics": 4, "minimize": 1,
    "pseudonymize": 2, "assertQuality": 3, "enforceRetention": 2,
}


def vector(document, tmp_path):
    path = tmp_path / "policy.jsonld"
    path.write_text(json.dumps(document))
    (result,) = v.extract_theta(v.load_policy(path))
    return result


def shuffled(value, rng):
    """The document with its objects and unordered arrays permuted, lists and JSON literals kept."""
    if isinstance(value, dict):
        if "@list" in value or value.get("@type") == "@json":
            return value
        items = list(value.items())
        rng.shuffle(items)
        return {k: shuffled(x, rng) for k, x in items}
    if isinstance(value, list):
        items = [shuffled(x, rng) for x in value]
        rng.shuffle(items)
        return items
    return value


def refinements(document):
    duties = document.get("obligation", []) + [d for r in document.get("permission", []) for d in r.get("duty", [])]
    return duties[0]["action"]["refinement"]


def example(name):
    return json.loads((v.ROOT / "examples" / (name + ".jsonld")).read_text())


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_required_parameters_are_present(path):
    (result,) = v.extract_theta(v.load_policy(path))
    name = result["action"].split("#")[1]
    present = [entry for entry in result["theta"] if entry[1] is not None]
    assert len(present) >= REQUIRED[name]
    assert re.fullmatch(r"[0-9a-f]{64}", result["program"])
    assert all(entry[0] != str(v.VERIDAS.program) for entry in result["theta"])


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_vector_does_not_depend_on_serialization_order(path, tmp_path):
    document = json.loads(path.read_text())
    reference = vector(document, tmp_path)
    for seed in range(5):
        permuted = shuffled(copy.deepcopy(document), random.Random(seed))
        assert vector(permuted, tmp_path) == reference


def test_vector_changes_with_a_parameter(tmp_path):
    document = example("01-k-anonymization")
    reference = vector(document, tmp_path)
    refinements(document)[4]["rightOperand"] = 7
    assert vector(document, tmp_path) != reference


def test_order_of_a_set_is_not_significant(tmp_path):
    document = example("01-k-anonymization")
    reference = vector(document, tmp_path)
    refinements(document)[1]["rightOperand"]["@list"].reverse()
    refinements(document)[2]["rightOperand"]["@list"].reverse()
    assert vector(document, tmp_path) == reference


def test_order_of_the_group_key_is_significant(tmp_path):
    document = example("02-aggregation")
    refinements(document)[2]["rightOperand"] = {"@list": ["occupation", "sex"]}
    reference = vector(document, tmp_path)
    refinements(document)[2]["rightOperand"] = {"@list": ["sex", "occupation"]}
    changed = vector(document, tmp_path)
    assert changed != reference
    assert dict(changed["theta"])[str(v.VERIDAS.groupKey)] == ["sex", "occupation"]


def test_optional_operands_keep_their_position(tmp_path):
    document = example("02-aggregation")
    refinements(document)[:] = [r for r in refinements(document) if r["leftOperand"] != "recordScope"]
    result = vector(document, tmp_path)
    assert [name.split("#")[1] for name, _ in result["theta"]][:2] == ["recordScope", "groupKey"]
    assert result["theta"][0][1] is None


def test_json_operands_are_read_as_json(tmp_path):
    result = dict(vector(example("01-k-anonymization"), tmp_path)["theta"])
    assert result[str(v.VERIDAS.generalization)] == {"age": [5, 10, 20], "education_num": [2, 4, 8]}
    scope = dict(vector(example("02-aggregation"), tmp_path)["theta"])[str(v.VERIDAS.recordScope)]
    assert scope == [{"attribute": "collected", "operator": "gteq", "value": 1750000000}]


def test_key_order_of_a_json_operand_is_not_significant(tmp_path):
    document = example("01-k-anonymization")
    reference = vector(document, tmp_path)
    operand = refinements(document)[3]["rightOperand"]
    operand["@value"] = dict(reversed(list(operand["@value"].items())))
    assert vector(document, tmp_path) == reference


def test_literal_operands_keep_their_lexical_form(tmp_path):
    result = dict(vector(example("02-aggregation"), tmp_path)["theta"])
    assert result[str(v.VERIDAS.fold)] == "mean" and result[str(v.VERIDAS.minGroupSize)] == 3
    cutoff = dict(vector(example("06-retention-filter"), tmp_path)["theta"])[str(v.VERIDAS.earliestTimestamp)]
    assert cutoff == "2025-06-15T15:06:40Z"
    share = dict(vector(example("01-k-anonymization"), tmp_path)["theta"])[str(v.VERIDAS.suppressedShare)]
    assert share == "0.02"


def test_program_digest_is_reported_in_lower_case(tmp_path):
    document = example("03-minimization")
    refinements(document)[0]["rightOperand"]["@value"] = "AB" * 32
    assert vector(document, tmp_path)["program"] == "ab" * 32
