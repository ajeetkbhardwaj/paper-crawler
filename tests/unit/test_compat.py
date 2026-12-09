from __future__ import annotations

from paper_crawler.contract.compat import (
    extract_ids,
    generate_paper_id,
    kind_of,
    venue_family,
    year_of,
)


def test_kind_of() -> None:
    assert kind_of("arXiv") == "preprint"
    assert kind_of("ICLR 2027 (submission)") == "preprint"
    assert kind_of("NeurIPS 2026") == "published"
    assert kind_of("Zenodo") == "other"
    assert kind_of("") == "other"


def test_venue_family() -> None:
    assert venue_family("ICLR 2027 (submission)") == "ICLR"
    assert venue_family("NeurIPS 2026") == "NeurIPS"
    assert venue_family("ICML 2026-Spring") == "ICML"


def test_extract_ids() -> None:
    ids = extract_ids(
        {
            "Crossref": "https://doi.org/10.1007/s11263-026-03125-2",
            "arXiv": "http://arxiv.org/abs/2502.21012v2",
            "Semantic Scholar": "https://www.semanticscholar.org/paper/Title/42ce0cbffdd39a4058099ed60c7e361db9aa6825",
            "DBLP": "https://dblp.org/rec/conf/nips/Foo26.html",
        }
    )
    assert ids["doi"] == "10.1007/s11263-026-03125-2"
    assert ids["arxiv_id"] == "2502.21012"
    assert ids["s2_id"].startswith("42ce0")
    assert ids["dblp_key"] == "conf/nips/Foo26"


def test_generate_paper_id_precedence() -> None:
    assert generate_paper_id("T", "2026", "V", {"doi": "10.1/x"}) == "doi:10.1/x"
    assert generate_paper_id("T", "2026", "V", {"arxiv_id": "2501.1"}) == "arxiv:2501.1"
    assert generate_paper_id("T", "2026", "V", {"openalex_id": "W123"}) == "openalex:W123"
    assert generate_paper_id("T", "2026", "V", {}) == "T|2026|V"


def test_year_of() -> None:
    assert year_of("2026-11-30") == "2026"
    assert year_of("2026") == "2026"
