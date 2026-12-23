# this_file: src/pyxplod/utils.py
"""String helpers for pyxplod."""

import re


def to_snake_case(name: str) -> str:
    """Convert a CamelCase, camelCase or snake_case name to snake_case.

    `file_utils.generate_filename` uses this to name the extracted files.
    """
    # Split an acronym or word from a following capitalised word: HTTPResponse -> HTTP_Response
    split_words = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    # Split a lowercase letter or digit from a following capital: getHTTP -> get_HTTP
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", split_words).lower()
