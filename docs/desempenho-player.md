# Consumo do player de vídeo gravado

Medição local em 28 de novembro de 2026. A referência foi o player e os templates do commit `da56edc`. A versão avaliada escolhe a fonte antes de atribuir o MP4 ao elemento de vídeo e carrega hls.js sob demanda.

## Resultados

Cada célula mostra a mediana de cinco execuções antes e depois da alteração.

| Reprodução | Primeiro quadro (ms) | CPU Chrome (s) | Memória Chrome (MiB) | CPU Django (s) | Memória Django (MiB) |
|---|---:|---:|---:|---:|---:|
| HLS | 1.380 → 1.080 | 8,77 → 8,19 | 774 → 763 | 0,469 → 0,359 | 102 → 102 |
| MP4 progressivo | 1.098 → 725 | 8,62 → 8,49 | 710 → 696 | 0,312 → 0,344 | 103 → 103 |
| HLS durante uma codificação | 1.219 → 1.311 | 8,62 → 8,55 | 740 → 723 | 0,500 → 0,312 | 103 → 103 |

Nas dez reproduções HLS da versão anterior, o navegador também pediu o MP4. Na versão corrigida houve zero pedidos ao original. Nas cinco reproduções progressivas da versão anterior, o navegador pediu hls.js. Na versão corrigida houve zero pedidos à biblioteca, cujo arquivo local ocupa 541.943 bytes antes da compressão HTTP.

A variação entre execuções foi grande. No cenário HLS sem codificação, o primeiro quadro variou de 1.094 a 3.275 ms antes e de 1.030 a 1.922 ms depois. A eliminação das requisições se repetiu em todas as execuções. As diferenças de CPU, memória e latência precisam de confirmação no ambiente de implantação.

## Condições de medição

- Windows, Intel Core i5-1235U com 12 processadores lógicos, Chrome headless 158.0.8127.37 e Playwright. Django em modo de desenvolvimento com SQLite e entrega de mídia local com suporte a Range. Um navegador e um espectador por execução.
- Clipe sintético de 12 segundos, H.264, 1280 × 720, 30 quadros/s, sem áudio. O HLS de reprodução foi gerado do mesmo arquivo por cópia de stream, com segmentos de dois segundos. O caminho progressivo usou o MP4 com o índice no início do arquivo.
- Abrir o embed com autoplay, cache de navegador frio e perfil novo em cada execução. Alternar a ordem das duas versões em cada par. Medir da navegação até o primeiro retorno de `requestVideoFrameCallback`. Esse tempo inclui o carregamento do documento.
- Medir os segundos acumulados de CPU dos processos do Chrome via DevTools e a CPU do processo Django pelo sistema operacional. Observar desde a navegação até três segundos depois, ou até o primeiro quadro quando ele demorar mais. CPU acumulada inclui o trabalho em vários núcleos.
- Amostrar o conjunto de trabalho residente ao fim dessa janela. A soma dos processos do navegador pode contar páginas compartilhadas mais de uma vez. O valor inclui o próprio Chrome e não representa a memória incremental de uma aba.
- No cenário com codificação, iniciar um FFmpeg no mesmo host imediatamente antes da navegação. Usar o comando gerado por `apps.media.pipeline.ladder_command` para produzir as versões de 720p, 480p e 360p.

Em três execuções isoladas desse comando, o FFmpeg consumiu uma mediana de **15,30 segundos de CPU**, atingiu **477,6 MiB de memória residente de pico** e terminou em **2,09 segundos**. O pico foi amostrado a cada 25 ms. A disputa por recursos no servidor de produção depende da quantidade de uploads, das características dos arquivos e da separação entre servidor e navegador.

## Segunda rodada

A referência desta rodada é o player **já com a seleção de fonte corrigida**. Os testes usaram o mesmo Chrome local e o embed servido pelo Django.

| Cenário | Referência | Após as mudanças |
|---|---:|---:|
| Primeiro quadro em rede de 3 Mbit/s | 10.408 ms, 720p | 5.391 ms, 480p |
| Dados de segmentos antes de clicar em reproduzir | 11,06 MiB, 6 segmentos | 3,69 MiB, 2 segmentos |
| Atualizações da linha do tempo em 4 s de reprodução | 257 | 16 |
| CPU acumulada do Chrome nesses 4 s | 3,566 s | 3,558 s |
| Dados de segmentos após assistir 6 s de um vídeo de 3 min | 23,84 MiB, 30 segmentos | 8,74 MiB, 11 segmentos |
| Vídeo disponível à frente nesse instante | 174 s | 60 s |
| Memória residente do Chrome nesse instante | 840 MiB | 781 MiB |

**Primeiro quadro.** O vídeo de 12 s tinha áudio AAC, segmentos de 6 s e três resoluções geradas pelo pipeline do QQPLAY. O DevTools limitou o download a 3 Mbit/s com latência configurada em 70 ms. Cada abertura com autoplay usou um contexto novo e cache desabilitado. O resultado é a mediana de cinco pares de aberturas. Um par foi repetido porque a referência apontou para o vídeo de outro cenário. Ambas as versões estavam em 480p aos 9 s de reprodução e registraram zero eventos de espera entre o primeiro quadro e esse ponto. A economia de tempo envolve começar em uma resolução menor. A seleção automática continua após o primeiro segmento.

**Player pausado e CPU.** Em cinco pares com o clipe de resolução única e segmentos de 2 s, os pedidos foram contados 1,4 s após haver um quadro disponível, antes de iniciar a reprodução. Um segmento adicional já estava em trânsito quando o primeiro ficou pronto. Durante a reprodução, a barra passou a acompanhar os eventos de tempo do vídeo. A queda nas atualizações da interface foi consistente. O tempo total de CPU do navegador permaneceu praticamente igual.

**Vídeo longo.** Em três pares com cache frio, um vídeo de 180 s em 480p foi reproduzido por seis segundos em rede local. Os bytes são a soma dos corpos dos segmentos recebidos. A memória é a soma do conjunto de trabalho dos processos do navegador. O player limita a antecipação do HLS gravado a cerca de um minuto, com arredondamento por segmento. Saltar para 2min10s e continuar reproduzindo funcionou em todas as execuções. Trechos distantes passam a depender de uma nova requisição, e há menos vídeo disponível se a conexão cair.
