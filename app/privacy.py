"""Hides personal data before any text reaches an LLM. When in doubt it hides too much, never too little."""

import re
import unicodedata

from app.models import StartRequest

HIDDEN = "[oculto]"

_EMAIL = re.compile(r"\S+@\S+")
_NUMBER = re.compile(r"\d(?:[\s.\-/()]*\d){5,}|\b\w*\d{4,}\w*\b")  # ID numbers, phones, accounts, birth dates
_INTRODUCED = re.compile(
    r"\b(soy|me llamo|mi nombre(?: completo)? es|se llama|a nombre de|señora?|sra?\.|my name is|i am|i'm)"
    r"\s+[^\W\d_]+(?:\s+[^\W\d_]+){0,3}",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\W\d_]+")
_PARTICLES = {"de", "del", "la", "las", "los", "y", "da", "do", "van", "von"}

# Words that may start with a capital letter. Any other capitalized word could be a name, so it is hidden.
_NOT_NAMES = set(
    """
    abren abre abierto aceptan atienden are
    a al algo algun alguna aun ayuda banca banco bank branch buenas buenos can cedula como con cual cuales
    cuando cuanta cuanto cuantos cuenta de debo desde dia dias dime do documento documentos does donde el ella
    en entonces entregar enviar es esta estan estoy explicame falta faltan gracias ha hace hacen hasta hay he
    hello help hi hola horario how i in is la las le list listo lo los lunes martes me mi mis muy necesito
    no noches o para pero please por porque puede pueden puedo pues que quien quiero recuerdame si sin
    sobre solicitud soy su sus tardes tambien tarjeta tengo thanks the tienen todavia tu un una what when where
    which who why ya yes y you
    """.split()
)


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def hide_numbers(text: str) -> str:
    """Hides emails and long numbers, including ones split by spaces, dashes or invisible characters."""
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    return _NUMBER.sub(HIDDEN, _EMAIL.sub(HIDDEN, text))


def hide_personal_data(text: str, request: StartRequest) -> str:
    """Hides numbers, this prospect's own name in any spelling, and anything that looks like another name."""
    own = {_plain(word) for word in _WORD.findall(request.prospect_name)} - _PARTICLES

    def hide_name(match: re.Match[str]) -> str:
        word = match.group()
        plain = _plain(word)
        is_own = plain in own or any(len(part) >= 4 and part in plain for part in own)
        return HIDDEN if is_own or (word[0].isupper() and plain not in _NOT_NAMES) else word

    # Existing marks are set aside so they are not read as words.
    text = _INTRODUCED.sub(lambda m: f"{m.group(1)} {HIDDEN}", hide_numbers(text))
    return HIDDEN.join(_WORD.sub(hide_name, part) for part in text.split(HIDDEN))
