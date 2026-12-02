"""Find a paper's data and code availability statements in its JATS full text (see `jats`)."""

from dd_availability_statements.access import CLASSES, Classification, classify
from dd_availability_statements.europe_pmc import EuropePmc, FullText
from dd_availability_statements.identifiers import Identifier
from dd_availability_statements.jats import NotJatsError, Statement, statements

__all__ = [
    "CLASSES",
    "Classification",
    "EuropePmc",
    "FullText",
    "Identifier",
    "NotJatsError",
    "Statement",
    "classify",
    "statements",
]
