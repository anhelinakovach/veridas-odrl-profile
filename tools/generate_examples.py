import argparse
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTEXT = ["http://www.w3.org/ns/odrl.jsonld", "https://w3id.org/veridas/odrl-profile/context.jsonld"]
PROFILE = "https://w3id.org/veridas/odrl-profile"
BASE = "https://example.org/agreements/veridas/"
PROVIDER, CONSUMER = "https://example.org/parties/provider", "https://example.org/parties/consumer"
ASSET = "https://example.org/assets/adult-census"

# The digests of the certified programs of the catalog, of the key commitment and of the Adult schema,
# as the implementation computes them. The tests of the implementation compile every example with them.
PROGRAMS = {
    "k-anonymization": "18d68b9d8e98b51dbf555970750c3c8d2295ed46f6b7a94a899767ff44b650e6",
    "aggregation": "2eb43ea4e06dbc66bf2eecbb745d0fc7dcd873c138de6280cc4cc6f7a0affc6d",
    "minimization": "1a4670eb8dab37c2bdae8ea36a6dc0c3c622ddf47319acf3922aca60c6530e1a",
    "pseudonymization": "16a3aa0efe4c2e82afd00160f666a817514bcaf2c972f96596f7efe96e6a4658",
    "quality-assertion": "2f7b71917628778476b7355d73f9c96f3ee701fb5185c83bf24bda56bc9a5f02",
    "retention-filter": "2b5a8012cb91926994f6fb305fabc50af44306b33780d07ba253b4800f61d8bc",
}
KEY_COMMITMENT = "1b564fb96584facdab611592f825cb0563a28c60b5a073e9c5800cc763fbd652"
SCHEMA = "123d1389891896c1712fb486e48dbcd9aec6556d14d7b12590dc99d82d513403"


def hexlit(value):
    return {"@value": value, "@type": "xsd:hexBinary"}


def asset(name):
    return "https://example.org/assets/adult-census-" + name


def program(name):
    return refine("program", "eq", hexlit(PROGRAMS[name]))


def refine(left, operator, right):
    return {"leftOperand": left, "operator": operator, "rightOperand": right}


def strings(*names):
    return {"@list": list(names)}


def decimal(text):
    return {"@value": text, "@type": "xsd:decimal"}


def json_literal(value):
    return {"@value": value, "@type": "@json"}


def instant(text):
    return {"@value": text, "@type": "xsd:dateTime"}


def action(iri, refinements):
    return {"rdf:value": {"@id": iri}, "refinement": refinements}


def agreement(name, description, **rules):
    return {"@context": CONTEXT, "@type": "Agreement", "uid": BASE + name, "profile": PROFILE,
            "dct:title": name, "dct:description": description, **rules}


def permission(target, verb, duties=None):
    rule = {"@type": "Permission", "assigner": PROVIDER, "assignee": CONSUMER, "target": target, "action": verb}
    if duties:
        rule["duty"] = duties
    return rule


def duty(target, output, performed):
    rule = {"@type": "Duty", "target": target, "action": performed}
    if output:
        rule["output"] = output
    return rule


def obligation(target, output, performed):
    return {"assigner": CONSUMER, "assignee": PROVIDER, **duty(target, output, performed)}


def build():
    ex = {}
    n = "01-k-anonymization"
    ex[n] = agreement(
        n, "The consumer may distribute the asset. Before distribution the consumer must k-anonymize it, and the "
           "attested program checks that every class over age and education holds at least 5 records.",
        permission=[permission(ASSET, "distribute", [duty(ASSET, asset("k-anonymized"), action("veridas:kAnonymize", [
            program("k-anonymization"),
            refine("retainedAttributes", "eq", strings("age", "education_num", "sex", "occupation")),
            refine("quasiIdentifiers", "eq", strings("age", "education_num")),
            refine("generalization", "eq", json_literal({"age": [5, 10, 20], "education_num": [2, 4, 8]})),
            refine("minClassSize", "gteq", 5),
            refine("suppressedShare", "lteq", decimal("0.02"))]))])])
    n = "02-aggregation"
    ex[n] = agreement(
        n, "The provider must release the mean of the weekly hours per occupation over the records collected from "
           "2025-06-15T15:06:40Z, restricted to occupations with at least 3 records. The consumer may use the "
           "released statistics.",
        obligation=[obligation(ASSET, asset("mean-hours-by-occupation"), action("veridas:aggregateStatistics", [
            program("aggregation"),
            refine("recordScope", "eq", json_literal([{"attribute": "collected", "operator": "gteq", "value": 1750000000}])),
            refine("groupKey", "eq", strings("occupation")),
            refine("fold", "eq", "mean"),
            refine("foldAttribute", "eq", "hours_per_week"),
            refine("minGroupSize", "gteq", 3)]))],
        permission=[permission(asset("mean-hours-by-occupation"), "use")])
    n = "03-minimization"
    ex[n] = agreement(
        n, "The consumer may use the asset. Before use the consumer must reduce it to the attributes age, sex "
           "and occupation.",
        permission=[permission(ASSET, "use", [duty(ASSET, asset("minimized"), action("veridas:minimize", [
            program("minimization"),
            refine("retainedAttributes", "eq", strings("age", "sex", "occupation"))]))])])
    n = "04-pseudonymization"
    ex[n] = agreement(
        n, "The consumer may use the asset. Before use the consumer must replace the identifier attribute by "
           "keyed hashes under a key that the commitment fixes.",
        permission=[permission(ASSET, "use", [duty(ASSET, asset("pseudonymized"), action("veridas:pseudonymize", [
            program("pseudonymization"),
            refine("pseudonymizedAttribute", "eq", "id"),
            refine("keyCommitment", "eq", hexlit(KEY_COMMITMENT))]))])])
    n = "05-quality-assertion"
    ex[n] = agreement(
        n, "The provider must assert the quality of the asset that it delivers, namely the presence of three "
           "attributes, bounds on two values and conformity to a schema. The consumer may use the asset.",
        obligation=[obligation(ASSET, None, action("veridas:assertQuality", [
            program("quality-assertion"),
            refine("requiredAttributes", "eq", strings("id", "age", "sex")),
            refine("valueRanges", "eq", json_literal([{"attribute": "age", "min": 17, "max": 90},
                                                      {"attribute": "hours_per_week", "min": 1, "max": 99}])),
            refine("schemaDigest", "eq", hexlit(SCHEMA))]))],
        permission=[permission(ASSET, "use")])
    n = "06-retention-filter"
    ex[n] = agreement(
        n, "The consumer may archive the asset. Before archiving the consumer must drop the records collected "
           "before 2025-06-15T15:06:40Z.",
        permission=[permission(ASSET, "archive", [duty(ASSET, asset("retained"), action("veridas:enforceRetention", [
            program("retention-filter"),
            refine("timestampAttribute", "eq", "collected"),
            refine("earliestTimestamp", "gteq", instant("2025-06-15T15:06:40Z"))]))])])
    return ex


def duty_of(document):
    rules = document.get("obligation") or document["permission"][0]["duty"]
    return rules[0]


def drop_refinement(document, left):
    items = duty_of(document)["action"]["refinement"]
    items.remove(next(r for r in items if r["leftOperand"] == left))


def mutate(ex):
    cases = {}

    def case(name, source, expect, change, checker="profile"):
        document = copy.deepcopy(ex[source])
        change(document)
        cases[name] = (document, expect, checker)

    def refinements(document):
        return duty_of(document)["action"]["refinement"]

    case("n01-missing-program", "01-k-anonymization", "missing refinement for", lambda d: refinements(d).pop(0))
    case("n02-wrong-operator", "01-k-anonymization", "is not the admitted operator",
         lambda d: refinements(d)[4].update(operator="gt"))
    case("n03-duplicate-refinement", "01-k-anonymization", "refined more than once",
         lambda d: refinements(d).append(refine("minClassSize", "gteq", 7)))
    case("n04-foreign-refinement", "03-minimization", "outside the parameters",
         lambda d: refinements(d).append(refine("fold", "eq", "count")))
    case("n05-class-size-one", "01-k-anonymization", "outside its admitted range",
         lambda d: refinements(d)[4].update(rightOperand=1))
    case("n06-profile-not-declared", "06-retention-filter", "must declare the VERIDAS profile",
         lambda d: d.pop("profile"))
    case("n07-quasi-identifier-not-retained", "01-k-anonymization", "is not a retained attribute",
         lambda d: refinements(d)[2].update(rightOperand=strings("age", "race")))
    case("n08-mean-without-attribute", "02-aggregation", "require a fold attribute",
         lambda d: drop_refinement(d, "foldAttribute"))
    case("n09-wrong-datatype", "01-k-anonymization", "wrong datatype",
         lambda d: refinements(d)[5].update(rightOperand={"@value": "0.02", "@type": "xsd:double"}))
    case("n10-obligation-without-assignee", "05-quality-assertion", "must name its assignee",
         lambda d: d["obligation"][0].pop("assignee"))
    case("n11-action-without-refinement", "03-minimization", "missing refinement for",
         lambda d: duty_of(d).update(action="veridas:minimize"))
    case("n12-program-as-iri", "03-minimization", "wrong datatype",
         lambda d: refinements(d)[0].update(rightOperand={"@id": "https://example.org/programs/minimization"}))
    case("n15-program-digest-too-short", "03-minimization", "outside its admitted range",
         lambda d: refinements(d)[0].update(rightOperand=hexlit(PROGRAMS["minimization"][2:])))
    case("n16-program-digest-wrong-datatype", "03-minimization", "wrong datatype",
         lambda d: refinements(d)[0].update(rightOperand=PROGRAMS["minimization"]))
    case("n17-repeated-attribute", "03-minimization", "repeats",
         lambda d: refinements(d)[1].update(rightOperand=strings("age", "sex", "age")))
    case("n18-set-under-is-all-of", "03-minimization", "is not the admitted operator",
         lambda d: refinements(d)[1].update(operator="isAllOf"))
    case("n19-unknown-fold", "02-aggregation", "outside its admitted range",
         lambda d: refinements(d)[3].update(rightOperand="median"))
    case("n20-cutoff-with-offset", "06-retention-filter", "outside its admitted range",
         lambda d: refinements(d)[2].update(rightOperand=instant("2025-06-15T17:06:40+02:00")))
    case("n21-hierarchy-without-a-quasi-identifier", "01-k-anonymization", "exactly the quasi-identifiers",
         lambda d: refinements(d)[3].update(rightOperand=json_literal({"age": [5, 10, 20]})), checker="json")
    case("n22-scope-with-another-operator", "02-aggregation", "a clause of recordScope",
         lambda d: refinements(d)[1].update(rightOperand=json_literal(
             [{"attribute": "collected", "operator": "gt", "value": 1750000000}])), checker="json")
    case("n23-empty-range", "05-quality-assertion", "a range of valueRanges",
         lambda d: refinements(d)[2].update(rightOperand=json_literal([{"attribute": "age", "min": 90, "max": 17}])),
         checker="json")
    case("n13-two-obligated-parties", "02-aggregation", "More than 1 values",
         lambda d: d.update(assignee=CONSUMER), checker="odrl")
    case("n14-permission-without-target", "01-k-anonymization", "Less than 1 values",
         lambda d: d["permission"][0].pop("target"), checker="odrl")
    return cases


def generate(out):
    return write(Path(out))


def write(out):
    (out / "negative").mkdir(parents=True, exist_ok=True)
    examples = build()
    for name, document in examples.items():
        (out / (name + ".jsonld")).write_text(json.dumps(document, indent=2) + "\n")
    manifest = []
    for name, (document, expect, checker) in mutate(examples).items():
        (out / "negative" / (name + ".jsonld")).write_text(json.dumps(document, indent=2) + "\n")
        manifest.append({"file": name + ".jsonld", "expect": expect, "checker": checker})
    (out / "negative" / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return len(examples), len(manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Writes the example policies and the policies that the validators reject.")
    parser.add_argument("out", nargs="?", default=str(ROOT / "examples"), help="output directory")
    args = parser.parse_args(argv)
    positive, negative = generate(args.out)
    print(positive, "positive,", negative, "negative")


if __name__ == "__main__":
    main()
