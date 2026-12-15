import re

import pytest
from rdflib import Graph

import build_site as b
import build_w3id as w
import veridas_odrl as v

BASE = "https://pages.example.org/veridas-odrl-profile"
BROWSER = "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
OWLAPI = "application/rdf+xml, application/xml; q=0.5, text/xml; q=0.3, */*; q=0.2"
ARGS = dict(base=BASE, name="Ada Example", email="ada@example.org", github="ada-example")
META = b.load_metadata()


def parse_rules(text):
    rules, conditions = [], []
    for line in text.splitlines():
        parts = line.split()
        if not parts or parts[0].startswith("#"):
            continue
        if parts[0] == "RewriteCond":
            assert parts[1] == "%{HTTP_ACCEPT}"
            conditions.append(parts[2])
        elif parts[0] == "RewriteRule":
            flags = parts[3].strip("[]").split(",")
            assert parts[3] == "[" + ",".join(flags) + "]"
            rules.append((conditions, parts[1], parts[2], flags))
            conditions = []
        else:
            assert parts == ["RewriteEngine", "on"], line
    assert conditions == []
    return rules


def resolve(text, path, accept=None):
    """Evaluates the RewriteCond and RewriteRule lines like mod_rewrite does for a per-directory redirect."""
    for conditions, pattern, substitution, flags in parse_rules(text):
        found = re.search(pattern, path)
        if found and all(re.search(c, accept or "") for c in conditions):
            target = re.sub(r"\$(\d)", lambda m: found.group(int(m.group(1))) or "", substitution)
            return int(next(f for f in flags if f.startswith("R="))[2:]), target
    return None


@pytest.fixture(scope="module")
def htaccess():
    return w.htaccess(META, **ARGS)


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    return b.build(tmp_path_factory.mktemp("w3id") / "out")


@pytest.mark.parametrize("path", ["odrl-profile", "odrl-profile/", "ns", "ns/"])
@pytest.mark.parametrize("accept, document", [
    ("text/turtle", "ontology.ttl"),
    ("application/ld+json", "ontology.jsonld"),
    ("application/rdf+xml", "ontology.rdf"),
    (OWLAPI, "ontology.rdf"),
    ("text/turtle, application/rdf+xml;q=0.5", "ontology.ttl"),
    (BROWSER, "index.html"),
    ("text/html", "index.html"),
    ("*/*", "index.html"),
    ("application/json", "index.html"),
    (None, "index.html"),
])
def test_identifiers_are_negotiated_by_media_type(htaccess, path, accept, document):
    assert resolve(htaccess, path, accept) == (303, BASE + "/" + document)


@pytest.mark.parametrize("accept, document", [
    ("text/turtle", "ontology.ttl"), ("application/ld+json", "ontology.jsonld"),
    ("application/rdf+xml", "ontology.rdf"), (BROWSER, "index.html"), (None, "index.html")])
@pytest.mark.parametrize("version", ["0.1.0", "1.2", "10.20.30"])
def test_versions_are_negotiated_by_media_type(htaccess, version, accept, document):
    expected = (303, "{}/{}/{}".format(BASE, version, document))
    assert resolve(htaccess, "odrl-profile/" + version, accept) == expected
    assert resolve(htaccess, "odrl-profile/{}/".format(version), accept) == expected


@pytest.mark.parametrize("name", b.ARTIFACT_FILES)
def test_documents_redirect_without_negotiation(htaccess, name):
    assert resolve(htaccess, "odrl-profile/" + name, "text/turtle") == (302, BASE + "/" + name)
    assert resolve(htaccess, "odrl-profile/0.1.0/" + name) == (302, "{}/0.1.0/{}".format(BASE, name))


def test_examples_and_shapes_and_root():
    text = w.htaccess(META, **ARGS)
    assert resolve(text, "odrl-profile/examples/01-k-anonymization.jsonld") == (
        302, BASE + "/examples/01-k-anonymization.jsonld")
    assert resolve(text, "odrl-profile/shapes", "text/turtle") == (303, BASE + "/shapes.ttl")
    assert resolve(text, "odrl-profile/shapes/", None) == (303, BASE + "/shapes.ttl")
    assert resolve(text, "") == (302, BASE + "/index.html")


@pytest.mark.parametrize("path", [
    "odrl-profile/ontologyXttl", "odrl-profile/abc", "odrl-profile/0.1.0.ttl", "odrl-profile/1..2", "odrl-profile/0.1.0/x",
    "odrl-profile/examples/..%2Fx.jsonld", "odrl-profile/examples/Upper.jsonld", "odrl-profile/examples/a/b.jsonld",
    "other", "ns/extra", "odrl-profile//ontology.ttl", "/odrl-profile", "veridas/odrl-profile"])
def test_other_paths_do_not_match(htaccess, path):
    assert resolve(htaccess, path, "text/turtle") is None


def test_targets_keep_a_literal_host_and_avoid_double_slashes(htaccess):
    for _, _, substitution, _ in parse_rules(htaccess):
        assert substitution.startswith(BASE + "/")
        assert "//" not in substitution[len("https://"):]
        assert "$" not in substitution[:len(BASE)]


def test_statuses_follow_the_registry_conventions(htaccess):
    statuses = {flags[0] for _, _, _, flags in parse_rules(htaccess)}
    assert statuses == {"R=302", "R=303"}
    assert all(flags[1:] == ["L"] for _, _, _, flags in parse_rules(htaccess))
    assert "[R=301" not in htaccess and "Options" not in htaccess and "[R=406" not in htaccess


def test_every_condition_escapes_the_plus_of_the_media_type(htaccess):
    conditions = {c for conds, _, _, _ in parse_rules(htaccess) for c in conds}
    assert conditions == {"text/turtle", r"application/ld\+json", r"application/rdf\+xml"}


def test_more_specific_conditions_precede_the_default(htaccess):
    rules = [r for r in parse_rules(htaccess) if r[1] == "^(odrl-profile|ns)/?$"]
    assert [bool(r[0]) for r in rules] == [True, True, True, False]


def test_persistent_identifiers_of_the_description_resolve_to_the_site(htaccess, site):
    prefix = "https://w3id.org/veridas/"
    for versioned in (False, True):
        folder = site / META["version"] if versioned else site
        graph = Graph().parse(folder / "prof.ttl", format="turtle")
        artifacts = [str(o) for o in graph.objects(None, b.PROF.hasArtifact)]
        assert artifacts
        for artifact in artifacts:
            status, target = resolve(htaccess, artifact[len(prefix):])
            relative = target[len(BASE) + 1:]
            assert status == 302 and (site / relative).is_file(), artifact


def test_identifiers_of_the_page_and_of_the_ontology_resolve(htaccess, site):
    prefix = "https://w3id.org/veridas/"
    for iri, document in ((META["identifier"], "index.html"), (META["identifier"] + "/" + META["version"], META["version"] + "/index.html"),
                          (META["namespace"].rstrip("#"), "index.html")):
        assert resolve(htaccess, iri[len(prefix):], BROWSER) == (303, BASE + "/" + document)
        assert (site / document).is_file()
    ontology = Graph().parse(site / "ontology.ttl", format="turtle")
    assert (b.URIRef(v.PROFILE_IRI), b.RDF.type, b.OWL.Ontology) in ontology
    for suffix in ("ontology.ttl", "ontology.jsonld", "ontology.rdf"):
        assert resolve(htaccess, "odrl-profile/" + suffix)[1] == BASE + "/" + suffix


def test_shapes_iri_of_the_shapes_graph_resolves(htaccess, site):
    shapes = Graph().parse(site / "shapes.ttl", format="turtle")
    iri = v.PROFILE_IRI + "/shapes"
    assert (b.URIRef(iri), b.RDF.type, b.OWL.Ontology) in shapes
    assert resolve(htaccess, iri[len("https://w3id.org/veridas/"):]) == (303, BASE + "/shapes.ttl")


def test_header_records_the_maintainer(htaccess):
    assert "# GitHub username: ada-example" in htaccess
    assert "# Ada Example" in htaccess and "# ada@example.org" in htaccess
    assert htaccess.startswith("# # /veridas/\n")


def test_file_follows_the_formatting_rules_of_the_registry(htaccess):
    assert htaccess.endswith("\n") and not htaccess.endswith("\n\n")
    assert "\r" not in htaccess and "\t" not in htaccess
    assert all(line == line.rstrip() for line in htaccess.splitlines())
    assert "\n\n\n" not in htaccess
    assert [line for line in htaccess.splitlines() if not line.startswith("#") and " #" in line] == []
    assert "RewriteEngine on" in htaccess


def test_readme_lists_the_contact_without_line_breaks():
    text = w.readme(META, **ARGS)
    assert "- Ada Example\n  - <ada@example.org>\n  - GitHub: [@ada-example](https://github.com/ada-example)\n" in text
    assert "<br>" not in text and "\\\n" not in text and "  \n" not in text
    assert text.endswith("\n") and not text.endswith("\n\n")


@pytest.mark.parametrize("change", [
    {"base": "http://pages.example.org/x"}, {"base": "https://"}, {"base": "https://pages.example.org/a b"},
    {"github": "not a user"}, {"github": ""}, {"github": "-bad"}, {"name": " "}, {"email": "nobody"}])
def test_invalid_arguments_are_rejected(change):
    with pytest.raises(ValueError):
        w.htaccess(META, **dict(ARGS, **change))
    with pytest.raises(ValueError):
        w.readme(META, **dict(ARGS, **change))


def test_trailing_slash_of_the_base_is_ignored():
    assert w.htaccess(META, **dict(ARGS, base=BASE + "/")) == w.htaccess(META, **ARGS)


def test_profile_and_namespace_must_share_the_directory():
    with pytest.raises(ValueError):
        w.identifier_parts(dict(META, namespace="https://w3id.org/other/ns#"))
    with pytest.raises(ValueError):
        w.identifier_parts(dict(META, identifier="https://example.org/veridas/odrl-profile"))


def test_shipped_rules_are_current():
    folder = v.ROOT / "w3id" / "ids" / "veridas"
    assert (folder / ".htaccess").read_text() == w.htaccess(META, **META["w3id"])
    assert (folder / "README.md").read_text() == w.readme(META, **META["w3id"])
    assert sorted(p.name for p in folder.iterdir()) == [".htaccess", "README.md"]


def test_command_line_writes_both_files(tmp_path, capsys):
    w.main(["--out", str(tmp_path / "veridas"), "--base", BASE, "--name", "Ada Example", "--email", "ada@example.org",
            "--github", "ada-example"])
    assert (tmp_path / "veridas" / ".htaccess").read_text() == w.htaccess(META, **ARGS)
    assert (tmp_path / "veridas" / "README.md").read_text() == w.readme(META, **ARGS)


def test_command_line_takes_the_maintainer_from_the_metadata(tmp_path, monkeypatch):
    w.main(["--out", str(tmp_path / "t")])
    assert (tmp_path / "t" / ".htaccess").read_text() == w.htaccess(META, **META["w3id"])
    monkeypatch.setattr(b, "load_metadata", lambda: {k: x for k, x in META.items() if k != "w3id"})
    with pytest.raises(SystemExit):
        w.main(["--out", str(tmp_path / "x"), "--base", BASE])
