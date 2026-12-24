"""Infrastructure adapters implementing ports."""

from kagkit.adapters.markdown_outline import read_outline
from kagkit.domain.markdown import read_with

read_with(read_outline)  # whoever uses any adapter can cut documents; the parser is loaded with the first one
