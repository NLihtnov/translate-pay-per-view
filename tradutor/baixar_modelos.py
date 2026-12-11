"""Baixa todos os modelos para ./models (só precisa rodar uma vez)."""

import io
import shutil
import urllib.request
import zipfile

from faster_whisper import download_model
from piper.download_voices import download_voice

from .config import MODELOS, carregar

ARGOS = {
    "en_pt": "https://argos-net.com/v1/translate-en_pt-1_9.argosmodel",
    "pt_en": "https://argos-net.com/v1/translate-pt_en-1_9.argosmodel",
}


def baixar_argos(par: str, url: str) -> None:
    destino = MODELOS / "argos" / par
    if (destino / "model" / "model.bin").exists():
        print(f"[ok] tradução {par}")
        return
    print(f"[..] baixando tradução {par}")
    # O servidor recusa (403) o User-Agent padrão do urllib.
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req) as r:
        dados = r.read()
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        temp = MODELOS / "argos" / f"_{par}"
        shutil.rmtree(temp, ignore_errors=True)
        z.extractall(temp)
    # O zip tem uma pasta raiz (ex.: translate-en_pt-1_9/); só precisamos de model/ e sentencepiece.model.
    raiz = next(p for p in temp.iterdir() if p.is_dir())
    destino.mkdir(parents=True, exist_ok=True)
    shutil.move(str(raiz / "model"), destino / "model")
    shutil.move(str(raiz / "sentencepiece.model"), destino / "sentencepiece.model")
    shutil.rmtree(temp, ignore_errors=True)
    print(f"[ok] tradução {par}")


def main() -> None:
    cfg = carregar()
    MODELOS.mkdir(exist_ok=True)

    for modelo in {cfg["stt"]["modelo_entrada"], cfg["stt"]["modelo_saida"]}:
        print(f"[..] whisper {modelo}")
        download_model(modelo, output_dir=str(MODELOS / f"whisper-{modelo}"))
        print(f"[ok] whisper {modelo}")

    for par, url in ARGOS.items():
        baixar_argos(par, url)

    vozes = MODELOS / "vozes"
    vozes.mkdir(exist_ok=True)
    for voz in (cfg["tts"]["voz_pt"], cfg["tts"]["voz_en"]):
        download_voice(voz, vozes)
        print(f"[ok] voz {voz}")

    print("Modelos prontos.")


if __name__ == "__main__":
    main()
