import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF

import build_site as b
import veridas_odrl as v

ROLES = {"specification", "vocabulary", "schema", "validation", "example", "guidance", "constraints", "mapping"}
MEDIA_BY_EXTENSION = {".html": "text/html", ".ttl": "text/turtle", ".jsonld": "application/ld+json",
                      ".rdf": "application/rdf+xml"}
EXPECTED_ROLE = {"index.html": "specification", "ontology.ttl": "vocabulary", "ontology.jsonld": "vocabulary",
                 "ontology.rdf": "vocabulary", "context.jsonld": "schema", "shapes.ttl": "validation"}


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    return b.build(tmp_path_factory.mktemp("prof") / "out")


def description(site, versioned=False):
    path = site / (b.load_metadata()["version"] if versioned else ".") / "prof.ttl"
    return Graph().parse(path, format="turtle")


def descriptors(graph):
    return sorted(graph.subjects(RDF.type, b.PROF.ResourceDescriptor), key=str)


def test_exactly_one_profile_with_the_identifier_of_the_ontology(site):
    graph = description(site)
    profiles = list(graph.subjects(RDF.type, b.PROF.Profile))
    assert profiles == [URIRef(v.PROFILE_IRI)]
    assert list(graph.objects(profiles[0], b.PROF.isProfileOf)) == [URIRef("http://www.w3.org/ns/odrl/2/core")]


def test_profile_metadata_agrees_with_the_ontology(site):
    graph, profile, node = description(site), v.load_profile(), URIRef(v.PROFILE_IRI)
    for predicate in (DCTERMS.title, DCTERMS.description, DCTERMS.creator, DCTERMS.license, DCTERMS.modified,
                      OWL.versionInfo):
        assert graph.value(node, predicate) == profile.value(node, predicate), predicate


def test_issued_date_appears_only_when_the_metadata_sets_it():
    meta = {k: x for k, x in b.load_metadata().items() if k != "issued"}
    assert (None, DCTERMS.issued, None) not in b.prof_graph(meta, [], False)
    issued = b.prof_graph(dict(meta, issued="2027-01-15"), [], False)
    assert issued.value(URIRef(meta["identifier"]), DCTERMS.issued) == Literal("2027-01-15", datatype=b.XSD.date)


def test_every_resource_descriptor_is_complete(site):
    graph = description(site)
    found = descriptors(graph)
    assert found
    assert set(found) == set(graph.objects(URIRef(v.PROFILE_IRI), b.PROF.hasResource))
    for node in found:
        for predicate in (b.PROF.hasRole, b.PROF.hasArtifact, DCTERMS.title, DCTERMS.format, DCTERMS.conformsTo):
            assert len(list(graph.objects(node, predicate))) == 1, (node, predicate)
        role = graph.value(node, b.PROF.hasRole)
        assert str(role).startswith(str(b.ROLE)) and str(role)[len(str(b.ROLE)):] in ROLES


def test_artifacts_are_persistent_identifiers_of_files_in_the_site(site):
    graph, prefix = description(site), v.PROFILE_IRI + "/"
    for node in descriptors(graph):
        artifact = str(graph.value(node, b.PROF.hasArtifact))
        assert artifact.startswith(prefix), artifact
        path = site / artifact[len(prefix):]
        assert path.is_file(), artifact
        assert str(graph.value(node, DCTERMS.format)) == b.MEDIA + MEDIA_BY_EXTENSION[path.suffix]


def test_roles_follow_the_kind_of_file(site):
    graph, prefix = description(site), v.PROFILE_IRI + "/"
    for node in descriptors(graph):
        name = str(graph.value(node, b.PROF.hasArtifact))[len(prefix):]
        role = str(graph.value(node, b.PROF.hasRole))[len(str(b.ROLE)):]
        assert role == EXPECTED_ROLE.get(name, "example"), name


def test_every_published_document_is_described_and_nothing_else(site):
    graph, prefix = description(site), v.PROFILE_IRI + "/"
    described = {str(graph.value(n, b.PROF.hasArtifact))[len(prefix):] for n in descriptors(graph)}
    version = b.load_metadata()["version"]
    published = {str(p.relative_to(site)) for p in site.rglob("*")
                 if p.is_file() and p.relative_to(site).parts[0] not in {".nojekyll", version} and p.name != "prof.ttl"}
    assert described == published


def test_descriptor_iris_dereference_to_the_description_itself(site):
    graph = description(site)
    for node in descriptors(graph):
        assert str(node).startswith(v.PROFILE_IRI + "/prof.ttl#")


def test_versioned_description_pins_the_version_and_omits_examples(site):
    version = b.load_metadata()["version"]
    graph = description(site, versioned=True)
    prefix = v.PROFILE_IRI + "/" + version + "/"
    artifacts = {str(graph.value(n, b.PROF.hasArtifact)) for n in descriptors(graph)}
    assert artifacts and all(a.startswith(prefix) for a in artifacts)
    assert not any("/examples/" in a for a in artifacts)
    for artifact in artifacts:
        assert (site / version / artifact[len(prefix):]).is_file()
    assert graph.value(URIRef(v.PROFILE_IRI), OWL.versionInfo) == Literal(version)


def test_every_example_has_a_descriptor_with_the_example_role(site):
    graph, prefix = description(site), v.PROFILE_IRI + "/examples/"
    artifacts = {str(graph.value(n, b.PROF.hasArtifact)): graph.value(n, b.PROF.hasRole) for n in descriptors(graph)}
    names = {p.name for p in (v.ROOT / "examples").glob("*.jsonld")}
    assert {a[len(prefix):] for a in artifacts if a.startswith(prefix)} == names
    assert {role for a, role in artifacts.items() if a.startswith(prefix)} == {b.ROLE.example}


def test_serialization_is_stable_across_builds(site, tmp_path):
    other = b.build(tmp_path / "again")
    assert (site / "prof.ttl").read_bytes() == (other / "prof.ttl").read_bytes()
