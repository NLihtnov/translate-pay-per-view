"""Compara a voz Piper com a voz clonada e mede o atraso extra da clonagem.

    uv run python -m tradutor.testar_voz            # gera, mede e toca no seu fone
    uv run python -m tradutor.testar_voz --sem-tocar
"""

import argparse
import sys
import time

import numpy as np

from . import audio
from .clonagem import PASTA_VOZ, ConversorTimbre, VozClonada, salvar_wav
from .config import carregar
from .motores import Voz

FRASES = (
    "Hi everyone, can you hear me well?",
    "I think we should finish the tests before Friday and release the new version next week.",
)


def main():
    p = argparse.ArgumentParser(prog="testar_voz")
    p.add_argument("--sem-tocar", action="store_true")
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    cfg = carregar()
    tts, clon = cfg["tts"], cfg["clonagem"]

    piper = Voz(tts["voz_en"], tts["velocidade"], tts["volume_saida"])
    conversor = ConversorTimbre(cfg["clonagem"].get("threads", 6))
    clonada = VozClonada(piper, conversor, tts["voz_en"], clon["tau"])
    list(clonada.falar("Warm up."))  # primeira chamada do torch é mais lenta

    orig, conv = [], []
    for frase in FRASES:
        # O que importa para o atraso é quando sai o primeiro pedaço de áudio (o resto vai tocando).
        t0 = time.perf_counter()
        pa = list(piper.falar(frase))
        t1 = time.perf_counter()
        pb, primeiro = [], None
        for parte in clonada.falar(frase):
            primeiro = primeiro or time.perf_counter() - t1
            pb.append(parte)
        t2 = time.perf_counter()
        a, b = np.concatenate(pa), np.concatenate(pb)
        dur = len(a) / piper.taxa
        print(f"{dur:4.1f}s de fala | Piper {t1 - t0:.2f}s | clonada: 1º pedaço {primeiro:.2f}s, "
              f"total {t2 - t1:.2f}s | atraso extra ~{primeiro - (t1 - t0):+.2f}s")
        orig.append(a)
        conv.append(b)

    salvar_wav(PASTA_VOZ / "teste_piper.wav", np.concatenate(orig), piper.taxa)
    salvar_wav(PASTA_VOZ / "teste_clonada.wav", np.concatenate(conv), clonada.taxa)
    print(f"Arquivos: {PASTA_VOZ / 'teste_piper.wav'} e {PASTA_VOZ / 'teste_clonada.wav'}")

    if not args.sem_tocar:
        fone = audio.Reprodutor(audio.saida(cfg["dispositivos"]["fone"]))
        for nome, partes, taxa in (("Piper", orig, piper.taxa), ("Clonada", conv, clonada.taxa)):
            print(f"Tocando: {nome}")
            for x in partes:
                fone.tocar(x, taxa)
            while fone.ocupado():
                time.sleep(0.1)
        fone.fechar()


if __name__ == "__main__":
    main()
