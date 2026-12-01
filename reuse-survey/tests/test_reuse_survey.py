"""Papers surveyed end to end through a mocked network, the criteria they give, and agreement with
hand-coded labels."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from dd_artefact_fetch import Client
from dd_availability_statements import EuropePmc
from dd_mcp_pid.caching import lookups
from dd_mcp_pid.dois import Crossref, DataCite
from dd_mcp_pid.http import Http
from dd_reuse_survey import COLUMNS, Options, Services, agreement, kappa, rows, survey_paper
from dd_reuse_survey.cli import Pace, main, papers, run, write_criteria

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
PAPER = "10.1000/paper.1"
PLAIN = "10.1000/paper.2"
CLOSED = "10.1000/paper.3"
DATASET = "10.5281/zenodo.123"
README = b"# Data\n"
TABLE = b"a,b\n1,2\n"


def jats(doi: str, statement: str) -> bytes:
    return (
        '<article article-type="research-article" xmlns:xlink="http://www.w3.org/1999/xlink">'
        f'<front><article-meta><article-id pub-id-type="doi">{doi}</article-id></article-meta>'
        f'</front><back><sec sec-type="data-availability"><p>{statement}</p></sec></back>'
        "</article>"
    ).encode()


def md5(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


ROUTES: dict[str, Any] = {
    f"{EPMC}/PMC1/fullTextXML": jats(
        PAPER, f"The data are deposited in Zenodo: https://doi.org/{DATASET}."
    ),
    f"{EPMC}/PMC2/fullTextXML": jats(PLAIN, "Data are available on reasonable request."),
    f"{EPMC}/PMC3/fullTextXML": 404,
    f"https://api.datacite.org/dois/{DATASET}": {
        "data": {
            "attributes": {
                "doi": DATASET,
                "types": {"resourceTypeGeneral": "Dataset"},
                "version": "1.0",
                "rightsList": [{"rightsIdentifier": "cc-by-4.0", "rightsIdentifierScheme": "SPDX"}],
                "relatedIdentifiers": [
                    {
                        "relationType": "IsSupplementTo",
                        "relatedIdentifier": PAPER,
                        "relatedIdentifierType": "DOI",
                    }
                ],
            }
        }
    },
    f"https://api.crossref.org/works/{PAPER}": {
        "message": {"DOI": PAPER, "type": "journal-article", "title": ["A paper"]}
    },
    "https://zenodo.org/api/records/123": {
        "files": [
            {
                "key": name,
                "size": len(data),
                "checksum": f"md5:{md5(data)}",
                "links": {"self": f"https://zenodo.org/api/records/123/files/{name}/content"},
            }
            for name, data in (("README.md", README), ("table.csv", TABLE))
        ]
    },
    "https://zenodo.org/api/records/123/files/README.md/content": README,
    "https://zenodo.org/api/records/123/files/table.csv/content": TABLE,
}
PMCIDS = {PAPER: "PMC1", PLAIN: "PMC2", CLOSED: "PMC3"}


def handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url.copy_with(query=None))
    if url == f"{EPMC}/search":
        doi = request.url.params["query"].removeprefix('DOI:"').removesuffix('"')
        found = [{"doi": doi, "pmcid": PMCIDS[doi]}] if doi in PMCIDS else []
        return httpx.Response(200, json={"resultList": {"result": found}})
    answer = ROUTES.get(url, 404)
    if isinstance(answer, int):
        return httpx.Response(answer)
    if isinstance(answer, dict):
        return httpx.Response(200, json=answer)
    return httpx.Response(200, content=answer)


@pytest.fixture
def services() -> Services:
    transport = httpx.MockTransport(handler)
    return Services(
        europe_pmc=EuropePmc(transport=transport, sleep=lambda _: None),
        datacite=DataCite(http=Http("DataCite", transport=transport, pauses=())),
        crossref=Crossref(http=Http("Crossref", transport=transport, pauses=())),
        fetcher=Client(transport=transport, waits=(), sleep=lambda _: None),
        cache=lookups(None),
    )


@pytest.fixture
def options(tmp_path: Path) -> Options:
    return Options(work=tmp_path / "work")


def test_a_paper_citing_a_dataset_that_links_back_meets_those_criteria(
    services: Services, options: Options
) -> None:
    result = survey_paper(PAPER, services, options)
    assert result["full_text"]["outcome"] == "found"
    assert result["paper_record_outcome"] == "found"
    [row] = rows(result)
    assert row["artefact"] == DATASET
    for column in ("statement_present", "identifier_cited", "identifier_resolves"):
        assert row[column] == "met", column
    assert (row["statement_access"], row["artefact_type"]) == ("repository", "Dataset")
    assert (row["licence_declared"], row["licence_spdx"]) == ("met", "cc-by-4.0")
    assert (row["links_back"], row["versioned"], row["fetch_outcome"]) == ("met", "met", "fetched")
    assert row["readme"] == "met" and row["licence"] == "not_met"
    assert not any(options.work.iterdir())  # downloads are removed after checking


def test_a_paper_whose_data_are_on_request_has_no_artefact_row(
    services: Services, options: Options
) -> None:
    [row] = rows(survey_paper(PLAIN, services, options))
    assert row["artefact"] == "" and row["statement_access"] == "on_request"
    assert row["identifier_cited"] == "not_met" and row["links_back"] == "not_applicable"


def test_a_paper_without_open_full_text_is_unknown_not_lacking(
    services: Services, options: Options
) -> None:
    [row] = rows(survey_paper(CLOSED, services, options))
    assert row["statement_present"] == "unknown" and row["readme"] == "unknown"


def test_every_row_has_every_column(services: Services, options: Options) -> None:
    for paper in (PAPER, PLAIN, CLOSED):
        for row in rows(survey_paper(paper, services, options)):
            assert tuple(row) == COLUMNS


def test_a_run_writes_results_and_criteria_and_resumes(
    services: Services, options: Options, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    assert run([PAPER, PLAIN], out, services, options, Pace(delay=0)) == 2
    assert run([PAPER, PLAIN, CLOSED], out, services, options, Pace(resume=True, delay=0)) == 1
    lines = (out / "results.jsonl").read_text().splitlines()
    assert [json.loads(line)["paper"] for line in lines] == [PAPER, PLAIN, CLOSED]
    assert write_criteria(out) == 3
    with (out / "criteria.csv").open() as stream:
        assert tuple(csv.DictReader(stream).fieldnames or ()) == COLUMNS


def test_a_resumed_run_retries_papers_europe_pmc_could_not_answer(
    services: Services, options: Options, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    ROUTES[f"{EPMC}/PMC2/fullTextXML"], saved = 503, ROUTES[f"{EPMC}/PMC2/fullTextXML"]
    try:
        run([PAPER, PLAIN], out, services, options, Pace(delay=0))
    finally:
        ROUTES[f"{EPMC}/PMC2/fullTextXML"] = saved
    assert run([PAPER, PLAIN], out, services, options, Pace(resume=True, delay=0)) == 1
    records = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
    assert [(r["paper"], r["full_text"]["outcome"]) for r in records] == [
        (PAPER, "found"),
        (PLAIN, "found"),
    ]


def test_papers_are_read_from_a_paper_doi_or_pmcid_column(tmp_path: Path) -> None:
    path = tmp_path / "papers.csv"
    path.write_text(f"title,doi\nA,{PAPER}\nB,\nC,{PAPER}\nD,{PLAIN}\n")
    assert papers(path) == [PAPER, PLAIN]
    path.write_text("title\nA\n")
    with pytest.raises(ValueError):
        papers(path)


@pytest.mark.parametrize(
    ("pairs", "expected"),
    [
        ([("met", "met"), ("not_met", "not_met")], 1.0),
        ([("met", "not_met"), ("not_met", "met")], -1.0),
        # Cohen's 2x2 example: 20 yes-yes, 5 yes-no, 10 no-yes, 15 no-no; kappa = 0.4.
        ([("y", "y")] * 20 + [("y", "n")] * 5 + [("n", "y")] * 10 + [("n", "n")] * 15, 0.4),
    ],
)
def test_kappa_on_known_tables(pairs: list[tuple[str, str]], expected: float) -> None:
    assert kappa(pairs) == pytest.approx(expected)


def test_kappa_is_undefined_when_chance_agreement_is_total() -> None:
    assert kappa([("met", "met")] * 3) is None
    assert kappa([]) is None


def test_agreement_skips_blank_labels_and_lists_disagreements(tmp_path: Path) -> None:
    criteria = tmp_path / "criteria.csv"
    with criteria.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        for paper, present in (("p1", "met"), ("p2", "not_met"), ("p3", "met")):
            writer.writerow(
                dict.fromkeys(COLUMNS, "") | {"paper": paper, "statement_present": present}
            )
    labels = tmp_path / "labels.csv"
    labels.write_text(
        "paper,artefact,statement_present,readme\np1,,met,\np2,,met,\np3,,,met\np9,,met,\n"
    )
    report = agreement(labels, criteria)
    present = report["criteria"]["statement_present"]
    assert (present["n"], present["agreement"]) == (2, 0.5)
    assert present["disagreements"] == [
        {"paper": "p2", "artefact": "", "label": "met", "survey": "not_met"}
    ]
    assert report["criteria"]["readme"]["n"] == 1
    assert report["unmatched"] == [("p9", "")]


def test_the_agree_command_prints_a_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    criteria = tmp_path / "criteria.csv"
    criteria.write_text(",".join(COLUMNS) + "\n" + "p1" + "," * (len(COLUMNS) - 1) + "\n")
    labels = tmp_path / "labels.csv"
    labels.write_text("paper,artefact,statement_present\np1,,met\n")
    out = tmp_path / "agreement.json"
    assert main(["agree", str(labels), str(criteria), "-o", str(out)]) == 0
    assert "statement_present" in capsys.readouterr().out
    assert json.loads(out.read_text())["criteria"]["statement_present"]["n"] == 1
