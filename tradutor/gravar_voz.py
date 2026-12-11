"""Grava ~30 s da sua voz (ou usa um WAV seu) e salva a assinatura do timbre para a clonagem.

    uv run python -m tradutor.gravar_voz                 # grava pelo microfone do config.toml
    uv run python -m tradutor.gravar_voz --arquivo x.wav # usa uma gravação existente (WAV 16 bits)
"""

import argparse
import sys
import threading
import time

import numpy as np
import torch

from . import audio
from .clonagem import REFERENCIA, SE_DESTINO, ConversorTimbre, ler_wav, salvar_wav
from .config import carregar

TEXTO = """Leia em voz alta, no seu tom normal de conversa (pode repetir se acabar antes):

  Oi, tudo bem? Hoje eu quero falar um pouco sobre o projeto e sobre os próximos passos.
  A gente avançou bastante nas últimas semanas, mas ainda tem algumas coisas para ajustar.
  Eu acho que, se a equipe conseguir terminar os testes até sexta, dá para lançar na semana que vem.
  Se alguém tiver alguma dúvida, pode me chamar a qualquer momento, sem problema nenhum.
  Ah, e não esqueçam de revisar o orçamento antes da reunião de segunda-feira.
"""


def gravar(segundos: int, nome_mic: str) -> tuple[np.ndarray, int]:
    mic = audio.microfone(nome_mic)
    print(f"Microfone: {mic['name']}\n\n{TEXTO}")
    input("Aperte Enter e comece a ler...")
    blocos, trava = [], threading.Lock()

    def receber(bloco, taxa):
        with trava:
            blocos.append(bloco.copy())

    cap = audio.Captura(mic, receber)
    cap.iniciar()
    try:
        for restante in range(segundos, 0, -1):
            print(f"\r  gravando... {restante:2d}s ", end="", flush=True)
            time.sleep(1)
    finally:
        cap.parar()
    print("\r  gravação concluída.   ")
    with trava:
        return np.concatenate(blocos), cap.taxa


def main():
    p = argparse.ArgumentParser(prog="gravar_voz")
    p.add_argument("--arquivo", help="WAV 16 bits com a sua voz (no lugar de gravar)")
    p.add_argument("--segundos", type=int, default=30)
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    cfg = carregar()

    if args.arquivo:
        voz, taxa = ler_wav(args.arquivo)
    else:
        voz, taxa = gravar(args.segundos, cfg["dispositivos"]["microfone"])

    pico = float(np.max(np.abs(voz))) if len(voz) else 0.0
    if pico < 0.05:
        sys.exit("Áudio muito baixo ou vazio: confira o microfone (uv run tradutor --dispositivos).")
    voz = voz * (0.9 / pico)  # normaliza o volume
    salvar_wav(REFERENCIA, voz, taxa)

    print("Extraindo o timbre...")
    conversor = ConversorTimbre(cfg["clonagem"].get("threads", 6))
    se = conversor.embedding(voz, taxa)
    torch.save(se, SE_DESTINO)
    print(f"Pronto. Referência em {REFERENCIA}\n"
          f"Para usar: em config.toml, [clonagem] ativa = true. Para testar: uv run python -m tradutor.testar_voz")


if __name__ == "__main__":
    main()
