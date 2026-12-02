"""A read-only MCP server for the Library of Congress's format descriptions (README.md).

Looks a file format's description up by its identifier, or finds the descriptions that list a
PRONOM identifier, media type or extension, in the build `dd-format-sustainability` makes where
it is installed, answering small structured records an MCP client, such as the Data Director's
tool gateway, can hash and cite. It reaches no network.
"""
