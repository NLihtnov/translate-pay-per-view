"""Ponto de entrada: carrega tudo, ícone na bandeja e atalhos globais para ligar/desligar cada direção."""

import argparse
import sys
import threading
import winsound

import pystray
from PIL import Image, ImageDraw
from pynput import keyboard

from . import audio
from .config import carregar
from .direcao import Direcao
from .motores import Transcritor, Tradutor, Voz

CORES = {  # (entrada, saída) -> cor do ícone
    (False, False): "#7a7a7a",
    (True, False): "#2f80ed",
    (False, True): "#f2994a",
    (True, True): "#27ae60",
}


def desenhar_icone(entrada: bool, saida: bool) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, 60, 60), fill=CORES[(entrada, saida)])
    d.text((20, 20), "T", fill="white", font_size=28)
    return img


def bipe(ligado: bool):
    # Curto (< fala_min_ms) para o segmentador não tratar como fala; toca só no seu fone.
    threading.Thread(target=winsound.Beep, args=(880 if ligado else 440, 90), daemon=True).start()


def main():
    parser = argparse.ArgumentParser(prog="tradutor")
    parser.add_argument("--dispositivos", action="store_true", help="lista dispositivos de áudio e sai")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8")

    if args.dispositivos:
        audio.listar()
        return

    cfg = carregar()
    g, disp, stt, tts = cfg["geral"], cfg["dispositivos"], cfg["stt"], cfg["tts"]

    fone = audio.saida(disp["fone"])
    mic = audio.microfone(disp["microfone"])
    cabo = audio.saida(disp["cabo"])
    print(f"Fone:      {fone['name']}\nMicrofone: {mic['name']}\nCabo:      {cabo['name']}")
    # Se o fone ou o microfone forem o próprio cabo, a tradução vazaria para a call (ou entraria em loop).
    for papel, d in (("fone", fone), ("microfone", mic)):
        if "VB-Audio" in d["name"]:
            sys.exit(f"\nERRO: o {papel} é o cabo virtual ({d['name']}).\n"
                     f"Volte o padrão do Windows para seu fone/microfone real (Configurações > Sistema > Som)\n"
                     f"ou defina '{papel}' em config.toml (veja: uv run tradutor --dispositivos).")
    print("Carregando modelos...")

    saida_fone = audio.Reprodutor(fone)
    saida_cabo = audio.Reprodutor(cabo)
    entrada = Direcao(
        "en->pt", audio.loopback_de(fone), saida_fone,
        Transcritor(stt["modelo_entrada"], "en", stt["threads"]), Tradutor("en_pt", 2),
        Voz(tts["voz_pt"], tts["velocidade"], tts["volume_entrada"]), cfg["vad"], g["mostrar_textos"],
        silenciar_se=saida_fone.ocupado,
    )
    voz_saida = Voz(tts["voz_en"], tts["velocidade"], tts["volume_saida"])
    clon = cfg.get("clonagem", {})
    if clon.get("ativa"):
        from .clonagem import ConversorTimbre, VozClonada
        try:
            voz_saida = VozClonada(voz_saida, ConversorTimbre(clon.get("threads", 6)), tts["voz_en"], clon.get("tau", 0.3))
            print("Clonagem de voz: ligada (pt->en com o seu timbre)")
        except FileNotFoundError as e:
            print(f"Clonagem de voz: desligada. {e}")
    saida = Direcao(
        "pt->en", mic, saida_cabo,
        Transcritor(stt["modelo_saida"], "pt", stt["threads"]), Tradutor("pt_en", 2),
        voz_saida, cfg["vad"], g["mostrar_textos"],
        repassar=g["repassar_microfone"],
    )

    icone = pystray.Icon("tradutor")

    def atualizar():
        icone.icon = desenhar_icone(entrada.ativo, saida.ativo)
        icone.title = (f"Tradutor - ouvir em pt: {'ON' if entrada.ativo else 'off'} | "
                       f"falar em en: {'ON' if saida.ativo else 'off'}")
        icone.update_menu()

    def em_segundo_plano(fn):
        # Callbacks de atalho/bandeja precisam retornar rápido (o Windows descarta hooks lentos).
        return lambda *_: threading.Thread(target=fn, daemon=True).start()

    def alternar(direcao):
        def acao():
            direcao.alternar()
            bipe(direcao.ativo)
            atualizar()
        return em_segundo_plano(acao)

    @em_segundo_plano
    def desligar_tudo():
        entrada.definir(False)
        saida.definir(False)
        bipe(False)
        atualizar()

    def sair(*_):
        atalhos.stop()
        entrada.fechar()
        saida.fechar()
        saida_fone.fechar()
        saida_cabo.fechar()
        icone.stop()

    a = cfg["atalhos"]
    icone.menu = pystray.Menu(
        pystray.MenuItem(f"Ouvir traduzido en->pt  ({a['alternar_entrada']})", alternar(entrada),
                         checked=lambda _: entrada.ativo),
        pystray.MenuItem(f"Falar traduzido pt->en  ({a['alternar_saida']})", alternar(saida),
                         checked=lambda _: saida.ativo),
        pystray.MenuItem(f"Desligar tudo  ({a['desligar_tudo']})", desligar_tudo),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Sair", sair),
    )
    atalhos = keyboard.GlobalHotKeys({
        a["alternar_entrada"]: alternar(entrada),
        a["alternar_saida"]: alternar(saida),
        a["desligar_tudo"]: desligar_tudo,
    })
    atalhos.start()

    entrada.definir(g["entrada_ativa"])
    saida.definir(g["saida_ativa"])
    atualizar()
    print(f"Pronto. {a['alternar_entrada']} = ouvir traduzido | {a['alternar_saida']} = falar traduzido | "
          f"{a['desligar_tudo']} = desligar tudo. Feche pelo ícone na bandeja.")
    icone.run()


if __name__ == "__main__":
    main()
