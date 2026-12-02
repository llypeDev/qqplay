# Operações

Tarefas do dia a dia de uma instância do QQplay em funcionamento.

## CPU ao preparar replays

No Dokploy e no Compose de produção, o serviço `worker` tem uma cota padrão de **0,75 núcleo lógico** para todo o contêiner, incluindo o FFmpeg. Em uma VPS de dois vCPUs, isso corresponde a cerca de 37,5% da capacidade total para o worker. O portal, as lives no ar e os demais serviços têm consumo próprio.

O limite vale para a finalização de replays e para os uploads que usam o mesmo worker. As resoluções adaptativas continuam disponíveis quando o processamento termina. Uma cota menor deixa mais CPU livre e pode aumentar o tempo de espera na fila. Para ajustar, defina `MEDIA_WORKER_CPUS` no ambiente do Compose (aba **Environment** no Dokploy) e reimplante a configuração. Para conferir o limite aplicado, consulte `HostConfig.NanoCpus` no `docker inspect` do contêiner `worker`. Com o padrão, o valor é `750000000`.

## CPU de uma transmissão pelo navegador

Numa live feita pela aba "Por este navegador", um processo do serviço `web` (`apps/live/relay.py`) recebe os pedaços que o navegador grava e os publica no serviço `live` com o FFmpeg. O custo depende do que o navegador envia:

| O navegador envia | O servidor | CPU em 720p |
| --- | --- | --- |
| H.264 (Chrome, Edge) | repassa o vídeo como chegou e converte só o áudio | cerca de 0,15 núcleo |
| VP8 ou VP9 (Firefox), ou um H.264 que nem todo player aceita | recodifica o vídeo com libx264 | cerca de 0,6 núcleo, em rajadas a cada segundo |

Os números são de uma VM Ampere de dois núcleos, com a mesma gravação de 30 s do Chrome 158 em 720p nos dois modos: recodificando, o FFmpeg gastou 17,4 s de CPU; repassando, 3,0 s. Numa live de verdade em 720p, recodificada, o FFmpeg ficou em 0,55 núcleo na média, com picos de 1,5. Em 1080p a recodificação custa mais.

Para saber o que uma transmissão está fazendo:

- **Na sala de controle**, a linha de estado de quem transmite termina em "vídeo repassado sem recodificar" ou em "o servidor está recodificando o vídeo".
- **No log do serviço `web`**, há uma linha por transmissão: `the browser's video is passed on as it is` ou, como aviso, `the browser's video is being encoded on the server (motivo)`.
- **No `status.json` da sessão**, em `LIVE_BROWSER_DIR/<id de reprodução>/<sessão>/`, nos campos `video` e `why`. A pasta fica lá por uma hora depois do fim.

Os motivos mais comuns de uma recodificação:

| Motivo | O que quer dizer |
| --- | --- |
| `codec:vp8`, `codec:vp9` | o navegador não grava H.264. É o caso do Firefox: use o Chrome ou o Edge |
| `keyframes` | os quadros-chave vêm a mais de 4,5 s um do outro, e os segmentos da live ficariam longos demais |
| `one-keyframe`, `no-video` | em 8 s não chegou vídeo bastante para decidir: conexão lenta no começo, ou transmissão sem imagem |
| `size:1920x1080` | a imagem é maior que a resolução escolhida na sala de controle |
| `reordering`, `profile:…`, `pixels:…`, `level:…` | um H.264 que nem todo player toca como está |
| `bitrate` | uma taxa muito acima da pedida ao navegador |
| `lost-chunk`, `unreadable`, `probe-timeout` | o começo da gravação chegou incompleto, ou o servidor estava ocupado demais para examiná-lo em 3 s |

A decisão é tomada uma vez, nos primeiros segundos: uma transmissão que começou recodificando segue assim até parar. Parar e iniciar de novo na sala de controle refaz a decisão. Pelo OBS o servidor nunca recodifica.

## Onde ficam os seus dados

Em dois volumes do Docker. Se eles se perderem, a biblioteca se perde junto.

| Volume | Conteúdo |
|---|---|
| `qqplay_postgres` | contas, registros de mídia, comentários, playlists, legendas |
| `qqplay_media` | uploads originais, pôsteres, segmentos HLS |

Um terceiro volume, `qqplay_live`, guarda só o que está em andamento: o HLS
das lives no ar e as gravações que ainda não viraram vídeo. Ele não precisa de
backup, mas não o apague durante uma live.

Em produção (`docker-compose.prod.yml`), o `qqplay_caddy_data` guarda os
certificados HTTPS. Sem ele, o Caddy pede certificados novos, então também
dispensa backup; só não o apague à toa, porque o Let's Encrypt limita quantos
certificados um domínio recebe por semana.

## Backup

Os dois, juntos, com a stack rodando:

```bash
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > qqplay-$(date +%F).dump
docker run --rm -v qqplay_media:/data -v "$PWD":/backup alpine \
  tar czf /backup/media-$(date +%F).tar.gz -C /data .
```

Guarde os dois arquivos juntos. Um dump do banco sem o volume de mídia restaura
um catálogo de links quebrados; a mídia sem o banco é uma pasta que ninguém
consegue navegar.

O `deploy/backup.sh` faz a parte do banco e guarda 14 dias de cópias em
`~/qqplay-backups` (`BACKUP_DIR` e `KEEP_DAYS` mudam isso); agende-o no cron
para toda noite. Copiar o volume de mídia inteiro todo dia para o mesmo disco
só ocupa espaço: leve-o para outra máquina com `rsync`, que copia apenas o que
mudou. Os comandos estão no [guia da Oracle](deploy/oracle/README.md#backup).

## Restauração

```bash
docker compose up -d db
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < qqplay-2026-11-03.dump
docker run --rm -v qqplay_media:/data -v "$PWD":/backup alpine \
  sh -c "rm -rf /data/* && tar xzf /backup/media-2026-11-03.tar.gz -C /data"
docker compose up -d
```

O container web aplica as migrações pendentes ao iniciar, então é seguro
restaurar um dump feito antes de uma atualização.

## Verificação depois da restauração

```bash
docker compose ps                      # todos os serviços com status Up
curl -s localhost:8000/health/         # {"status": "ok"}
```

Em produção, o portal não fica exposto na porta 8000: confira pelo domínio,
com `curl -s https://seu-dominio/health/`.

Depois abra a biblioteca e confira três itens por amostragem: pôster, reprodução
e faixa de legenda.

## Cuidados de rotina

- **O armazenamento cresce, e isso é esperado.** Cada vídeo mantém o original e
  mais uma cópia por versão (rendition). Confira o `docker system df` todo mês.
- **Codificações com falha ficam visíveis.** Tudo o que não pôde ser processado
  aparece em `/manage/`, na aba *Com falha*, com o motivo. Nada fica parado na
  fila sem aviso: uma codificação interrompida por uma reinicialização (uma
  atualização, a máquina caindo) é marcada como falha quando o worker volta, e
  sai com "Tentar de novo".
- **Atualizações**: `git pull` e `docker compose up -d --build`, fora do horário
  das lives, porque reiniciar os serviços derruba uma transmissão em andamento.
  Depois, `docker image prune -f` libera o espaço das imagens antigas.
- **A chave secreta** do `.env` assina as sessões. Trocá-la desconecta todo
  mundo.
- **Gravações de live que falharam ficam guardadas.** Se uma gravação não puder
  ser publicada, a sala de controle da live mostra o motivo, e os arquivos de
  cada conexão continuam em `qqplay_live`, na pasta `recordings`. Apague-os
  depois de recuperar o que precisar.
- **O segredo das lives** (`LIVE_HOOK_SECRET`) precisa ser o mesmo no portal e
  no serviço `live`. Depois de trocá-lo, reinicie os dois.

## Vídeos privados e links assinados

Os arquivos de um vídeo privado não saem por `/media/` sem um token. Esse é o
comportamento desde a correção de segurança que trouxe os links assinados; antes,
qualquer pessoa com a URL baixava o original, o HLS inteiro e o pôster.

- **Formato:** `/media/s/<token>/media/AAAA/MM/<uid>/...`. Um token cobre a
  pasta inteira do vídeo: os caminhos relativos dos playlists herdam o prefixo.
  As legendas são assinadas com o identificador do vídeo dono.
- **Validade:** o token é `<janela>.<assinatura>`. Uma janela dura
  `MEDIA_SIGNED_URL_SECONDS` (padrão 21600, ou seja, 6 horas), e o link vale na
  janela em que foi feito e na seguinte. Na prática, dura de 6 a 12 horas, e
  quem começa a assistir perto da virada não é cortado no meio. Links feitos
  para o mesmo vídeo na mesma janela são iguais, o que ajuda o cache.
- **Quem recebe o link:** o dono (na página e no editor), e o quadro de uma
  escola integrada, pelo `play_info`. Quem tem o link assinado consegue baixar
  o vídeo até o fim da validade, e um link de escola funciona assim por desenho.
- **Revogação:** trocar `SECRET_KEY` invalida todos os links assinados, além de
  desconectar todo mundo (veja a seção acima). Um vídeo que vira privado deixa
  de responder nos links públicos antigos na hora. Um link assinado que já foi
  emitido continua valendo até o fim da janela seguinte.
- **Grafias de caminho:** um caminho que nomeia uma pasta protegida de outra
  forma (outra caixa, como `MEDIA/`, ponto ou espaço no fim de um segmento, uid
  em maiúsculas), e qualquer nome com `~` (o nome curto 8.3 que o Windows dá a
  uma pasta, como `GL4AY9~1`) responde 404 em qualquer sistema. O Windows trata
  esses nomes como a mesma pasta; o Linux, não. Dentro de `media/` só existe o
  formato `media/AAAA/MM/<uid>/<arquivo>`, e dentro de `subtitles/` só
  `subtitles/AAAA/MM/<arquivo>`; o Django tira o `~` de todo nome gravado, então
  nenhum arquivo legítimo o tem. Avatares e as demais pastas não mudam.
- **Listas e páginas:** miniatura assinada só sai para quem pode abrir o vídeo
  (`access.can_view_media`). Numa playlist, entrada que você não pode abrir
  aparece sem miniatura e sem título. Na lista de lives, a miniatura da gravação
  só aparece para quem pode abrir a gravação.
- **Visibilidade da gravação:** a gravação de uma live recebe a visibilidade da
  live quando ela termina, e não acompanha depois. Se a live mudar de visibilidade
  depois, a gravação continua com a antiga. Quem pode abrir a gravação é o que
  vale na página; a lista só mostra a miniatura nesse mesmo caso.
- **Admin:** o formulário de mídia mostra os links assinados, somente leitura.
  Nenhum link plano de arquivo privado aparece no admin.
- **Caddy:** nenhuma mudança. `deploy/Caddyfile` já encaminha todo `/media/` ao
  portal, e o cabeçalho `Cache-Control: private` chega ao navegador porque o
  Caddy copia esse cabeçalho junto com o arquivo.
- **Conferir depois de publicar:** troque `SEU-DOMINIO`, `AAAA/MM` e `uid` pelo
  caminho de um vídeo privado. O pedido sem token deve responder 404:

  ```bash
  curl -I https://SEU-DOMINIO/media/media/AAAA/MM/UID/clip.mp4
  ```

  Pelo link assinado que a página do dono mostra, deve responder 200.
- **O que há dentro de `qqplay_media`, e o que sai por `/media/`:**

  | Pasta | Conteúdo | Pela rota `/media/` |
  |---|---|---|
  | `media/AAAA/MM/<uid>/` | original, pôster, HLS, prévias de um vídeo | só com token, se o vídeo for privado |
  | `subtitles/AAAA/MM/` | arquivos de legenda | só com token, se o vídeo dono for privado |
  | `avatars/` | fotos de perfil | sempre, como antes |
  | `uploads/<id>/` | partes de um envio ainda em andamento | **nunca**, nem com token (404) |

  As gravações de live ficam em `LIVE_RECORDINGS_DIR` (padrão `.live/recordings`,
  e no Docker, o volume `qqplay_live`), fora de `qqplay_media`: não são servidas
  por `/media/`. Não aponte `LIVE_RECORDINGS_DIR` para dentro de `MEDIA_ROOT`.
  A codificação escreve só dentro da pasta do próprio vídeo, sem temporários
  em outro lugar.
- **O que continua como antes:** arquivos de `avatars/` e uma pasta
  `media/AAAA/MM/<uid>` sem registro de vídeo são servidos como sempre. Apagar um
  vídeo pelo portal remove a pasta junto; só sobra pasta quando o arquivo foi
  apagado fora do portal, por exemplo direto no volume.

## Uma coisa que não é uma tarefa

Este repositório não contém código de nenhum sistema anterior, e a licença dele
diz isso com precisão. Se isso mudar algum dia — um arquivo copiado de outro
lugar —, a licença tem que mudar junto, no mesmo commit.

## WebM com VP9 nas videoaulas

O worker de mídia gera HLS e uma cópia progressiva WebM com VP9 para cada novo upload de vídeo, incluindo os arquivos enviados pela Escola. O FFmpeg precisa dos encoders libvpx-vp9 e libopus. A conversão usa qualidade constante (CRF 32), mantém a cadência da fonte e, quando há áudio, gera Opus estéreo a 96 kbit/s. O original permanece disponível. A tarefa publica o WebM somente após concluir o arquivo. Falha nessa etapa é registrada no log do worker e permite publicar a aula com o HLS já preparado.

Atualizar o worker, o servidor web e os arquivos estáticos do player. O worker publica o arquivo `video-vp9.webm` junto à playlist HLS no volume de mídia compartilhado. As aulas existentes continuam com as fontes já disponíveis. Um novo processamento gera a cópia VP9. O Firefox desktop no Linux tenta a cópia VP9 quando reconhece o formato. Um erro na reprodução aciona a seleção anterior de HLS e arquivo original. Os demais navegadores e as transmissões ao vivo mantêm a seleção anterior.
