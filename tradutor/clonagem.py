"""Clonagem de voz: troca o timbre da fala do Piper pelo seu, com o conversor do OpenVoice v2 (CPU, sem treino)."""

import json
import wave
from pathlib import Path

import numpy as np
import onnxruntime as ort
import soxr
import torch

from .config import MODELOS
from .openvoice.models import SynthesizerTrn

PASTA_CONVERSOR = MODELOS / "openvoice"
DECODER_ONNX = PASTA_CONVERSOR / "decoder.onnx"
PASTA_VOZ = MODELOS / "minha_voz"
REFERENCIA = PASTA_VOZ / "referencia.wav"
SE_DESTINO = PASTA_VOZ / "se_minha_voz.pt"

# Frases usadas para medir o timbre da voz Piper (a "origem" da conversão).
_FRASES_ORIGEM = (
    "Hello everyone, thanks for joining the call today. "
    "I think we can start with a quick update on the project. "
    "The new version is almost ready, and we should test it this week. "
    "Let me know if you have any questions about the timeline. "
    "We also need to review the budget and plan the next steps together."
)


class ConversorTimbre:
    def __init__(self, threads: int):
        torch.set_num_threads(threads)
        with open(PASTA_CONVERSOR / "config.json", encoding="utf-8") as f:
            hps = json.load(f)
        d = hps["data"]
        self.taxa = d["sampling_rate"]
        self.fft, self.hop, self.janela = d["filter_length"], d["hop_length"], d["win_length"]
        self.modelo = SynthesizerTrn(0, self.fft // 2 + 1, n_speakers=d["n_speakers"], **hps["model"])
        pesos = torch.load(PASTA_CONVERSOR / "checkpoint.pth", map_location="cpu", weights_only=True)
        self.modelo.load_state_dict(pesos["model"], strict=False)
        self.modelo.eval()
        self._hann = torch.hann_window(self.janela)
        # O v2 usa zero_g: o codificador e o decoder recebem timbre zerado; só o flow usa origem/destino.
        self._g_zero = torch.zeros(1, hps["model"]["gin_channels"], 1)
        # O decoder (HiFi-GAN) é ~90% do custo; no ONNX Runtime roda ~2x mais rápido que no torch.
        self.decoder = None
        if DECODER_ONNX.exists():
            op = ort.SessionOptions()
            op.intra_op_num_threads = threads
            self.decoder = ort.InferenceSession(str(DECODER_ONNX), op, providers=["CPUExecutionProvider"])

    def _espectro(self, audio: np.ndarray) -> torch.Tensor:
        # Mesmo cálculo de mel_processing.spectrogram_torch do OpenVoice (center=False, padding reflexivo).
        y = torch.from_numpy(np.clip(audio, -1, 1).astype(np.float32)).unsqueeze(0)
        pad = (self.fft - self.hop) // 2
        y = torch.nn.functional.pad(y.unsqueeze(1), (pad, pad), mode="reflect").squeeze(1)
        spec = torch.stft(y, self.fft, hop_length=self.hop, win_length=self.janela, window=self._hann,
                          center=False, normalized=False, onesided=True, return_complex=True)
        return torch.sqrt(spec.real.pow(2) + spec.imag.pow(2) + 1e-6)

    @torch.inference_mode()
    def embedding(self, audio: np.ndarray, taxa: int) -> torch.Tensor:
        """Assinatura do timbre: média do codificador de referência em trechos de ~4 s com fala."""
        if taxa != self.taxa:
            audio = soxr.resample(audio, taxa, self.taxa)
        passo = 4 * self.taxa
        trechos = [audio[i:i + passo] for i in range(0, len(audio), passo)]
        trechos = [t for t in trechos if len(t) > self.taxa and np.sqrt(np.mean(t ** 2)) > 0.01]
        if not trechos:
            raise ValueError("Áudio sem fala suficiente para extrair o timbre.")
        gs = [self.modelo.ref_enc(self._espectro(t).transpose(1, 2)).unsqueeze(-1) for t in trechos]
        return torch.stack(gs).mean(0)

    def converter(self, audio: np.ndarray, se_origem: torch.Tensor, se_destino: torch.Tensor, tau: float,
                  bloco: int = 64, margem: int = 16):
        """`audio` em self.taxa. Gera a fala convertida em partes de ~0,75 s, para tocar antes de terminar tudo.

        Cada parte é decodificada com `margem` quadros de contexto de cada lado e recortada, então o
        resultado é igual ao de decodificar tudo de uma vez.
        """
        with torch.inference_mode():
            spec = self._espectro(audio)
            tam = torch.LongTensor([spec.size(-1)])
            z, _, _, mascara = self.modelo.enc_q(spec, tam, g=self._g_zero, tau=tau)
            z_p = self.modelo.flow(z, mascara, g=se_origem)
            latente = (self.modelo.flow(z_p, mascara, g=se_destino, reverse=True) * mascara).numpy()
        total = latente.shape[2]
        for i in range(0, total, bloco):
            a, b = max(0, i - margem), min(total, i + bloco + margem)
            som = self._decodificar(latente[:, :, a:b])
            inicio = (i - a) * self.hop
            yield som[inicio:inicio + min(bloco, total - i) * self.hop]

    def _decodificar(self, latente: np.ndarray) -> np.ndarray:
        if self.decoder is not None:
            return self.decoder.run(None, {"x": latente})[0][0, 0]
        with torch.inference_mode():
            return self.modelo.dec(torch.from_numpy(latente), g=self._g_zero)[0, 0].numpy()

    def exportar_decoder(self) -> None:
        """Gera models/openvoice/decoder.onnx (uma vez; precisa do pacote onnx)."""
        dec = self.modelo.dec
        dec.remove_weight_norm()

        class _Decoder(torch.nn.Module):
            def __init__(self, d, g):
                super().__init__()
                self.d = d
                self.register_buffer("g", g)

            def forward(self, x):
                return self.d(x, g=self.g)

        exemplo = torch.randn(1, dec.conv_pre.in_channels, 100)
        with torch.no_grad():
            torch.onnx.export(_Decoder(dec, self._g_zero).eval(), (exemplo,), str(DECODER_ONNX),
                              input_names=["x"], output_names=["y"], dynamic_axes={"x": {2: "t"}, "y": {2: "n"}},
                              opset_version=17, dynamo=False)


def se_origem_de(voz, conversor: ConversorTimbre, nome_voz: str) -> torch.Tensor:
    """Timbre da voz Piper; calculado uma vez e guardado em models/minha_voz/."""
    arquivo = PASTA_VOZ / f"se_origem_{nome_voz}.pt"
    if arquivo.exists():
        return torch.load(arquivo, weights_only=True)
    audio = np.concatenate(list(voz.falar(_FRASES_ORIGEM)))
    se = conversor.embedding(audio, voz.taxa)
    PASTA_VOZ.mkdir(parents=True, exist_ok=True)
    torch.save(se, arquivo)
    return se


class VozClonada:
    """Mesma interface de motores.Voz: gera a fala com o Piper e converte cada frase para o seu timbre."""

    def __init__(self, voz, conversor: ConversorTimbre, nome_voz: str, tau: float):
        if not SE_DESTINO.exists():
            raise FileNotFoundError("Sua voz ainda não foi gravada. Rode: uv run python -m tradutor.gravar_voz")
        self.voz, self.conversor, self.tau = voz, conversor, tau
        self.taxa = conversor.taxa
        self.se_destino = torch.load(SE_DESTINO, weights_only=True)
        self.se_origem = se_origem_de(voz, conversor, nome_voz)
        list(self.falar("Warm up."))  # a primeira conversão é bem mais lenta; melhor pagar isso ao abrir o app

    def falar(self, texto: str):
        for parte in self.voz.falar(texto):
            if self.voz.taxa != self.taxa:
                parte = soxr.resample(parte, self.voz.taxa, self.taxa)
            for som in self.conversor.converter(parte, self.se_origem, self.se_destino, self.tau):
                yield np.clip(som, -1, 1).astype(np.float32)


def ler_wav(caminho: Path) -> tuple[np.ndarray, int]:
    """WAV PCM 16 bits (mono ou estéreo) -> float32 mono."""
    with wave.open(str(caminho), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"{caminho}: use WAV PCM de 16 bits.")
        dados = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        audio = dados.reshape(-1, w.getnchannels()).mean(axis=1) / 32768.0
        return audio.astype(np.float32), w.getframerate()


def salvar_wav(caminho: Path, audio: np.ndarray, taxa: int) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(taxa)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
