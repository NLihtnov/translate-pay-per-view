import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MODELOS = RAIZ / "models"
ARQUIVO_CONFIG = RAIZ / "config.toml"


def carregar(caminho: Path = ARQUIVO_CONFIG) -> dict:
    with open(caminho, "rb") as f:
        return tomllib.load(f)
