# Tradutor ao vivo para calls

Tradução de voz em tempo real, local e gratuita, para qualquer app de call (Meet, Teams, Slack, Zoom).

- **Entrada (en->pt):** captura o som da call e fala a tradução em português no seu fone.
- **Saída (pt->en):** captura seu microfone e fala a tradução em inglês no cabo virtual, que a call usa como microfone.

Roda 100% offline: faster-whisper (fala->texto), Argos/CTranslate2 (tradução) e Piper (texto->fala).
Atraso típico: ~1,5–2,5 s após o fim de cada fala.

## Instalação (uma vez)

1. Instale o [VB-Cable](https://vb-audio.com/Cable/). Confira em Configurações > Sistema > Som que a
   **saída** e a **entrada** padrão continuam sendo seu fone e seu microfone reais (o instalador às vezes troca para o CABLE).
2. Instale as dependências e baixe os modelos (~600 MB):

```powershell
uv sync
uv run python -m tradutor.baixar_modelos
```

## Uso

```powershell
uv run tradutor
```

Na call, escolha **"CABLE Output (VB-Audio Virtual Cable)"** como microfone. A saída de som da call fica no seu fone normal.

| Atalho | Ação |
|---|---|
| `Ctrl+Alt+I` | liga/desliga ouvir traduzido (en->pt) |
| `Ctrl+Alt+O` | liga/desliga falar traduzido (pt->en) |
| `Ctrl+Alt+P` | desliga tudo |

Também dá para usar o ícone na bandeja: cinza = tudo desligado, azul = ouvindo traduzido, laranja = falando traduzido, verde = ambos.
Um bipe agudo indica que ligou e um grave que desligou. O bipe toca só no seu fone.

## Ligar e desligar sem mexer em nada

- O app **abre com tudo desligado** e nunca altera os dispositivos padrão do Windows.
- **Entrada desligada:** o app não captura nada; você ouve a call normalmente.
- **Saída desligada:** seu microfone é repassado cru para o cabo, e a call continua te ouvindo normal
  mesmo usando "CABLE Output" como microfone (`repassar_microfone = true`).
- **Estado original total:** feche o app e volte o microfone da call para o seu microfone real.

## Ajustes (config.toml)

- `stt.modelo_entrada` e `stt.modelo_saida`: `base` (~1 s) ou `small` (~3 s, mais preciso). Depois de trocar, rode `baixar_modelos`.
- `vad.silencio_fim_ms`: menor = traduz mais rápido, mas pode cortar falas no meio.
- `tts.velocidade`: acelera a voz para o atraso não acumular.
- `dispositivos.*`: escolha o fone e o microfone pelo nome (`uv run tradutor --dispositivos`).

## Limitações conhecidas

- Use **fone de ouvido**. Com caixa de som, o microfone capta a tradução.
- Você ouve o áudio original junto com a tradução. Dá para abaixar o volume da call no mixer do Windows,
  mas não zere: a captura pega o som já com esse volume aplicado.
- Enquanto a tradução toca, a captura da call fica pausada (evita traduzir a própria tradução).
- O modelo en->pt às vezes usa português de Portugal ("ecrã", "partilhar").
- Falas acima de 6 s são cortadas (`fala_max_s`) para o atraso não crescer.
