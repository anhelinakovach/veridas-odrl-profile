"""Generates the redirect rules and the identifier documentation for the w3id.org registry."""
import argparse
import re
from pathlib import Path

import build_site as b
import veridas_odrl as v

REGISTRY = "https://w3id.org/"
KEYS = ("base", "name", "email", "github")
NEGOTIATED = (("text/turtle", "ontology.ttl"), (r"application/ld\+json", "ontology.jsonld"),
              (r"application/rdf\+xml", "ontology.rdf"))
VERSION = r"([0-9]+(\.[0-9]+)*)"
FILES = "(" + "|".join(re.escape(name) for name in b.ARTIFACT_FILES) + ")"


def identifier_parts(meta):
    """Returns the directory of the registry and the path segments of the profile and of the namespace."""
    parts = []
    for iri in (meta["identifier"], meta["namespace"].rstrip("#")):
        if not iri.startswith(REGISTRY):
            raise ValueError("not a w3id.org identifier: " + iri)
        parts.append(iri[len(REGISTRY):].split("/"))
    (space, profile), (other, namespace) = parts
    if space != other:
        raise ValueError("the profile and the namespace need the same w3id.org directory")
    return space, profile, namespace


def check_arguments(base, name, email, github):
    if not base.startswith("https://") or len(base) <= len("https://"):
        raise ValueError("the base URL must use https")
    if re.search(r"\s", base):
        raise ValueError("the base URL must not contain whitespace")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", github):
        raise ValueError("not a GitHub username: " + github)
    if not name.strip() or "@" not in email:
        raise ValueError("the maintainer needs a name and an email address")


def negotiated(pattern, target):
    lines = []
    for media, file in NEGOTIATED:
        lines += ["RewriteCond %{HTTP_ACCEPT} " + media, "RewriteRule " + pattern + " " + target(file) + " [R=303,L]"]
    return lines + ["RewriteRule " + pattern + " " + target("index.html") + " [R=303,L]"]


def rules(meta, base):
    _, profile, namespace = identifier_parts(meta)
    base = base.rstrip("/")
    lines = ["RewriteEngine on", "", "# Identifiers of the profile and of its namespace, negotiated by media type"]
    lines += negotiated("^(" + profile + "|" + namespace + ")/?$", lambda file: base + "/" + file)
    lines += ["", "# A version of the profile"]
    lines += negotiated("^" + profile + "/" + VERSION + "/?$", lambda file: base + "/$1/" + file)
    lines += ["", "# Conformance shapes", "RewriteRule ^" + profile + "/shapes/?$ " + base + "/shapes.ttl [R=303,L]",
              "", "# Documents of the latest version, of a version and the examples",
              "RewriteRule ^" + profile + "/" + FILES + "$ " + base + "/$1 [R=302,L]",
              "RewriteRule ^" + profile + "/" + VERSION + "/" + FILES + "$ " + base + "/$1/$3 [R=302,L]",
              "RewriteRule ^" + profile + "/examples/([0-9a-z-]+\\.jsonld)$ " + base + "/examples/$1 [R=302,L]",
              "", "# The root of the directory", "RewriteRule ^$ " + base + "/index.html [R=302,L]"]
    return lines


def htaccess(meta, base, name, email, github):
    check_arguments(base, name, email, github)
    space, profile, namespace = identifier_parts(meta)
    header = [
        "# # /{}/".format(space),
        "#",
        "# Persistent identifiers of the {}.".format(meta["title"]),
        "#",
        "# {}{}/{} identifies the profile and {}{}/{} its namespace.".format(REGISTRY, space, profile, REGISTRY, space, namespace),
        "# Both redirect, by content negotiation, to the specification and to the vocabulary",
        "# of the profile, which are hosted at {}/".format(base.rstrip("/")),
        "#",
        "# ## Contact",
        "# This space is administered by:",
        "#",
        "# " + name,
        "# " + email,
        "# GitHub username: " + github,
        "",
    ]
    return "\n".join(header + rules(meta, base)) + "\n"


def readme(meta, base, name, email, github):
    check_arguments(base, name, email, github)
    space, profile, namespace = identifier_parts(meta)
    lines = [
        "# /{}/".format(space), "",
        "Persistent identifiers of the {}.".format(meta["title"]), "",
        "- `{}{}/{}` identifies the profile.".format(REGISTRY, space, profile),
        "- `{}{}/{}` identifies its namespace.".format(REGISTRY, space, namespace),
        "- Both redirect, by content negotiation, to the specification and to the vocabulary at <{}/>.".format(base.rstrip("/")),
        "", "## Contacts", "",
        "- " + name, "  - <{}>".format(email), "  - GitHub: [@{0}](https://github.com/{0})".format(github), "",
    ]
    return "\n".join(lines)


def write(out, meta, base, name, email, github):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / ".htaccess").write_text(htaccess(meta, base, name, email, github))
    (out / "README.md").write_text(readme(meta, base, name, email, github))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", help="directory ids/<identifier> of the registry clone")
    for key in KEYS:
        parser.add_argument("--" + key, help="overrides the value of w3id in vocab/metadata.json")
    args = parser.parse_args(argv)
    meta = b.load_metadata()
    values = {key: getattr(args, key) or meta.get("w3id", {}).get(key) for key in KEYS}
    missing = [key for key, value in values.items() if not value]
    if missing:
        parser.error("missing " + ", ".join("--" + key for key in missing))
    default = v.ROOT / "w3id" / "ids" / identifier_parts(meta)[0]
    print(write(args.out or default, meta, values["base"], values["name"], values["email"], values["github"]))


if __name__ == "__main__":
    main()
