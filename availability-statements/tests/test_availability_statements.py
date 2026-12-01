"""Statements found in each place JATS puts them, classified by rule, and read from Europe PMC
through a mocked network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from dd_availability_statements import CLASSES, EuropePmc, NotJatsError, classify, statements
from dd_availability_statements.access import rules
from dd_availability_statements.cli import main, report
from dd_availability_statements.identifiers import Identifier, bare_doi, identifiers_in_text

XLINK = 'xmlns:xlink="http://www.w3.org/1999/xlink"'


def article(body: str = "", back: str = "", meta: str = "") -> bytes:
    return (
        f"<article {XLINK}><front><article-meta>{meta}</article-meta></front>"
        f"<body>{body}</body><back>{back}</back></article>"
    ).encode()


def one(jats: bytes) -> dict[str, Any]:
    [found] = [s.document() for s in statements(jats)]
    return found


@pytest.mark.parametrize(
    ("jats", "source"),
    [
        (
            article(
                back='<sec sec-type="data-availability"><title>Data availability</title>'
                "<p>Data are in Zenodo.</p></sec>"
            ),
            "sec[@sec-type='data-availability']",
        ),
        (
            article(
                back='<notes notes-type="data-availability"><p>Data are in Zenodo.</p></notes>'
            ),
            "notes[@notes-type='data-availability']",
        ),
        (
            article(
                back='<fn-group><fn fn-type="data-availability"><p>Data are in Zenodo.</p>'
                "</fn></fn-group>"
            ),
            "fn[@fn-type='data-availability']",
        ),
        (
            article(
                meta="<custom-meta-group><custom-meta><meta-name>Data Availability</meta-name>"
                "<meta-value>Data are in Zenodo.</meta-value></custom-meta></custom-meta-group>"
            ),
            "custom-meta",
        ),
        (
            article(
                body="<sec><title>Availability of data and materials</title>"
                "<p>Data are in Zenodo.</p></sec>"
            ),
            "sec[title]",
        ),
    ],
    ids=["sec-type", "notes-type", "fn-type", "custom-meta", "title"],
)
def test_a_statement_is_found_wherever_jats_puts_it(jats: bytes, source: str) -> None:
    found = one(jats)
    assert found["source"] == source
    assert "Zenodo" in found["text"] and "availab" not in found["text"].lower()
    assert found["access"] == "repository"


def test_a_paper_without_a_statement_has_none() -> None:
    jats = article(body="<sec><title>Methods</title><p>We measured things.</p></sec>")
    assert statements(jats) == []


def test_a_statement_repeated_elsewhere_is_listed_once() -> None:
    # As in PLOS papers (custom-meta and a note) and Europe PMC's appended copy.
    text = "All relevant data are within the paper."
    jats = article(
        meta="<custom-meta-group><custom-meta><meta-name>Data Availability</meta-name>"
        f"<meta-value>{text}</meta-value></custom-meta></custom-meta-group>",
        back=f'<sec sec-type="data-availability-statement"><p>{text.upper()}</p></sec>',
    )
    [found] = statements(jats)
    assert found.source == "custom-meta"
    assert found.also_at == ["sec[@sec-type='data-availability-statement']"]


def test_a_sentence_merely_mentioning_the_paper_is_not_within_it() -> None:
    result = classify("The tools used in this paper are listed in Table 1.", [])
    assert "within_paper" not in result.classes


def test_a_statement_inside_another_is_read_once() -> None:
    jats = article(
        back='<sec sec-type="data-availability"><title>Data availability</title>'
        "<sec><title>Code availability</title><p>Code is on GitHub.</p></sec></sec>"
    )
    [found] = statements(jats)
    assert found.kind == "data" and "GitHub" in found.text


def test_data_and_code_statements_are_told_apart() -> None:
    jats = article(
        back='<sec sec-type="data-availability"><p>Data on request.</p></sec>'
        '<sec sec-type="code-availability"><p>Code on request.</p></sec>'
        "<sec><title>Data and code availability</title><p>Both on request.</p></sec>"
    )
    assert [s.kind for s in statements(jats)] == ["data", "code", "combined"]


def test_the_same_words_for_data_and_code_are_one_statement_about_both() -> None:
    jats = article(
        back="<sec><title>Code availability</title><p>On request.</p></sec>"
        '<sec sec-type="data-availability-statement"><p>On request.</p></sec>'
    )
    [found] = statements(jats)
    assert found.kind == "combined" and found.also_at


def test_identifiers_are_read_from_links_markup_and_text() -> None:
    jats = article(
        back='<sec sec-type="data-availability"><p>Data are at '
        '<ext-link ext-link-type="uri" xlink:href="https://doi.org/10.5281/ZENODO.123">'
        "Zenodo</ext-link>, sequences under "
        '<ext-link ext-link-type="gen">PRJNA1</ext-link>, code at '
        "https://github.com/lab/tool. See also doi:10.6084/m9.figshare.9.</p></sec>"
    )
    found = one(jats)
    assert [(i["kind"], i["value"]) for i in found["identifiers"]] == [
        ("doi", "10.5281/zenodo.123"),
        ("accession", "PRJNA1"),
        ("url", "https://github.com/lab/tool"),
        ("doi", "10.6084/m9.figshare.9"),
    ]
    assert found["identifiers"][1]["scheme"] == "gen"


@pytest.mark.parametrize(
    ("text", "access"),
    [
        ("The data have been deposited in the Dryad repository.", "repository"),
        ("Processed data is available for download from the IgMAT repository.", "repository"),
        ("Data are available at https://lab.example.org/data.", "linked"),
        ("Data cannot be made publicly available because of participant consent.", "restricted"),
        ("Data are available from the corresponding author on reasonable request.", "on_request"),
        (
            "All data are included in this article and its supplementary information.",
            "within_paper",
        ),
        ("Not applicable: no new data were generated.", "not_applicable"),
        (
            "No custom code was used in this paper, and all of the programs used were publicly "
            "available.",
            "not_applicable",
        ),
        (
            "All relevant data are within the paper and its Supporting Information files.",
            "within_paper",
        ),
        ("Please see the methods.", "unclear"),
    ],
)
def test_each_access_class_has_a_rule(text: str, access: str) -> None:
    result = classify(text, identifiers_in_text(text))
    assert result.access == access
    assert (access == "unclear") == (result.rules == ())


def test_a_statement_that_says_several_things_keeps_every_class() -> None:
    text = (
        "Processed data are in Zenodo (10.5281/zenodo.1). Raw data are not publicly available "
        "to protect participants' privacy, and are available on request."
    )
    result = classify(text, identifiers_in_text(text))
    assert result.access == "repository"
    assert {"repository", "restricted", "on_request"} <= set(result.classes)
    assert result.justified is True and result.reasons


def test_a_restriction_without_a_reason_is_not_justified() -> None:
    result = classify("The data are restricted.", [])
    assert result.access == "restricted" and result.justified is False
    assert classify("Data are in Zenodo.", []).justified is None


def test_every_rule_names_a_class_and_compiles() -> None:
    access, reasons = rules()
    assert access and reasons
    assert all(rule.access in CLASSES for rule in access)


def test_identifiers_at_repositories_are_told_from_other_links() -> None:
    assert Identifier("doi", "10.5281/zenodo.1").at_repository()
    assert Identifier("url", "https://github.com/a/b").at_repository()
    assert Identifier("url", "https://researchdata.example.ac.uk/1").at_repository()
    assert not Identifier("url", "https://lab.example.org/data").at_repository()
    assert not Identifier("url", "https://github.com.evil.example/x").at_repository()
    assert not Identifier("doi", "10.1000/journal.1").at_repository()


@pytest.mark.parametrize(
    ("value", "doi"),
    [
        ("10.5281/ZENODO.1.", "10.5281/zenodo.1"),
        ("https://doi.org/10.5281/zenodo.1", "10.5281/zenodo.1"),
        ("doi: 10.1234/x)", "10.1234/x"),
        ("not a doi", None),
    ],
)
def test_dois_are_bare_and_lower_case(value: str, doi: str | None) -> None:
    assert bare_doi(value) == doi


def test_xml_entities_are_not_expanded() -> None:
    jats = (
        b'<?xml version="1.0"?><!DOCTYPE article [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        b'<article><back><sec sec-type="data-availability"><p>Data &x; on request.</p>'
        b"</sec></back></article>"
    )
    found = one(jats)
    assert "root:" not in found["text"]


def test_input_that_is_not_xml_is_refused() -> None:
    with pytest.raises(NotJatsError):
        statements(b"%PDF-1.7 not xml")


PAPER_DOI = "10.1000/paper.1"
SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
FULL_TEXT = "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC123/fullTextXML"
JATS = article(back='<sec sec-type="data-availability"><p>Data are on request.</p></sec>')


def europe_pmc(full_text: int | bytes = JATS, pmcid: str | None = "PMC123") -> EuropePmc:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url.copy_with(query=None))
        if url == SEARCH:
            assert request.url.params["query"] == f'DOI:"{PAPER_DOI}"'
            hits = [{"doi": PAPER_DOI.upper(), "pmcid": pmcid}] if pmcid else []
            return httpx.Response(200, json={"resultList": {"result": hits}})
        if url == FULL_TEXT:
            if isinstance(full_text, int):
                return httpx.Response(full_text)
            return httpx.Response(200, content=full_text)
        return httpx.Response(404)

    return EuropePmc(transport=httpx.MockTransport(handler), sleep=lambda _: None)


def test_the_report_names_the_article_type(tmp_path: Path) -> None:
    path = tmp_path / "correction.xml"
    path.write_bytes(b'<article article-type="correction"><body><p>Erratum.</p></body></article>')
    result = report(str(path), europe_pmc())
    assert result["article_type"] == "correction" and result["statement_present"] is False


def test_a_doi_is_read_through_its_pmcid() -> None:
    result = report(f"https://doi.org/{PAPER_DOI}", europe_pmc())
    assert result["outcome"] == "found" and result["pmcid"] == "PMC123"
    assert result["statement_present"] is True
    assert result["statements"][0]["access"] == "on_request"


@pytest.mark.parametrize(
    ("client", "outcome"),
    [
        (europe_pmc(pmcid=None), "not_found"),
        (europe_pmc(full_text=404), "no_full_text"),
        (europe_pmc(full_text=503), "unavailable"),
        (europe_pmc(full_text=b"not xml"), "not_jats"),
    ],
    ids=["no-pmcid", "no-full-text", "unavailable", "not-xml"],
)
def test_a_paper_that_cannot_be_read_is_an_outcome(client: EuropePmc, outcome: str) -> None:
    result = report(PAPER_DOI, client)
    assert result["outcome"] == outcome
    assert result["statement_present"] is None and result["statements"] == []


def test_the_command_reads_a_local_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "paper.xml"
    path.write_bytes(JATS)
    assert main([str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["statements"][0]["access"] == "on_request"
