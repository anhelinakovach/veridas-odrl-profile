# VERIDAS ODRL profile

The ODRL profile of VERIDAS, one example agreement for every action of the profile, a validator, and the files that publish the profile at `https://w3id.org/veridas/odrl-profile`.

## Contents

| Path | Content |
| --- | --- |
| `vocab/` | Ontology and SKOS collection of the profile, JSON-LD context, SHACL shapes, metadata |
| `examples/` | One example agreement for every action, over the schema of the UCI Adult dataset, and `negative/` with policies that the validators reject |
| `tools/` | Validator, extraction of the parameter vector, generators of the examples, the site and the redirect rules |
| `tests/` | Tests of the profile, the examples, the validators, the site and the redirect rules |
| `site/` | Generated specification page and files to publish |
| `w3id/` | Redirect rules and documentation of the identifiers, as registered on w3id.org |

## Right operands

Every right operand is a literal or a list of literals, so a connector that stores the lexical form of a right operand keeps the parameters of a duty through negotiation. The program is the digest of its certified program, as `xsd:hexBinary`. A set of attribute names is a list under the operator `eq`, and its order is not significant. The group key is a list whose order is significant. The hierarchy, the record scope and the value ranges are JSON literals with the members that their left operands define. The examples carry the digests of the certified programs, of the key commitment and of the Adult schema that the implementation computes, and the parameters that the evaluation measures.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock
.venv/bin/python -m pytest
```

`requirements.txt` pins the direct dependencies and `requirements.lock` all of them.

## Validate a policy

```sh
python tools/veridas_odrl.py examples/01-k-anonymization.jsonld
```

The command prints `ok` or the findings of three checkers. The findings labelled `[profile]` come from the SHACL shapes of the profile, those labelled `[json]` from the checks of the JSON literals, and those labelled `[odrl]` from the SHACL shapes of the ODRL Information Model that the repository w3c/poe publishes. A policy in compact form is expanded before the check, as the Information Model defines. The first run downloads the ODRL 2.2 vocabulary and the SHACL shapes from w3c/poe and the ODRL Core Profile from w3c/odrl, pinned by commit and SHA-256, into `.cache/odrl`. The ODRL context in `tools/contexts` holds the term mappings of <http://www.w3.org/ns/odrl.jsonld> that the examples use, and the validators expand policies without network access to contexts.

## Extract the parameters of a duty

```python
import sys
sys.path.insert(0, "tools")
import veridas_odrl as v

(vector,) = v.extract_theta(v.load_policy("examples/01-k-anonymization.jsonld"))
print(vector["action"], vector["program"], vector["theta"])
```

The vector lists the right operands of the refinements in the order of the parameter slots of the action, with the sets sorted. The program is reported separately, as its digest. The implementation compiles the same refinements into the field elements of the parameters θ.

## Regenerate the derived files

```sh
python tools/generate_examples.py examples
python tools/build_site.py
python tools/build_w3id.py
```

The tests fail when a committed derived file differs from its generator output.

## Licences

The profile, its documents and the code of this repository are licensed under CC BY 4.0, as `LICENSE` and `vocab/metadata.json` state. The downloaded ODRL files and the mappings of `tools/contexts/odrl.jsonld` come from the W3C repositories w3c/poe and w3c/odrl, under the W3C Software and Document License.
