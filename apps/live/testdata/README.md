# Gravações reais do navegador

O relay decide se copia o vídeo de uma transmissão pelo navegador olhando o
começo da gravação (`apps/live/relay_probe.py`). Um vídeo gerado pelo ffmpeg
não serve para testar essa decisão: ele sai com um formato que nenhum
navegador envia. Estes arquivos são gravações do `MediaRecorder` do Chrome,
guardadas exatamente como o portal as recebe.

| Arquivo | O que é |
| --- | --- |
| `chrome158-hardware.mkv` | Câmera a 640 × 480, encoder H.264 por hardware (Intel). Perfil Baseline, primeiro pedaço de 1 byte e uma pausa de 1,2 s logo depois dos primeiros quadros. |
| `chrome158-software.mkv` | A mesma câmera com o encoder H.264 por software (`--disable-gpu`). Perfil Constrained Baseline, cadência regular. |
| `chrome158-resize.mkv` | Uma tela de 640 × 360 que passa a 480 × 270 aos 4 s, como uma janela compartilhada que muda de tamanho. O Chrome escreve o SPS novo na mesma faixa. |

Em todos: Chrome 158.0.8127.37 no Windows 11, `video/webm;codecs=h264,opus`
(que o Chrome grava como Matroska, com pacotes em Annex B e sem
`CodecPrivate`), `videoKeyFrameIntervalDuration: 2000` e um pedaço por segundo,
como em `static/js/cast.js`. A imagem e as taxas (300 kbit/s de vídeo e
24 kbit/s de áudio) são menores que as de uma live, para os arquivos ficarem
pequenos. A câmera e o microfone são os de mentira do Chrome: não há imagem
nem som de ninguém.

Os tamanhos dos pedaços, na ordem em que o navegador os enviou, estão em
`apps/live/test_relay.py`.

## Para gravar de novo

Sirva em `http://127.0.0.1` uma página que faça o que `cast.js` faz e guarde
cada pedaço:

```js
const stream = await navigator.mediaDevices.getUserMedia({
  video: { width: { ideal: 640, max: 640 }, height: { ideal: 480, max: 480 }, frameRate: { ideal: 30, max: 30 } },
  audio: true,
});
const recorder = new MediaRecorder(stream, {
  mimeType: "video/webm;codecs=h264,opus",
  videoBitsPerSecond: 300000,
  audioBitsPerSecond: 24000,
  videoKeyFrameIntervalDuration: 2000,
});
recorder.ondataavailable = (event) => fetch("/chunk/" + seq++, { method: "POST", body: event.data });
recorder.start(1000);
```

e abra-a com um perfil descartável:

```
chrome --headless=new --use-fake-device-for-media-stream=fps=30 --use-fake-ui-for-media-stream \
       --autoplay-policy=no-user-gesture-required --user-data-dir=<pasta temporária> http://127.0.0.1:8765/
```

Com `--disable-gpu` o Chrome usa o encoder por software. Para a mudança de
tamanho, a origem é um `<canvas>` com `captureStream(30)`, redimensionado
durante a gravação. Feche esse Chrome ao terminar: ele não fecha sozinho.
