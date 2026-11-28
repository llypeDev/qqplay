# Consumo do relay e do FFmpeg por câmera

Medição local de 28 de novembro de 2026, em Windows, com Intel Core i5-1235U, 12 processadores lógicos, 15,7 GiB de RAM e FFmpeg 8.1.1. Cada câmera usou um processo real de `apps.live.relay` e seu próprio FFmpeg.

## Durante a entrada de vídeo

Médias das duas repetições. Os valores somam todos os processos de cada grupo. Uma unidade de CPU equivale a um segundo de CPU por segundo de relógio, ou a um processador lógico ocupado. A RAM é o conjunto de trabalho residente, amostrado uma vez por segundo entre os segundos 4 e 23.

| Câmeras | CPU relay | RAM relay | CPU FFmpeg | RAM FFmpeg | CPU total do host | Tempo além dos 24 s programados até encerrar |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0,019 | 26,9 MiB | 0,728 | 109,7 MiB | 64,5% | 1 s nas duas rodadas |
| 5 | 0,066 | 133,6 MiB | 3,671 | 548,8 MiB | 86,5% | 2 s nas duas rodadas |
| 10 | 0,034 | 267,7 MiB | 5,973 | 1.082,3 MiB | 90,7% | 8 s e 9 s |

Com dez câmeras, os grupos somaram cerca de 1,32 GiB residentes. A soma pode contar páginas compartilhadas mais de uma vez. A memória privada comprometida pelo Windows nessa carga foi, em média, 171,8 MiB para os relays e 1.472,7 MiB para os encoders. Memória comprometida inclui páginas que podem estar fora da RAM.

## Custo para concluir todos os vídeos

Os segundos de CPU abaixo incluem inicialização, alimentação, escoamento da fila e encerramento dos processos. Cada saída continha vídeo H.264, áudio AAC, 720 quadros de vídeo e duração de 24,023 s. Foram verificadas 32 saídas nas duas rodadas, somando 23.040 quadros.

| Câmeras | CPU acumulada dos relays | CPU acumulada dos encoders | Parcela do FFmpeg |
|---:|---:|---:|---:|
| 1 | 1,52 s | 17,78 s | 92,1% |
| 5 | 7,65 s | 90,27 s | 92,2% |
| 10 | 13,45 s | 180,81 s | 93,1% |

Na carga de dez câmeras, uma reescrita restrita ao relay atua diretamente sobre 6,9% da CPU acumulada desses dois componentes. Um receptor compartilhado em Go também poderia reduzir a memória dos dez intérpretes Python. O ganho efetivo dependeria do consumo do novo receptor e dos buffers que ele mantivesse.

## Método e limites

- A fonte sintética pré-gerada continha movimento e áudio. Usamos H.264 a 1280 × 720, 30 fps e alvo de 2,5 Mbit/s, com Opus estéreo a 128 kbit/s em Matroska. Cada câmera recebeu a mesma sequência contínua em 24 blocos, publicados em cadência de um segundo. A ordem das cargas foi 1–5–10 e depois 10–5–1.
- O simulador publicou os blocos por links físicos a arquivos já fechados, em uma pasta distinta por sessão. Uma tentativa preliminar usando renomeação encontrou um bloqueio de leitura no Windows e foi descartada. O teste mede o relay a partir do momento em que o bloco está disponível na pasta. A captura no navegador e a recepção HTTP pelo Django ficaram fora da medição.
- O comando `python -m apps.live.relay run` usou os parâmetros de produção do encoder, incluindo libx264, preset `veryfast`, ajuste `zerolatency` e AAC. Cada processo gravou seu próprio FLV em disco local. Rede RTMP, servidor de ingestão e distribuição HLS precisam de medição separada.
- A CPU acumulada foi obtida dos contadores de usuário e kernel por PID. A conclusão foi observada em intervalos de um segundo. Com dez câmeras, a publicação dos blocos também sofreu atraso de até 0,80 s em relação ao relógio do simulador. O tempo de encerramento inclui esse efeito e a finalização dos arquivos.
- O host executava outras aplicações. O uso total de CPU amostrado imediatamente antes de cada rodada variou de 52,5% a 94,4%. Os resultados caracterizam este host e esta carga de 24 s. Dimensionar uma implantação Linux exige sessões mais longas, o destino RTMP real e hardware representativo.

Os dados por repetição incluem CPU média e acumulada, RAM média e máxima, memória privada, carga do host, atraso de publicação e verificação do vídeo. No CSV, `cores` representa processadores lógicos equivalentes, `rss`, `private` e `free` usam MiB, `host` usa porcentagem e os tempos usam segundos. [Medições por rodada](medicoes-relay.csv)
