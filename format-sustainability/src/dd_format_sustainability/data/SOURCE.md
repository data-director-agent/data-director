# Source of the format descriptions

The records this library reads are built on each installation by `dd-format-sustainability fetch`
(or `dd-sources prepare`) from the Library of Congress's
[Sustainability of Digital Formats](https://www.loc.gov/preservation/digital/formats/) format
descriptions, downloaded as XML from <https://www.loc.gov/preservation/digital/formats/fddXML.zip>
([Format descriptions as XML](https://www.loc.gov/preservation/digital/formats/fdd/fdd_xml_info.shtml)).
`fdd.jsonl.gz` holds one line per description: its identifier, names, status, date, PRONOM
identifiers, media types, file extensions and the text of its sustainability factors.
`manifest.json` records the date the zip was retrieved and the SHA-256 of the zip and of the
records built from it.

None of these files is committed to the source repository or included in a package. The Library of
Congress states no terms of use for the descriptions. They are largely a work of the United States
Government, which is not subject to copyright in the United States (17 U.S.C. § 105), but some have
outside contributors, and their status elsewhere is not stated. The Data Director's review of its
external sources therefore adopted them with no redistributed copy until the Library confirms the
rights (data-director-agent/data-director#952), TODO(#1656).

Source: Library of Congress, Sustainability of Digital Formats.
