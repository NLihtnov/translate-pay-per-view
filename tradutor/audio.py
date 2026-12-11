"""Entrada/saída de áudio via WASAPI (PyAudioWPatch). Nunca altera os dispositivos padrão do Windows."""

import ctypes
import queue
import threading
import time
from concurrent.futures import Future

import numpy as np
import pyaudiowpatch as pyaudio
import soxr

_pa = pyaudio.PyAudio()
_wasapi = _pa.get_host_api_info_by_type(pyaudio.paWASAPI)

# WASAPI precisa de COM inicializado na thread que abre o stream; as threads de atalhos (pynput)
# e da bandeja não têm, e falham com "Unanticipated host error". Toda abertura/fechamento passa por aqui.
_fila_com = queue.Queue()


def _thread_com():
    ctypes.windll.ole32.CoInitializeEx(None, 0)
    while True:
        fn, futuro = _fila_com.get()
        try:
            futuro.set_result(fn())
        except Exception as e:
            futuro.set_exception(e)


threading.Thread(target=_thread_com, daemon=True).start()


def _na_thread_com(fn):
    futuro = Future()
    _fila_com.put((fn, futuro))
    return futuro.result()


def _dispositivos_wasapi():
    for i in range(_pa.get_device_count()):
        d = _pa.get_device_info_by_index(i)
        if d["hostApi"] == _wasapi["index"]:
            yield d


def listar() -> None:
    for d in _dispositivos_wasapi():
        tipo = "loopback" if d.get("isLoopbackDevice") else (
            "entrada" if d["maxInputChannels"] else "saída")
        print(f"[{d['index']:>3}] {tipo:8} {d['name']}  ({int(d['defaultSampleRate'])} Hz)")


def _buscar(nome: str, saida: bool) -> dict:
    padrao = _wasapi["defaultOutputDevice" if saida else "defaultInputDevice"]
    if not nome:
        return _pa.get_device_info_by_index(padrao)
    chave = "maxOutputChannels" if saida else "maxInputChannels"
    for d in _dispositivos_wasapi():
        if nome.lower() in d["name"].lower() and d[chave] > 0 and not d.get("isLoopbackDevice"):
            return d
    raise RuntimeError(f"Dispositivo não encontrado: {nome!r} (veja: uv run tradutor --dispositivos)")


def saida(nome: str) -> dict:
    return _buscar(nome, saida=True)


def microfone(nome: str) -> dict:
    return _buscar(nome, saida=False)


def loopback_de(disp_saida: dict) -> dict:
    """Dispositivo que captura tudo o que toca em `disp_saida` (o áudio da call)."""
    for d in _pa.get_loopback_device_info_generator():
        if disp_saida["name"] in d["name"]:
            return d
    raise RuntimeError(f"Loopback não encontrado para {disp_saida['name']!r}")


class Captura:
    """Abre um dispositivo de entrada e entrega blocos float32 mono para `ao_receber(audio, taxa)`."""

    def __init__(self, disp: dict, ao_receber):
        self.disp = disp
        self.taxa = int(disp["defaultSampleRate"])
        self.canais = max(1, int(disp["maxInputChannels"]))
        self.ao_receber = ao_receber
        self.stream = None

    def _callback(self, dados, n, info, status):
        audio = np.frombuffer(dados, dtype=np.float32).reshape(-1, self.canais).mean(axis=1)
        self.ao_receber(audio, self.taxa)
        return None, pyaudio.paContinue

    def iniciar(self):
        if self.stream:
            return
        self.stream = _na_thread_com(lambda: _pa.open(
            format=pyaudio.paFloat32, channels=self.canais, rate=self.taxa, input=True,
            input_device_index=self.disp["index"], frames_per_buffer=self.taxa // 50,
            stream_callback=self._callback,
        ))

    def parar(self):
        if self.stream:
            stream, self.stream = self.stream, None
            _na_thread_com(lambda: (stream.stop_stream(), stream.close()))


class Reprodutor:
    """Saída contínua com buffer: aceita fala sintetizada (`tocar`) e repasse ao vivo (`repassar`)."""

    def __init__(self, disp: dict):
        self.disp = disp
        self.taxa = int(disp["defaultSampleRate"])
        self.canais = max(1, min(2, int(disp["maxOutputChannels"])))
        self.buffer = np.zeros(0, dtype=np.float32)
        self.trava = threading.Lock()
        self.ultimo_som = 0.0
        self.stream = _na_thread_com(lambda: _pa.open(
            format=pyaudio.paFloat32, channels=self.canais, rate=self.taxa, output=True,
            output_device_index=disp["index"], frames_per_buffer=self.taxa // 100,
            stream_callback=self._callback,
        ))

    def _callback(self, dados, n, info, status):
        with self.trava:
            bloco = self.buffer[:n]
            self.buffer = self.buffer[n:]
        if len(bloco):
            self.ultimo_som = time.monotonic()
        if len(bloco) < n:
            bloco = np.concatenate([bloco, np.zeros(n - len(bloco), dtype=np.float32)])
        return np.repeat(bloco, self.canais).astype(np.float32).tobytes(), pyaudio.paContinue

    def tocar(self, audio: np.ndarray, taxa: int):
        if taxa != self.taxa:
            audio = soxr.resample(audio, taxa, self.taxa)
        with self.trava:
            self.buffer = np.concatenate([self.buffer, np.clip(audio, -1, 1).astype(np.float32)])

    def repassar(self, audio: np.ndarray, taxa: int, max_ms: int = 150):
        """Áudio ao vivo: limita o buffer para o atraso não crescer com a diferença de relógio."""
        if taxa != self.taxa:
            audio = soxr.resample(audio, taxa, self.taxa)
        limite = self.taxa * max_ms // 1000
        with self.trava:
            self.buffer = np.concatenate([self.buffer, audio.astype(np.float32)])[-limite:]

    def limpar(self):
        with self.trava:
            self.buffer = np.zeros(0, dtype=np.float32)

    def ocupado(self, folga_s: float = 0.3) -> bool:
        with self.trava:
            tem = len(self.buffer) > 0
        return tem or time.monotonic() - self.ultimo_som < folga_s

    def fechar(self):
        _na_thread_com(lambda: (self.stream.stop_stream(), self.stream.close()))
