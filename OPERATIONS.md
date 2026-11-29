# Operações

Tarefas do dia a dia de uma instância do QQplay em funcionamento.

## CPU ao preparar replays

No Dokploy e no Compose de produção, o serviço `worker` tem uma cota padrão de **0,75 núcleo lógico** para todo o contêiner, incluindo o FFmpeg. Em uma VPS de dois vCPUs, isso corresponde a cerca de 37,5% da capacidade total para o worker. O portal, as lives no ar e os demais serviços têm consumo próprio.

O limite vale para a finalização de replays e para os uploads que usam o mesmo worker. As resoluções adaptativas continuam disponíveis quando o processamento termina. Uma cota menor deixa mais CPU livre e pode aumentar o tempo de espera na fila. Para ajustar, defina `MEDIA_WORKER_CPUS` no ambiente do Compose (aba **Environment** no Dokploy) e reimplante a configuração. Para conferir o limite aplicado, consulte `HostConfig.NanoCpus` no `docker inspect` do contêiner `worker`. Com o padrão, o valor é `750000000`.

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

## Uma coisa que não é uma tarefa

Este repositório não contém código de nenhum sistema anterior, e a licença dele
diz isso com precisão. Se isso mudar algum dia — um arquivo copiado de outro
lugar —, a licença tem que mudar junto, no mesmo commit.
