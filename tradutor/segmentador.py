"""Corta o fluxo contínuo de áudio em falas (início/fim de voz) usando webrtcvad."""

import collections
import queue
import threading

import numpy as np
import soxr
import webrtcvad

TAXA = 16000
QUADRO = 480  # 30 ms a 16 kHz


class Segmentador:
    def __init__(self, cfg_vad: dict, ao_finalizar):
        self.vad = webrtcvad.Vad(cfg_vad["agressividade"])
        self.fim_quadros = cfg_vad["silencio_fim_ms"] // 30
        self.max_quadros = int(cfg_vad["fala_max_s"] * 1000) // 30
        self.min_quadros = cfg_vad["fala_min_ms"] // 30
        self.ao_finalizar = ao_finalizar
        self.fila = queue.Queue()
        self.reamostrador = None
        self.taxa_origem = None
        threading.Thread(target=self._loop, daemon=True).start()

    def alimentar(self, audio: np.ndarray, taxa: int):
        self.fila.put((audio, taxa))

    def reiniciar(self):
        self.fila.put(None)

    def _loop(self):
        resto = np.zeros(0, dtype=np.float32)
        anteriores = collections.deque(maxlen=10)  # 300 ms antes do início da fala
        fala, silencio, falando = [], 0, False

        def encerrar():
            nonlocal fala, silencio, falando
            if len(fala) - silencio >= self.min_quadros:
                self.ao_finalizar(np.concatenate(fala))
            fala, silencio, falando = [], 0, False

        while True:
            try:
                item = self.fila.get(timeout=0.1)
            except queue.Empty:
                # Loopback não entrega blocos quando nada toca: silêncio também encerra a fala.
                if falando:
                    silencio += 3
                    if silencio >= self.fim_quadros:
                        encerrar()
                continue
            if item is None:
                resto, fala, silencio, falando = np.zeros(0, dtype=np.float32), [], 0, False
                anteriores.clear()
                continue

            audio, taxa = item
            if taxa != self.taxa_origem:
                self.taxa_origem = taxa
                self.reamostrador = soxr.ResampleStream(taxa, TAXA, 1, dtype="float32")
            resto = np.concatenate([resto, self.reamostrador.resample_chunk(audio)])

            while len(resto) >= QUADRO:
                quadro, resto = resto[:QUADRO], resto[QUADRO:]
                pcm = (np.clip(quadro, -1, 1) * 32767).astype(np.int16).tobytes()
                voz = self.vad.is_speech(pcm, TAXA)
                if not falando:
                    anteriores.append((quadro, voz))
                    if sum(v for _, v in anteriores) >= 6:
                        falando = True
                        fala = [q for q, _ in anteriores]
                        anteriores.clear()
                    continue
                fala.append(quadro)
                silencio = 0 if voz else silencio + 1
                if silencio >= self.fim_quadros or len(fala) >= self.max_quadros:
                    encerrar()
