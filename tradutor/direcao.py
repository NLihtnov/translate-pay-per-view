"""Uma direção de tradução: captura -> falas -> texto -> tradução -> voz -> saída. Pode ser ligada/desligada a qualquer momento."""

import queue
import threading
import time

from . import audio
from .motores import Transcritor, Tradutor, Voz
from .segmentador import Segmentador


class Direcao:
    def __init__(self, nome, captura_disp, saida: audio.Reprodutor, stt: Transcritor, tradutor: Tradutor,
                 voz: Voz, cfg_vad: dict, mostrar_textos: bool, repassar: bool = False, silenciar_se=None):
        self.nome = nome
        self.saida = saida
        self.stt, self.tradutor, self.voz = stt, tradutor, voz
        self.mostrar_textos = mostrar_textos
        self.repassar = repassar          # com a direção desligada, manda o áudio cru para a saída
        self.silenciar_se = silenciar_se  # ignora a captura enquanto isso for verdadeiro (evita traduzir a própria voz)
        self.ativo = False
        self.geracao = 0                  # muda a cada liga/desliga; descarta trabalho antigo
        self.trava = threading.Lock()
        self.falas = queue.Queue()
        self.segmentador = Segmentador(cfg_vad, lambda a: self.falas.put((self.geracao, a, time.monotonic())))
        self.captura = audio.Captura(captura_disp, self._ao_receber)
        threading.Thread(target=self._trabalhar, daemon=True).start()
        self._atualizar_captura()

    def _ao_receber(self, bloco, taxa):
        if self.ativo:
            if not (self.silenciar_se and self.silenciar_se()):
                self.segmentador.alimentar(bloco, taxa)
        elif self.repassar:
            self.saida.repassar(bloco, taxa)

    def _atualizar_captura(self):
        # Só mantém o dispositivo aberto quando há algo a fazer com ele.
        if self.ativo or self.repassar:
            self.captura.iniciar()
        else:
            self.captura.parar()

    def definir(self, ativo: bool):
        with self.trava:
            if ativo == self.ativo:
                return
            self.ativo = ativo
            self.geracao += 1
            self.saida.limpar()  # para de falar na hora
            self.segmentador.reiniciar()
            try:
                self._atualizar_captura()
            except Exception as e:
                self.ativo = False
                print(f"[{self.nome}] ERRO ao abrir o áudio, continua desligado: {e}")
                return
        print(f"[{self.nome}] {'LIGADO' if ativo else 'desligado'}")

    def alternar(self):
        self.definir(not self.ativo)

    def fechar(self):
        self.ativo, self.repassar = False, False
        self.captura.parar()

    def _trabalhar(self):
        while True:
            geracao, fala, fim_fala = self.falas.get()
            if geracao != self.geracao:
                continue
            texto = self.stt.transcrever(fala)
            if not texto or geracao != self.geracao:
                continue
            traducao = self.tradutor.traduzir(texto)
            if not traducao or geracao != self.geracao:
                continue
            for i, parte in enumerate(self.voz.falar(traducao)):
                if geracao != self.geracao:
                    break
                if i == 0 and self.mostrar_textos:
                    atraso = time.monotonic() - fim_fala
                    print(f"[{self.nome}] {texto}\n{' ' * (len(self.nome) + 3)}-> {traducao}  ({atraso:.1f}s)")
                self.saida.tocar(parte, self.voz.taxa)
