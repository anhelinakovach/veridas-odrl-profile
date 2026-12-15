import re

import pytest

import veridas_odrl as v

DOCUMENTS = [p for p in (v.ROOT / "README.md", v.ROOT / "PUBLISHING.md") if p.is_file()]
FORBIDDEN = (r"\btherefore\b", r"\brather than\b", r"\bsingle\b", r"\bonly\b", ";", "--", "—", "–")


def prose(path):
    text = re.sub(r"```.*?```", "", path.read_text(), flags=re.S)
    text = re.sub(r"^\|[\s|:-]+\|$", "", text, flags=re.M)
    return re.sub(r"`[^`]*`", "", text)


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda p: p.name)
def test_documents_follow_the_writing_rules(path):
    text = prose(path)
    for pattern in FORBIDDEN:
        assert re.search(pattern, text, re.I) is None, pattern
    assert len(re.findall(r"\beach\b", text, re.I)) <= 2


def test_commands_of_the_readme_name_existing_files():
    text = (v.ROOT / "README.md").read_text()
    for name in re.findall(r"python (tools/\w+\.py)", text):
        assert (v.ROOT / name).is_file(), name
    for name in re.findall(r"`((?:vocab|examples|tools|tests|site|w3id)/[\w./-]*)`", text):
        assert (v.ROOT / name.rstrip("/")).exists(), name


@pytest.mark.skipif(not (v.ROOT / "PUBLISHING.md").is_file(), reason="the guide stays in the implementation repository")
def test_commands_of_the_publishing_guide_name_existing_files():
    text = (v.ROOT / "PUBLISHING.md").read_text()
    for name in re.findall(r"python (tools/\w+\.py)", text):
        assert (v.ROOT / name).is_file(), name
    for name in re.findall(r"`((?:vocab|tools|tests|site|w3id)/[\w./-]*)`", text):
        assert (v.ROOT / name.rstrip("/")).exists(), name
