"""Motores locais: fala->texto (faster-whisper), tradução (Argos via CTranslate2) e texto->fala (Piper)."""

import re

import numpy as np
import ctranslate2
import sentencepiece as spm
from faster_whisper import WhisperModel
from piper import PiperVoice, SynthesisConfig

from .config import MODELOS


class Transcritor:
    def __init__(self, modelo: str, idioma: str, threads: int):
        self.idioma = idioma
        self.modelo = WhisperModel(
            str(MODELOS / f"whisper-{modelo}"), device="cpu", compute_type="int8", cpu_threads=threads
        )

    def transcrever(self, audio16k: np.ndarray) -> str:
        segmentos, _ = self.modelo.transcribe(
            audio16k,
            language=self.idioma,
            beam_size=1,
            condition_on_previous_text=False,
            without_timestamps=True,
            vad_filter=False,  # o corte de falas já foi feito antes
        )
        texto = " ".join(s.text.strip() for s in segmentos if s.no_speech_prob < 0.6).strip()
        return "" if eh_alucinacao(texto) else texto


# Frases que o Whisper costuma "inventar" em trechos de silêncio ou ruído.
_ALUCINACOES = {
    "thank you.", "thanks for watching!", "thank you for watching.", "you", "bye.", "obrigado.",
    "obrigada.", "legendas pela comunidade amara.org", "tchau.", "...", ".",
}


def eh_alucinacao(texto: str) -> bool:
    return len(texto) < 2 or texto.lower() in _ALUCINACOES


class Tradutor:
    def __init__(self, par: str, threads: int):
        pasta = MODELOS / "argos" / par
        self.modelo = ctranslate2.Translator(str(pasta / "model"), device="cpu", inter_threads=1, intra_threads=threads)
        self.sp = spm.SentencePieceProcessor(model_file=str(pasta / "sentencepiece.model"))

    def traduzir(self, texto: str) -> str:
        # Os modelos Argos foram treinados frase a frase; com várias frases juntas eles descartam partes.
        frases = [f for f in re.split(r"(?<=[.!?])\s+", texto) if f.strip()]
        if not frases:
            return ""
        lotes = [self.sp.encode(f, out_type=str) for f in frases]
        resultados = self.modelo.translate_batch(lotes, beam_size=2, max_decoding_length=256)
        return " ".join("".join(r.hypotheses[0]).replace("▁", " ").strip() for r in resultados)


class Voz:
    def __init__(self, nome: str, velocidade: float, volume: float):
        self.voz = PiperVoice.load(MODELOS / "vozes" / f"{nome}.onnx")
        self.taxa = self.voz.config.sample_rate
        self.cfg = SynthesisConfig(length_scale=1.0 / velocidade, volume=volume)

    def falar(self, texto: str):
        """Gera áudio float32 mono, uma frase por vez (para começar a tocar antes de terminar tudo)."""
        for parte in self.voz.synthesize(texto, syn_config=self.cfg):
            yield parte.audio_float_array.astype(np.float32)
