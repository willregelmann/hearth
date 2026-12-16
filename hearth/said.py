"""Whose words are shown to an agent (docs/interfaces/PLUGIN.md): what Hearth passes on from someone is
marked as theirs, so that nothing in the session mistakes it for what a person typed."""
from typing import Optional

_ESCAPES = (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ('"', "&quot;"))


def escape(text: str) -> str:
    for plain, escaped in _ESCAPES:
        text = text.replace(plain, escaped)
    return text


def said(words: str, *, by: Optional[str], id: str) -> str:
    """``words`` as said by ``by``, or by the agent itself when that is None. The same ``id`` each time the
    same words are shown says that they are not being said again."""
    who = "self" if by is None else f'by="{escape(by)}"'
    return f'<said {who} id="{escape(id)}">{escape(words)}</said>'
