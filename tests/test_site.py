import json
import re
from html.parser import HTMLParser

import pytest
from rdflib import Graph, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import DCTERMS, OWL, SKOS

import build_site as b
import veridas_odrl as v

VOID = {"meta", "link", "br", "hr", "img", "input"}
PROSE = {"p", "li", "td", "th", "dd", "dt", "h1", "h2", "h3"}
SKIPPED = {"pre", "code", "script", "style", "title"}
FORBIDDEN = (r"\btherefore\b", r"\brather than\b", r"\bsingle\b", r"\bonly\b", ";", "--", "—", "–")


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.ids, self.hrefs, self.prose, self.problems = [], [], [], [], []
        self.depth = {name: 0 for name in SKIPPED}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a" and "href" in attrs:
            self.hrefs.append(attrs["href"])
        if tag in VOID:
            return
        self.stack.append(tag)
        if tag in self.depth:
            self.depth[tag] += 1

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.problems.append("unbalanced </{}> after {}".format(tag, self.stack[-1:]))
            return
        self.stack.pop()
        if tag in self.depth:
            self.depth[tag] -= 1

    def handle_data(self, data):
        if not any(self.depth.values()) and set(self.stack) & PROSE:
            self.prose.append(data)


def parse(html):
    page = Page()
    page.feed(html)
    page.close()
    assert page.problems == [] and page.stack == []
    return page


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    return b.build(tmp_path_factory.mktemp("site") / "out")


@pytest.fixture(scope="module")
def page(site):
    return parse((site / "index.html").read_text())


def test_site_contains_every_artifact_and_example(site):
    for name in b.ARTIFACT_FILES:
        assert (site / name).is_file()
        assert (site / b.load_metadata()["version"] / name).is_file()
    assert sorted(p.name for p in (site / "examples").iterdir()) == sorted(
        p.name for p in (v.ROOT / "examples").glob("*.jsonld"))
    assert not (site / b.load_metadata()["version"] / "examples").exists()
    assert (site / ".nojekyll").is_file()


def test_build_is_reproducible(site, tmp_path):
    other = b.build(tmp_path / "again")
    first = {p.relative_to(site): p.read_bytes() for p in site.rglob("*") if p.is_file()}
    second = {p.relative_to(other): p.read_bytes() for p in other.rglob("*") if p.is_file()}
    assert first == second


def test_committed_site_is_current(site):
    committed = v.ROOT / "site"
    assert committed.is_dir(), "run tools/build_site.py"
    first = {p.relative_to(site): p.read_bytes() for p in site.rglob("*") if p.is_file()}
    second = {p.relative_to(committed): p.read_bytes() for p in committed.rglob("*") if p.is_file()}
    assert first == second


def test_versioned_snapshot_repeats_the_documents(site):
    version = b.load_metadata()["version"]
    for name in ("index.html", "ontology.ttl", "ontology.jsonld", "ontology.rdf", "context.jsonld", "shapes.ttl"):
        assert (site / name).read_bytes() == (site / version / name).read_bytes()


def test_serializations_of_the_vocabulary_are_isomorphic(site):
    reference = v.load_profile()
    for name, fmt in (("ontology.ttl", "turtle"), ("ontology.jsonld", "json-ld"), ("ontology.rdf", "xml")):
        graph = Graph().parse(site / name, format=fmt)
        assert isomorphic(reference, graph), name


def test_round_trip_check_rejects_a_diverging_serialization(monkeypatch):
    profile = v.load_profile()
    other = Graph()
    other += profile
    other.remove((None, SKOS.definition, None))
    monkeypatch.setattr(b, "ontology_rdfxml", lambda graph: other.serialize(format="xml"))
    with pytest.raises(SystemExit):
        b.check_roundtrip(profile)


def test_context_and_shapes_are_copies_of_the_sources(site):
    assert (site / "context.jsonld").read_text() == (v.ROOT / "vocab" / "context.jsonld").read_text()
    assert (site / "shapes.ttl").read_text() == (v.ROOT / "vocab" / "shapes.ttl").read_text()
    for path in (v.ROOT / "examples").glob("*.jsonld"):
        assert (site / "examples" / path.name).read_text() == path.read_text()


def test_html_is_balanced_and_ids_are_unique(page):
    assert len(page.ids) == len(set(page.ids))


def test_every_term_of_the_profile_has_an_anchor(page):
    profile = v.load_profile()
    names = set()
    for collection in ("ActionCollection", "LeftOperandCollection", "ClassCollection",
                       "PropertyCollection"):
        names |= {b.local(n) for n in profile.objects(v.VERIDAS[collection], SKOS.member)}
    assert names and names <= set(page.ids)
    section_ids = {i for i in page.ids if i not in names}
    assert section_ids.isdisjoint(names)


def test_internal_links_resolve(site, page):
    for href in page.hrefs:
        if href.startswith("#"):
            assert href[1:] in page.ids, href
        elif not href.startswith("http"):
            assert (site / href).is_file(), href


def test_artifact_links_use_the_persistent_identifier(page):
    meta = b.load_metadata()
    assert meta["identifier"] + "/" + meta["version"] in page.hrefs
    assert meta["identifier"] in page.hrefs


def test_actions_list_their_slots_in_order(site):
    html = (site / "index.html").read_text()
    profile = v.load_profile()
    for name in b.ACTION_ORDER:
        section = re.search(r'<section class="term" id="{}">(.*?)</section>'.format(name), html, re.S).group(1)
        rows = re.findall(r"<tr><td>(\d+)</td><td class=\"op\"><a href=\"#(\w+)\">", section)
        expected = [(str(p), b.local(o)) for p, o in
                    ((int(profile.value(s, v.VERIDAS.slotPosition)), profile.value(s, v.VERIDAS.slotOperand))
                     for s in profile.objects(v.VERIDAS[name], v.VERIDAS.parameterSlot))]
        assert rows == sorted(expected, key=lambda row: int(row[0]))


def test_action_order_covers_exactly_the_actions_of_the_profile():
    profile = v.load_profile()
    actions = {b.local(n) for n in profile.objects(v.VERIDAS.ActionCollection, SKOS.member)}
    assert set(b.ACTION_ORDER) == actions and len(b.ACTION_ORDER) == len(actions)


def test_definitions_of_the_profile_appear_in_the_page(site):
    html = (site / "index.html").read_text()
    from html import escape
    profile = v.load_profile()
    for node in profile.subjects(SKOS.definition, None):
        assert escape(str(profile.value(node, SKOS.definition))) in html, node


def test_every_example_is_listed_with_its_action(site):
    html = (site / "index.html").read_text()
    for row in b.describe_examples():
        assert 'href="examples/{}"'.format(row["file"]) in html
        assert row["action"] in b.ACTION_ORDER


def test_prose_follows_the_writing_rules(page):
    prose = " ".join(page.prose)
    for pattern in FORBIDDEN:
        assert re.search(pattern, prose, re.I) is None, pattern
    assert len(re.findall(r"\beach\b", prose, re.I)) <= 2


def test_prose_check_detects_violations():
    flawed = parse("<html><body><p>The only way; therefore a single step rather than -- done \u2014 \u2013</p></body></html>")
    assert all(re.search(pattern, " ".join(flawed.prose), re.I) for pattern in FORBIDDEN)
    skipped = parse("<html><body><p>Text <code>only; --</code></p></body></html>")
    assert not any(re.search(pattern, " ".join(skipped.prose), re.I) for pattern in FORBIDDEN)


def test_metadata_agrees_with_the_ontology():
    meta, profile = b.load_metadata(), v.load_profile()
    node = URIRef(meta["identifier"])
    assert meta["identifier"] == v.PROFILE_IRI
    assert meta["namespace"] == str(v.VERIDAS)
    assert str(profile.value(node, OWL.versionInfo)) == meta["version"]
    assert str(profile.value(node, OWL.versionIRI)) == meta["identifier"] + "/" + meta["version"]
    assert str(profile.value(node, DCTERMS.modified)) == meta["modified"]
    assert str(profile.value(node, DCTERMS.creator)) == meta["creator"]
    assert str(profile.value(node, DCTERMS.license)) == meta["license"]
    assert meta["registration"] in {"pending", "registered"}


def test_page_reports_the_registration_state(monkeypatch):
    meta = dict(b.load_metadata())
    model, examples = b.build_model(v.load_profile()), b.describe_examples()
    assert "Registration" not in b.render_html(dict(meta, registration="pending"), model, examples)
    assert "Registered with the W3C ODRL Community Group" in b.render_html(dict(meta, registration="registered"), model, examples)


def test_build_refuses_a_directory_that_it_did_not_create(tmp_path):
    (tmp_path / "keep.txt").write_text("data")
    with pytest.raises(SystemExit):
        b.build(tmp_path)
    assert (tmp_path / "keep.txt").read_text() == "data"


def test_build_replaces_its_own_output(tmp_path):
    out = b.build(tmp_path / "out")
    (out / "stale.txt").write_text("old")
    b.build(out)
    assert not (out / "stale.txt").exists()


def test_rebuild_keeps_the_folders_of_earlier_versions(tmp_path):
    out = b.build(tmp_path / "out")
    earlier = out / "0.0.9"
    earlier.mkdir()
    (earlier / "ontology.ttl").write_text("published")
    (out / b.load_metadata()["version"] / "ontology.ttl").write_text("changed")
    b.build(out)
    assert (earlier / "ontology.ttl").read_text() == "published"
    assert (out / b.load_metadata()["version"] / "ontology.ttl").read_text() != "changed"


def test_json_ld_vocabulary_is_valid_json_with_sorted_graph(site):
    document = json.loads((site / "ontology.jsonld").read_text())
    ids = [node["@id"] for node in document["@graph"]]
    assert ids == sorted(ids)
