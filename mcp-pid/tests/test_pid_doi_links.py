"""What a DOI record says about the work's licence, version and related works: what lets a
reader go from a paper to its data or software and back (README.md, "DOI records")."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pid_support import CROSSREF_DOI, DATACITE_DOI, built_registry, registries

from dd_mcp_pid.dois import MAX_RELATED, DoiRecord, _crossref_record, _datacite_record

DATASET = "10.5281/zenodo.123"
ARTICLE = "10.1000/article.1"


def datacite(**attrs: Any) -> DoiRecord:
    return _datacite_record(DATASET, {"doi": DATASET, **attrs})


def crossref(**msg: Any) -> DoiRecord:
    return _crossref_record(ARTICLE, {"DOI": ARTICLE, **msg})


def test_a_datacite_record_names_its_licence_by_spdx_id_where_given_else_by_uri() -> None:
    record = datacite(
        rightsList=[
            {
                "rights": "Creative Commons Attribution 4.0 International",
                "rightsUri": "https://creativecommons.org/licenses/by/4.0/legalcode",
                "rightsIdentifier": "cc-by-4.0",
                "rightsIdentifierScheme": "SPDX",
            },
            {"rights": "Open access", "rightsUri": "info:eu-repo/semantics/openAccess"},
            {"rights": "No URI or identifier"},
        ]
    )
    assert record.licences == ["cc-by-4.0", "info:eu-repo/semantics/openAccess"]


def test_a_datacite_record_links_to_the_article_it_supplements_and_its_versions() -> None:
    record = datacite(
        version=2,
        relatedIdentifiers=[
            {
                "relationType": "IsSupplementTo",
                "relatedIdentifier": f"https://doi.org/{ARTICLE.upper()}",
                "relatedIdentifierType": "DOI",
            },
            {
                "relationType": "IsVersionOf",
                "relatedIdentifier": "10.5281/zenodo.122",
                "relatedIdentifierType": "DOI",
            },
            {
                "relationType": "IsSupplementTo",
                "relatedIdentifier": "https://github.com/example/code/tree/v2",
                "relatedIdentifierType": "URL",
            },
            {"relationType": "References"},  # no identifier: left out
        ],
    )
    assert record.version == "2"
    assert [(r.relation, r.identifier_type) for r in record.related] == [
        ("IsSupplementTo", "DOI"),
        ("IsVersionOf", "DOI"),
        ("IsSupplementTo", "URL"),
    ]
    assert record.related[0].identifier == ARTICLE  # bare and lower-case, so it matches exactly


def test_a_crossref_record_gives_each_licence_once_and_every_relation() -> None:
    record = crossref(
        license=[
            {"URL": "https://creativecommons.org/licenses/by/4.0", "content-version": "tdm"},
            {"URL": "https://creativecommons.org/licenses/by/4.0", "content-version": "vor"},
        ],
        relation={
            "is-supplemented-by": [{"id-type": "doi", "id": DATASET.upper()}],
            "has-preprint": [{"id-type": "doi", "id": "10.1101/x"}, {"id-type": "doi"}],
        },
    )
    assert record.licences == ["https://creativecommons.org/licenses/by/4.0"]
    assert [(r.relation, r.identifier) for r in record.related] == [
        ("is-supplemented-by", DATASET),
        ("has-preprint", "10.1101/x"),
    ]
    assert record.version is None


def test_a_record_without_them_has_no_licences_version_or_related_works() -> None:
    for record in (datacite(), crossref(), crossref(relation="not an object")):
        assert (record.licences, record.version, record.related) == ([], None, [])


def test_related_works_are_capped() -> None:
    many = [
        {
            "relationType": "IsCitedBy",
            "relatedIdentifier": f"10.1/{n}",
            "relatedIdentifierType": "DOI",
        }
        for n in range(MAX_RELATED + 5)
    ]
    assert len(datacite(relatedIdentifiers=many).related) == MAX_RELATED


def test_a_document_cached_before_these_fields_reads_back() -> None:
    old: dict[str, Any] = {
        "doi": DATASET,
        "agency": "DataCite",
        "title": None,
        "type": "Dataset",
        "publisher": None,
        "publication_year": "2024",
        "creators": [],
        "url": None,
    }
    record = DoiRecord.model_validate(old)
    assert (record.licences, record.version, record.related) == ([], None, [])


def test_the_tools_answer_the_new_fields(tmp_path: Path) -> None:
    by_name = {r.name: r for r in registries(built_registry(tmp_path))}
    for name, doi in (("datacite", DATACITE_DOI), ("crossref", CROSSREF_DOI)):
        result = by_name[name].call("get_doi", {"doi": doi})
        assert result.structured_content is not None
        [record] = result.structured_content["records"]
        assert {"version", "licences", "related"} <= record.keys()
    crossref_record = by_name["crossref"].call("get_doi", {"doi": CROSSREF_DOI})
    assert crossref_record.structured_content is not None
    [found] = crossref_record.structured_content["records"]
    assert found["licences"] and found["related"]
    assert all(r["relation"] and r["identifier"] for r in found["related"])


def test_a_datacite_record_gives_what_an_assessor_checks_without_the_abstract_text() -> None:
    record = datacite(
        creators=[
            {
                "name": "Doe, Jane",
                "nameIdentifiers": [
                    {"nameIdentifier": "https://orcid.org/0000-0002-1825-0097"},
                    {"nameIdentifier": "https://example.org/second"},
                ],
            },
            {"name": "Roe, Richard", "nameIdentifiers": []},
        ],
        subjects=[{"subject": "Hydrology"}, {"subject": "hydrology "}, {"subject": "Hydrology"}],
        formats=["text/csv", "", "application/x-netcdf"],
        descriptions=[
            {"descriptionType": "Methods", "description": "How"},
            {"descriptionType": "Abstract", "description": "What"},
        ],
    )
    assert record.creator_identifiers == ["https://orcid.org/0000-0002-1825-0097"]
    assert record.subjects == ["Hydrology", "hydrology"]
    assert record.formats == ["text/csv", "application/x-netcdf"]
    assert record.has_description is True
    assert "What" not in str(record.document())


def test_a_record_with_none_of_them_gives_empty_lists_and_no_description() -> None:
    for record in (datacite(), crossref()):
        assert (record.subjects, record.formats, record.creator_identifiers) == ([], [], [])
        assert record.has_description is False


def test_a_record_cached_before_these_fields_existed_still_reads() -> None:
    older = {"doi": DATASET, "agency": "DataCite", "creators": [], "licences": [], "related": []}
    assert DoiRecord.model_validate(older).subjects == []
