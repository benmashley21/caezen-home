"""Which Caezen Home window this is. The main window is the default. A variant runs beside it, for example the
new-look build started with `--variant newlook`: it gets its own single-instance mutex, AppUserModelID and window
title, so both windows can be open at once. The flag wins over the CAEZEN_HOME_VARIANT environment variable.

Nothing here touches Windows; caezen_win and caezen_main use the names this module gives.
"""
import re
from dataclasses import dataclass

BASE_APP_ID = "Caezen.Home"
BASE_MUTEX = "CaezenHomeSingleInstance"
BASE_TITLE = "Caezen Home"
ENV_NAME = "CAEZEN_HOME_VARIANT"
FLAG = "--variant"
TITLES = {"newlook": "Caezen Home (new look)"}
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,23}$")  # a name goes into a mutex name and an AppUserModelID


class VariantError(ValueError):
    """The variant name is not usable; the message is for the log."""


@dataclass(frozen=True)
class Variant:
    name: str = ""

    @property
    def is_variant(self) -> bool:
        return bool(self.name)

    @property
    def mutex_name(self) -> str:
        return f"{BASE_MUTEX}-{self.name}" if self.is_variant else BASE_MUTEX

    @property
    def app_user_model_id(self) -> str:
        return f"{BASE_APP_ID}.{self.name}" if self.is_variant else BASE_APP_ID

    @property
    def title(self) -> str:
        if not self.is_variant:
            return BASE_TITLE
        return TITLES.get(self.name, f"{BASE_TITLE} ({self.name})")


def _flag_value(argv: list):
    """The text after --variant (or --variant=), None when the flag is absent, "" when it has no value."""
    for i, arg in enumerate(argv):
        if arg == FLAG:
            return argv[i + 1] if i + 1 < len(argv) else ""
        if arg.startswith(FLAG + "="):
            return arg[len(FLAG) + 1:]
    return None


def parse_variant(argv, env) -> Variant:
    """argv is the list after the program name; env is a mapping such as os.environ."""
    name = _flag_value(list(argv))
    if name is None:
        name = env.get(ENV_NAME, "")
        if not name.strip():
            return Variant()
    name = name.strip().lower()
    if not NAME_RE.match(name):
        raise VariantError(f"Not a usable variant name: {name!r}. Use a short name of lower-case letters, digits "
                           "and hyphens, starting with a letter.")
    return Variant(name)
