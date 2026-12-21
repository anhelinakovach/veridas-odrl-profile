"""Builds the publication site of the VERIDAS ODRL profile from the profile sources."""
import argparse
import json
import re
import shutil
from pathlib import Path
from xml.etree import ElementTree

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup, escape
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.compare import isomorphic, to_canonical_graph
from rdflib.namespace import DCTERMS, OWL, RDF, RDFS, SKOS, XSD

import veridas_odrl as v

PROF = Namespace("http://www.w3.org/ns/dx/prof/")
ROLE = Namespace("http://www.w3.org/ns/dx/prof/role/")
MEDIA = "https://www.iana.org/assignments/media-types/"
ODRL_CORE = URIRef("http://www.w3.org/ns/odrl/2/core")
ACTION_ORDER = ("kAnonymize", "aggregateStatistics", "minimize", "pseudonymize", "assertQuality", "enforceRetention")
NAMESPACES = {"veridas": v.VERIDAS, "odrl": v.ODRL, "xsd": XSD, "rdf": RDF}

ARTIFACTS = (
    {"id": "specification", "title": "Specification", "file": "index.html", "role": ROLE.specification, "media": "text/html",
     "conforms": "https://www.w3.org/TR/html/", "label": "Specification", "format": "HTML"},
    {"id": "vocabulary-turtle", "title": "Vocabulary in Turtle", "file": "ontology.ttl", "role": ROLE.vocabulary, "media": "text/turtle",
     "conforms": "https://www.w3.org/TR/turtle/", "label": "Vocabulary", "format": "Turtle"},
    {"id": "vocabulary-jsonld", "title": "Vocabulary in JSON-LD", "file": "ontology.jsonld", "role": ROLE.vocabulary, "media": "application/ld+json",
     "conforms": "https://www.w3.org/TR/json-ld11/", "label": "Vocabulary", "format": "JSON-LD"},
    {"id": "vocabulary-rdfxml", "title": "Vocabulary in RDF/XML", "file": "ontology.rdf", "role": ROLE.vocabulary, "media": "application/rdf+xml",
     "conforms": "https://www.w3.org/TR/rdf-syntax-grammar/", "label": "Vocabulary", "format": "RDF/XML"},
    {"id": "context", "title": "JSON-LD context", "file": "context.jsonld", "role": ROLE.schema, "media": "application/ld+json",
     "conforms": "https://www.w3.org/TR/json-ld11/", "label": "JSON-LD context", "format": "JSON-LD"},
    {"id": "shapes", "title": "SHACL shapes", "file": "shapes.ttl", "role": ROLE.validation, "media": "text/turtle",
     "conforms": "https://www.w3.org/TR/shacl/", "label": "SHACL shapes", "format": "Turtle"},
    {"id": "profile-description", "title": "Profiles Vocabulary description", "file": "prof.ttl", "role": None, "media": "text/turtle",
     "conforms": "https://www.w3.org/TR/dx-prof/", "label": "Profiles Vocabulary description", "format": "Turtle"},
)
ARTIFACT_FILES = tuple(a["file"] for a in ARTIFACTS)
VERSION_DIRECTORY = re.compile(r"[0-9]+(\.[0-9]+)*")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
CSS = Path(__file__).with_name("templates") / "spec.css"


def date_text(iso):
    year, month, day = (int(part) for part in iso.split("-"))
    return "{} {} {}".format(day, MONTHS[month - 1], year)


def load_metadata():
    return json.loads((v.ROOT / "vocab" / "metadata.json").read_text())


PROFILE_NODE = URIRef(v.PROFILE_IRI)


def local(node):
    return str(node)[len(str(v.VERIDAS)):]


def curie(node):
    text = str(node)
    for prefix, namespace in NAMESPACES.items():
        if text.startswith(str(namespace)):
            return prefix + ":" + text[len(str(namespace)):]
    return text


def ref(node):
    return {"text": curie(node), "href": "#" + local(node) if str(node).startswith(str(v.VERIDAS)) else None}


def text(graph, node, predicate):
    value = graph.value(node, predicate)
    return None if value is None else str(value)


def term(graph, node):
    return {"name": local(node), "label": text(graph, node, RDFS.label), "definition": text(graph, node, SKOS.definition)}


def operand(graph, node):
    row = term(graph, node)
    row.update(operator=curie(graph.value(node, v.VERIDAS.admittedOperator)),
               value=ref(graph.value(node, v.VERIDAS.rightOperandDatatype)),
               is_list=graph.value(node, v.VERIDAS.listValued) == Literal(True),
               ordered=graph.value(node, v.VERIDAS.orderSignificant) == Literal(True))
    return row


def action(graph, node):
    row = term(graph, node)
    included = graph.value(node, v.ODRL.includedIn)
    slots = sorted(
        ((int(graph.value(s, v.VERIDAS.slotPosition)), graph.value(s, v.VERIDAS.slotOperand),
          graph.value(s, v.VERIDAS.slotOptional) == Literal(True))
         for s in graph.objects(node, v.VERIDAS.parameterSlot)), key=lambda slot: slot[0])
    row.update(included_in=ref(included), slots=[
        {"position": position, "operand": operand(graph, lo), "optional": optional} for position, lo, optional in slots])
    return row


def members(graph, collection):
    return sorted(graph.objects(collection, SKOS.member), key=str)


def prop(graph, node):
    row = term(graph, node)
    kinds = {OWL.ObjectProperty: "object", OWL.DatatypeProperty: "datatype", OWL.AnnotationProperty: "annotation"}
    row["kind"] = next(kind for iri, kind in kinds.items() if (node, RDF.type, iri) in graph)
    for key, predicate in (("domain", RDFS.domain), ("range", RDFS.range)):
        value = graph.value(node, predicate)
        row[key] = None if value is None else ref(value)
    return row


def adopted(graph):
    vocabulary = v.odrl_vocabulary()
    rows = []
    for node in graph.objects(PROFILE_NODE, SKOS.member):
        if str(node).startswith(str(v.ODRL)):
            kind = "property" if (node, RDF.type, OWL.ObjectProperty) in vocabulary else "action"
            rows.append({"name": curie(node), "kind": kind, "definition": text(vocabulary, node, SKOS.definition)})
    return sorted(rows, key=lambda row: row["name"])


def build_model(graph):
    actions = [action(graph, v.VERIDAS[name]) for name in ACTION_ORDER]
    left, seen = [], set()
    for entry in actions:
        for slot in entry["slots"]:
            name = slot["operand"]["name"]
            if name not in seen:
                seen.add(name)
                left.append(slot["operand"])
    return {
        "actions": actions, "left_operands": left,
        "classes": [term(graph, n) for n in members(graph, v.VERIDAS.ClassCollection)],
        "properties": [prop(graph, n) for n in members(graph, v.VERIDAS.PropertyCollection)],
        "adopted": adopted(graph),
    }


def describe_examples():
    rows = []
    for path in sorted((v.ROOT / "examples").glob("*.jsonld")):
        document = json.loads(path.read_text())
        (vector,) = v.extract_theta(v.load_policy(path))
        placement = "Obligation of the Policy" if "obligation" in document else "Pre-condition of a Permission"
        rows.append({"file": path.name, "title": document["dct:title"], "description": document["dct:description"],
                     "action": local(vector["action"]), "placement": placement, "source": path.read_text().rstrip("\n")})
    return rows


def ordered(graph):
    """Copies a graph with canonical blank node labels and a fixed triple order, so that serializations repeat."""
    result = Graph()
    for prefix, namespace in graph.namespaces():
        result.bind(prefix, namespace)
    for triple in sorted(to_canonical_graph(graph), key=lambda t: tuple(n.n3() for n in t)):
        result.add(triple)
    return result


def ontology_jsonld(graph):
    context = {"veridas": str(v.VERIDAS), "odrl": str(v.ODRL), "rdf": str(RDF), "rdfs": str(RDFS), "owl": str(OWL),
               "skos": str(SKOS), "dct": str(DCTERMS), "xsd": str(XSD), "vann": "http://purl.org/vocab/vann/"}
    document = json.loads(ordered(graph).serialize(format="json-ld", context=context))
    document["@graph"].sort(key=lambda node: node["@id"])
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def ontology_rdfxml(graph):
    """RDF/XML with the descriptions and their properties in a fixed order, which the rdflib serializer lacks."""
    ordered_graph = ordered(graph)
    for prefix, namespace in ordered_graph.namespaces():
        ElementTree.register_namespace(prefix, str(namespace))
    root = ElementTree.fromstring(ordered_graph.serialize(format="xml"))
    about, node_id = "{%s}about" % RDF, "{%s}nodeID" % RDF
    for description in root:
        description[:] = sorted(description, key=lambda e: (e.tag, sorted(e.attrib.items()), e.text or ""))
    root[:] = sorted(root, key=lambda e: (e.get(about) or e.get(node_id) or "", e.tag))
    ElementTree.indent(root, space="  ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ElementTree.tostring(root, encoding="unicode") + "\n"


def prof_graph(meta, examples, versioned):
    base = meta["identifier"] + "/" + (meta["version"] + "/" if versioned else "")
    profile = v.load_profile()
    node = URIRef(meta["identifier"])
    graph = Graph()
    for prefix, namespace in (("prof", PROF), ("role", ROLE), ("dct", DCTERMS), ("owl", OWL), ("xsd", XSD)):
        graph.bind(prefix, namespace)
    graph.add((node, RDF.type, PROF.Profile))
    for predicate in (DCTERMS.title, DCTERMS.description):
        graph.add((node, predicate, profile.value(node, predicate)))
    graph.add((node, PROF.isProfileOf, ODRL_CORE))
    graph.add((node, DCTERMS.license, URIRef(meta["license"])))
    graph.add((node, OWL.versionInfo, Literal(meta["version"])))
    graph.add((node, DCTERMS.modified, Literal(meta["modified"], datatype=XSD.date)))
    if meta.get("issued"):
        graph.add((node, DCTERMS.issued, Literal(meta["issued"], datatype=XSD.date)))
    resources = [(a["id"], a["role"], a["file"], a["media"], a["conforms"], a["title"] + " of the " + meta["title"])
                 for a in ARTIFACTS if a["role"] is not None]
    if not versioned:
        resources += [("example-" + e["file"].split("-")[0], ROLE.example, "examples/" + e["file"], "application/ld+json",
                       "https://www.w3.org/TR/json-ld11/", "Example policy " + e["title"] + " of the " + meta["title"])
                      for e in examples]
    for name, role, file, media, conforms, title in resources:
        resource = URIRef(base + "prof.ttl#" + name)
        graph.add((node, PROF.hasResource, resource))
        graph.add((resource, RDF.type, PROF.ResourceDescriptor))
        graph.add((resource, PROF.hasRole, role))
        graph.add((resource, PROF.hasArtifact, URIRef(base + file)))
        graph.add((resource, DCTERMS.title, Literal(title, lang="en")))
        graph.add((resource, DCTERMS.format, URIRef(MEDIA + media)))
        graph.add((resource, DCTERMS.conformsTo, URIRef(conforms)))
    return graph


TOKEN = re.compile(r'("(?:\\.|[^"\\])*")(\s*:)?|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|(true|false|null)')


def json_block(source):
    out, last = [], 0
    for match in TOKEN.finditer(source):
        out.append(str(escape(source[last:match.start()])))
        string, colon, number, literal = match.groups()
        if string is not None and colon is not None:
            css = "kw" if string.startswith('"@') else "k"
            out.append(f'<span class="{css}">{escape(string)}</span>{escape(colon)}')
        elif string is not None:
            css = "z" if string.startswith('"veridas:') or "w3id.org/veridas/" in string else "s"
            out.append(f'<span class="{css}">{escape(string)}</span>')
        else:
            out.append(f'<span class="n">{escape(number or literal)}</span>')
        last = match.end()
    out.append(str(escape(source[last:])))
    return Markup('<pre class="json"><code>' + "".join(out).rstrip() + "</code></pre>")


def render_html(meta, model, examples):
    environment = Environment(loader=FileSystemLoader(Path(__file__).with_name("templates")), autoescape=True,
                              undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    environment.filters["json_block"] = json_block
    profile = v.load_profile()
    negatives = json.loads((v.ROOT / "examples" / "negative" / "manifest.json").read_text())
    return environment.get_template("spec.html.j2").render(
        meta=dict(meta, modified_text=date_text(meta["modified"])), model=model, examples=examples,
        artifacts=[a for a in ARTIFACTS if a["file"] != "index.html"], negatives=len(negatives),
        description=text(profile, PROFILE_NODE, DCTERMS.description), css=CSS.read_text(),
        first=examples[0], namespace=meta["namespace"], persistent=meta["identifier"] + "/")


def snapshot(meta, versioned):
    profile = v.load_profile()
    examples = describe_examples()
    files = {
        "index.html": render_html(meta, build_model(profile), examples),
        "ontology.ttl": (v.ROOT / "vocab" / "veridas-profile.ttl").read_text(),
        "ontology.jsonld": ontology_jsonld(profile),
        "ontology.rdf": ontology_rdfxml(profile),
        "context.jsonld": (v.ROOT / "vocab" / "context.jsonld").read_text(),
        "shapes.ttl": (v.ROOT / "vocab" / "shapes.ttl").read_text(),
        "prof.ttl": prof_graph(meta, examples, versioned).serialize(format="turtle"),
    }
    if not versioned:
        for example in examples:
            files["examples/" + example["file"]] = example["source"] + "\n"
    return files


def build(out):
    """Writes the site. The folders of earlier versions stay as they are, since a published version does not change."""
    out = Path(out)
    meta = load_metadata()
    if out.exists() and any(out.iterdir()):
        if not (out / ".nojekyll").exists():
            raise SystemExit("refusing to replace a directory that is not the output of this script: " + str(out))
        for entry in out.iterdir():
            if entry.is_dir() and VERSION_DIRECTORY.fullmatch(entry.name) and entry.name != meta["version"]:
                continue
            shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
    for target, versioned in ((out, False), (out / meta["version"], True)):
        for name, content in snapshot(meta, versioned).items():
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    (out / ".nojekyll").write_text("")
    return out


def check_roundtrip(profile):
    """Raises when a serialization of the ontology differs from the Turtle source."""
    for name, content, fmt in (("ontology.jsonld", ontology_jsonld(profile), "json-ld"),
                               ("ontology.rdf", ontology_rdfxml(profile), "xml")):
        other = Graph().parse(data=content, format=fmt)
        if not isomorphic(profile, other):
            raise SystemExit(name + " differs from the Turtle source")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(v.ROOT / "site"))
    args = parser.parse_args(argv)
    check_roundtrip(v.load_profile())
    print(build(args.out))


if __name__ == "__main__":
    main()
