<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="static/brand/logo-wordmark-dark.svg">
  <img src="static/brand/logo-wordmark-light.svg" alt="QQplay" width="240">
</picture>

### Sua plataforma de vídeo, no seu próprio servidor.

Vídeo adaptativo, lives, playlists, legendas e um estúdio para quem cria.<br>
Auto-hospedada, em português e feita do zero.

[![Python 3.13](https://img.shields.io/badge/Python-3.13-2ee6a6?style=flat-square&logo=python&logoColor=white&labelColor=0b1019)](https://www.python.org/)
[![Django 5.2](https://img.shields.io/badge/Django-5.2-22d3ee?style=flat-square&logo=django&logoColor=white&labelColor=0b1019)](https://www.djangoproject.com/)
[![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17-7c6cff?style=flat-square&logo=postgresql&logoColor=white&labelColor=0b1019)](https://www.postgresql.org/)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-22d3ee?style=flat-square&logo=docker&logoColor=white&labelColor=0b1019)](docker-compose.yml)
[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-2ee6a6?style=flat-square&labelColor=0b1019)](LICENSE)
[![Idiomas](https://img.shields.io/badge/idiomas-pt--BR%20%C2%B7%20en-7c6cff?style=flat-square&labelColor=0b1019)](#idiomas)

[**Começar**](#começar) &nbsp;·&nbsp;
[**Recursos**](#recursos) &nbsp;·&nbsp;
[**Colocar no ar**](#colocar-no-ar) &nbsp;·&nbsp;
[**Lives**](#lives) &nbsp;·&nbsp;
[**Arquitetura**](#arquitetura) &nbsp;·&nbsp;
[**Desenvolvimento**](#desenvolvimento)

</div>

<br>

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/home-light.jpg">
  <img src="docs/screenshots/home-dark.jpg" alt="A biblioteca do QQplay, com destaque, seção Em alta e filtros">
</picture>

<br>

## Sobre

O QQplay é uma plataforma de mídia auto-hospedada, construída em clean room:
nenhum código foi aproveitado de implementações anteriores. O código da
aplicação é trabalho original sob a licença MIT (veja [`LICENSE`](LICENSE)), e
os recursos de terceiros estão listados em [Licenças](#licenças).

> [!NOTE]
> **Fase 5 de 6.** Tudo o que está em [Recursos](#recursos) está pronto: a
> curadoria e as legendas foram concluídas e a interface foi reconstruída de
> ponta a ponta. Falta a virada (cut-over) em si.

<table>
  <tr>
    <td width="33%" valign="top">
      <h3>📺 Vídeo que se adapta</h3>
      <p>Cada vídeo vira uma escada HLS de até três qualidades, com prévia na barra de progresso, capítulos e legendas.</p>
    </td>
    <td width="33%" valign="top">
      <h3>🔴 Lives sem complicação</h3>
      <p>Transmita pelo OBS ou pelo navegador, com chat e embed. Quando a live termina, a gravação vira um vídeo da biblioteca.</p>
    </td>
    <td width="33%" valign="top">
      <h3>🧩 Cabe em dois núcleos</h3>
      <p>Roda numa máquina gratuita da Oracle Cloud, com HTTPS automático, e não depende de nenhuma CDN.</p>
    </td>
  </tr>
  <tr>
    <td width="33%" valign="top">
      <h3>🎛️ Estúdio para quem cria</h3>
      <p>Métricas, edição, miniaturas, capítulos e um editor de legendas sincronizado com o vídeo.</p>
    </td>
    <td width="33%" valign="top">
      <h3>🛡️ Regras num só lugar</h3>
      <p>Cinco papéis e três níveis de visibilidade, cada um definido num único módulo e testado.</p>
    </td>
    <td width="33%" valign="top">
      <h3>🌐 Português primeiro</h3>
      <p>Interface em português do Brasil, com inglês a um clique, temas escuro e claro e layout para celular.</p>
    </td>
  </tr>
</table>

## Galeria

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/watch.jpg" alt="Página de vídeo: player adaptativo com marcadores de capítulo e prévia em storyboard na barra de progresso">
      <p align="center"><sub><b>Página de vídeo</b> · player adaptativo, capítulos e prévia na barra</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/studio.jpg" alt="Estúdio do criador">
      <p align="center"><sub><b>Estúdio</b> · métricas, filtros e edição de cada mídia</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/manage.jpg" alt="Gerenciar: filas, estatísticas e papéis das contas">
      <p align="center"><sub><b>Gerenciar</b> · fila de codificação, estatísticas e papéis</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/home-light.jpg" alt="Biblioteca, tema claro">
      <p align="center"><sub><b>Tema claro</b> · a mesma biblioteca, com outra paleta</sub></p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/phone.jpg" alt="Página de vídeo no celular" width="260"><br>
  <sub><b>No celular</b> · a mesma página de vídeo, em uma coluna</sub>
</p>

## Recursos

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>🎞️ Mídia e codificação</h4>
      <ul>
        <li>Pipeline ffprobe/ffmpeg: pôster, escada HLS com <code>CODECS</code> e storyboard para a prévia na barra de progresso</li>
        <li>Áudio com a capa embutida ou um pôster com a forma de onda</li>
        <li>Imagens com miniaturas que respeitam o EXIF e PDFs com prévia da primeira página (poppler)</li>
        <li>Upload em partes retomável: novas tentativas, retomada depois de recarregar a página, cancelamento e limpeza de sessões abandonadas</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h4>▶️ Player e página de vídeo</h4>
      <ul>
        <li>Player próprio com menu de qualidade, velocidade, legendas, PiP, modo teatro, painel de estatísticas e atalhos de teclado</li>
        <li>Capítulos e prévias na barra de progresso</li>
        <li>Comentários com respostas, fixados em momentos do vídeo, e a lista "A seguir"</li>
        <li>Página de embed com tempo inicial, autoplay, título e controles</li>
        <li>oEmbed: sites que conhecem o portal (o WordPress com o plugin, serviços como o Iframely) transformam o endereço de um vídeo ou de uma live no player</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h4>🔴 Lives</h4>
      <ul>
        <li>Transmissão pelo OBS ou pelo navegador, entregue em HLS</li>
        <li>Chat com reações, perguntas com votos, mensagem fixada, modo lento e selo Streaming para a equipe</li>
        <li>A gravação publicada como vídeo quando a live termina, e a presença de cada aluno</li>
        <li>A live, o chat e os vídeos com comentários dentro do site da sua escola, com o login, as turmas e a cara da escola, mais API e webhooks (<a href="#integração-com-a-sua-escola">veja como</a>)</li>
        <li>Plugin de WordPress, baixado do próprio portal: shortcode para cada live e vídeo, alunos identificados pelo login do site e cursos do LearnDash, Tutor LMS e LifterLMS como turmas (<a href="#wordpress">veja como</a>)</li>
        <li>Ou como atividade de um curso no Moodle, Canvas e outros LMS, pelo padrão LTI 1.3: o aluno chega identificado pelo LMS (<a href="#moodle-canvas-e-outros-lms-lti-13">veja como</a>)</li>
        <li>Para quem vende por Hotmart, Kiwify, Memberkit e parecidas: lista de matrículas alimentada pelos webhooks de compra, login por código no e-mail e link da aula</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h4>📚 Biblioteca e playlists</h4>
      <ul>
        <li>Destaque, seção "Em alta", filtros por tipo e categoria e ordenação</li>
        <li>Playlists: criar, salvar a partir de qualquer vídeo, reordenar e compartilhar</li>
        <li>Fila "reproduzir tudo" com autoplay</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h4>🎛️ Estúdio e canal</h4>
      <ul>
        <li>Estúdio do criador: métricas, filtros, edição de detalhes, miniatura, capítulos, reprocessar e excluir</li>
        <li>Legendas: upload em SRT ou VTT, editor de falas sincronizado com uma prévia e download em WebVTT e SRT</li>
        <li>Páginas de canal e configurações da conta</li>
        <li>Imagem do perfil: 16 personagens, a própria foto (enquadrada no navegador e salva sem metadados) ou as iniciais</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h4>🛡️ Contas, papéis e curadoria</h4>
      <ul>
        <li>Contas por e-mail com <code>django-allauth</code>, em estilo próprio: cadastro, login, redefinição de senha e gestão de e-mails</li>
        <li>Escada de papéis com cinco níveis, lida por um único módulo de política</li>
        <li>Visibilidade em um só módulo: pública, não listada (só com o link) ou privada</li>
        <li>Curadoria: fila de codificação, falhas com nova tentativa, moderação de comentários e papéis das contas</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h4>🌐 Interface</h4>
      <ul>
        <li>Temas escuro e claro e layout para celular</li>
        <li>Português do Brasil (padrão) e inglês, com seletor de idioma</li>
        <li>Páginas de erro com a marca</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h4>🔌 API e operação</h4>
      <ul>
        <li>API REST de mídia com regras de visibilidade e permissões por objeto</li>
        <li>API de sessão (<code>/api/v1/whoami/</code>) e verificações de liveness e readiness</li>
        <li>Página de status (<code>/health/ready/</code>) e API navegável (<code>/api/v1/</code>) no navegador, com o JSON de sempre para scripts e monitores</li>
        <li>Projeto Django com configurações por ambiente e integração com o Celery</li>
        <li>Modelos do domínio de mídia: mídia, categoria, playlist, comentário, legenda e capítulo</li>
        <li>Guia de backup e restauração no <a href="OPERATIONS.md"><code>OPERATIONS.md</code></a></li>
      </ul>
    </td>
  </tr>
</table>

## Começar

### Com Docker

**Requisitos:** Docker com o plugin Compose. A imagem já traz o ffmpeg e o
poppler, então a codificação funciona sem configuração extra.

**1. Crie o `.env`.** Os valores dele sobrepõem os padrões do `.env.docker`.

```bash
cp .env.docker .env
```

> [!WARNING]
> Troque `SECRET_KEY` e `LIVE_HOOK_SECRET` no `.env` antes de expor a máquina na
> rede.

**2. Suba a stack.**

```bash
docker compose up -d
```

**3. Crie o administrador.**

```bash
docker compose exec web python manage.py createsuperuser
```

Pronto: abra <http://localhost:8000>. A primeira inicialização aplica as
migrações e coleta os arquivos estáticos, e os workers esperam o banco de dados
ficar pronto em vez de disputar com ele. A mídia enviada fica no volume `media`,
e as lives em andamento no volume `live`. Os serviços estão descritos em
[Arquitetura](#arquitetura).

### Sem Docker

**Requisitos:** Python 3.13, [`uv`](https://docs.astral.sh/uv/) (recomendado) ou
`pip`, e o ffmpeg e o ffprobe para vídeo e áudio. O `pdftoppm` do poppler, para
as prévias de PDF, é opcional.

```bash
uv venv .venv --python 3.13
uv pip install -r requirements.txt

python manage.py migrate
python manage.py createsuperuser

python manage.py runserver
```

> [!TIP]
> Sem `POSTGRES_HOST`, o projeto roda em SQLite, então não é preciso mais nada
> para começar. Defina `POSTGRES_HOST` (e as variáveis relacionadas) para usar o
> PostgreSQL. Em desenvolvimento, o Celery executa as tarefas inline: um upload é
> codificado antes de a requisição "complete" responder.

### Conteúdo de demonstração

```bash
python manage.py seed_demo           # cerca de um minuto
python manage.py seed_demo --quick   # clipes mais curtos
```

Gera seis vídeos (1080p e 720p, para você ver a escada inteira), três áudios,
três imagens e um PDF com o ffmpeg e o Pillow, passa tudo pelo pipeline real e
acrescenta capítulos, legendas em inglês e em português, comentários com
respostas e três playlists. O conteúdo é escrito em português, como a interface
padrão.

> [!CAUTION]
> O comando cria quatro contas com uma senha conhecida (`demo-pass-123`). Por
> isso ele se recusa a rodar com `DEBUG` desligado, a menos que você passe
> `--force`.

## Colocar no ar

<table>
  <tr>
    <td width="33%" valign="top">
      <h4>🐳 Docker Compose + Caddy</h4>
      <p>A stack de produção numa máquina só, com HTTPS automático.</p>
      <p><a href="docker-compose.prod.yml"><code>docker-compose.prod.yml</code></a></p>
    </td>
    <td width="33%" valign="top">
      <h4>☁️ Oracle Cloud, de graça</h4>
      <p>O passo a passo numa máquina Always Free de 2 núcleos e 12 GB.</p>
      <p><a href="deploy/oracle/README.md"><b>Guia da Oracle →</b></a></p>
    </td>
    <td width="33%" valign="top">
      <h4>🧩 Dokploy</h4>
      <p>A mesma stack atrás do Traefik de uma máquina que já roda o Dokploy.</p>
      <p><a href="deploy/dokploy/README.md"><b>Guia do Dokploy →</b></a></p>
    </td>
  </tr>
</table>

O `docker-compose.prod.yml` vai por cima do `docker-compose.yml` e transforma a
mesma stack numa instalação para a internet:

- **HTTPS:** o Caddy atende nas portas 80 e 443 com certificado automático e
  entrega o portal, o HLS das lives e os arquivos de mídia. O portal só decide
  como cada arquivo sai, via `MEDIA_ACCEL_REDIRECT`.
- **Dois núcleos:** a codificação roda uma por vez, com prioridade menor que a
  das lives, e as tarefas rápidas ganham um worker próprio (`tasks`).
- **Pouca superfície:** só as portas 80, 443 e 1935 ficam abertas, e os logs são
  rotacionados.

### Vídeos privados: links assinados

Os arquivos de um vídeo privado (o original, o pôster, as prévias da barra de
progresso, o HLS e as legendas) só saem por um link assinado, no formato
`/media/s/<token>/<caminho>`. O token é um HMAC, com a chave secreta, sobre o
identificador do vídeo e uma janela de tempo. Cada janela dura
`MEDIA_SIGNED_URL_SECONDS` (6 horas por padrão), e um link vale na janela em que
foi feito e na seguinte. Um pedido a `/media/...` sem token, para um vídeo
privado, responde 404, inclusive para quem está logado: a página do dono e o
quadro de uma escola recebem os links assinados. Vídeos públicos e não listados
mantêm os links de sempre. O Caddy não muda: ele já encaminha todo `/media/` ao
portal. Detalhes e como conferir estão em [OPERATIONS.md](OPERATIONS.md).

O `deploy/configure.sh` escreve o `.env` de produção a partir do domínio, com
senhas geradas na hora.

Numa máquina que já roda o [Dokploy](https://dokploy.com), o Traefik dele ocupa
as portas 80 e 443. Nesse caso, o `docker-compose.dokploy.yml` põe a mesma stack
atrás desse Traefik.

## Arquitetura

```mermaid
flowchart TB
    viewer(["💻 Navegador"])
    obs(["🎥 OBS"])
    subgraph stack ["Em produção · uma máquina"]
        caddy["Caddy<br>HTTPS e arquivos de mídia"]
        live["live<br>nginx-rtmp → HLS"]
        web["web<br>Django + gunicorn"]
        events["events<br>avisos das lives (SSE)"]
        db[("PostgreSQL")]
        redis[("Redis")]
        worker["worker<br>codificação com ffmpeg"]
        tasks["tasks<br>tarefas rápidas"]
        beat["beat<br>agendador"]
    end
    viewer -- "HTTPS 443" --> caddy
    obs -- "RTMP 1935" --> live
    caddy --> web
    caddy -- "/live/…/events/" --> events
    caddy -- "/hls" --> live
    live -- "chamadas" --> web
    web --> db
    web --> redis
    events --> db
    beat --> redis
    redis --> worker
    redis --> tasks
```

| Serviço | Função |
|---|---|
| `web` | gunicorn, serve o site e a API; healthcheck em `/health/` |
| `worker` | worker do Celery: transcodificação, miniaturas, storyboards |
| `beat` | agendador do Celery: limpeza dos uploads abandonados e manutenção das lives |
| `live` | nginx com o módulo RTMP: recebe o OBS na porta 1935 e entrega o HLS na 8080 (veja [Lives](#lives)) |
| `db` | PostgreSQL 17 |
| `redis` | cache e broker |
| `caddy` | só em produção: HTTPS automático na frente de tudo |
| `tasks` | só em produção: worker das tarefas rápidas, que nunca espera uma codificação |
| `events` | só em produção: o mesmo código sob uvicorn (ASGI), que segura milhares de conexões abertas e avisa as páginas das lives quando algo muda |

### Como foi pensado

<details>
<summary><b>Streaming é uma escada, não um arquivo</b></summary>

<br>

Cada vídeo é codificado em até três versões (1080/720/480 ou 720/480/360,
conforme a origem) e em um `master.m3u8` que as lista com resolução, largura de
banda e os `CODECS` da RFC 6381, lidos de volta dos segmentos codificados. A
origem nunca é ampliada. Para novos uploads de vídeo, o worker também gera uma
cópia WebM com VP9 e áudio Opus, quando presente. O Firefox desktop no Linux
prioriza essa cópia. Caso ela falte ou a reprodução falhe, o player tenta HLS.
Na reprodução adaptativa, ele usa hls.js ou o suporte nativo da Apple, com o
arquivo original disponível como última alternativa.

</details>

<details>
<summary><b>A escada cabe em dois núcleos</b></summary>

<br>

Um único ffmpeg lê e decodifica a origem uma vez e gera todas as versões. A
versão mais alta é a própria origem, copiada sem recodificar, quando o navegador
já consegue tocá-la (H.264 de 8 bits em 4:2:0, na altura exata, com quadro-chave
a cada 10 s no máximo e taxa que dê para assistir), como costumam ser as
gravações do OBS, do Zoom e das lives do portal. As outras usam qualidade
constante com teto (CRF 21, preset `veryfast`): aula com slides gasta muito
menos que o teto, e cena agitada recebe o teto.

Numa aula de teste em 1080p isso cortou o processamento em 56% e o disco em 47%,
com a versão de cima idêntica à origem e SSIM de 0,998 nas outras. Num vídeo
agitado, que não se qualifica para a cópia, o corte foi de 22%, com a mesma
qualidade. Os quadros-chave das versões codificadas caem a cada 6 s, nas bordas
dos segmentos, e o `master.m3u8` anuncia a banda medida nos próprios segmentos.

</details>

<details>
<summary><b>A prévia da barra de progresso é uma requisição só</b></summary>

<br>

O pipeline também grava um storyboard — uma única folha de sprites com até 100
miniaturas — e os metadados da grade. Passar o mouse sobre a barra de progresso
mostra o quadro certo sem buscar mais nada. Nos vídeos longos, as miniaturas vêm
só dos quadros-chave: numa aula de 15 minutos, um nono do processamento.

</details>

<details>
<summary><b>Nada na biblioteca parece quebrado</b></summary>

<br>

O áudio ganha a capa embutida ou, na falta dela, uma forma de onda desenhada nas
cores da marca; as imagens ganham uma miniatura na orientação correta; os PDFs
ganham uma prévia da primeira página. Um `.mp4` que só tem som é reclassificado
como áudio. Os pôsteres são uma conveniência: se não for possível gerar um, o
item é publicado mesmo assim.

</details>

<details>
<summary><b>A mídia é servida com byte ranges, com segurança</b></summary>

<br>

`apps/media/serving.py` responde `206` a requisições com `Range` (e `416` às
impossíveis). Toda resposta leva `X-Content-Type-Options: nosniff` e uma CSP de
sandbox; o que não for áudio, vídeo, imagem ou PDF é enviado como download,
então um HTML ou SVG enviado nunca consegue rodar script com os cookies do
portal. Para tráfego real, coloque nginx ou um armazenamento de objetos na
frente.

</details>

<details>
<summary><b>Visibilidade é dado, lido em um só lugar</b></summary>

<br>

`apps/media/access.py` define quem pode ver o quê: itens públicos aparecem nas
listagens; itens não listados abrem para quem tem o link (página, embed,
legendas, detalhe na API), mas nunca aparecem em listagens; itens privados são
do dono e dos curadores. As páginas de playlist filtram as entradas com as
mesmas regras, então uma playlist pública não vaza o vídeo privado de ninguém.

</details>

<details>
<summary><b>Papéis são dados, não condicionais</b></summary>

<br>

`apps/rbac/roles.py` define a escada e `apps/rbac/permissions.py` é o único
módulo que a lê. Views e templates perguntam `can_curate_others(user)`, nunca
`user.role == "editor"`. Um gestor pode conceder papéis até o próprio nível,
nunca acima dele.

</details>

<details>
<summary><b>Uploads sobrevivem a redes ruins</b></summary>

<br>

O navegador envia partes de 5 MB com XMLHttpRequest (para mostrar progresso,
velocidade e tempo restante reais), tenta cada uma de novo com backoff
exponencial, ressincroniza ao receber `409` e lembra a sessão de cada arquivo,
então escolher o mesmo arquivo depois de recarregar a página continua de onde
parou. Os bytes são lidos do stream bruto, então partes de até 32 MB funcionam
independentemente de `DATA_UPLOAD_MAX_MEMORY_SIZE`. O arquivo parcial é apagado
assim que o item de mídia passa a existir, e o beat remove as sessões
abandonadas há mais de `UPLOAD_SESSION_TTL_HOURS` (ou rode
`manage.py purge_uploads`).

</details>

<details>
<summary><b>Excluir uma mídia libera o disco</b></summary>

<br>

Remover um item remove a pasta dele — original, pôster, escada HLS e
storyboard — depois que a transação é confirmada.

</details>

<details>
<summary><b>Endereços de e-mail são dados pessoais</b></summary>

<br>

As páginas públicas mostram nomes de exibição; a API só devolve o endereço de um
dono ou autor à própria pessoa e aos curadores.

</details>

<details>
<summary><b>O e-mail é o identificador</b></summary>

<br>

Não existe coluna de nome de usuário em lugar nenhum. Os endereços são
normalizados para minúsculas ao salvar, para que uma pessoa não consiga ter duas
contas só trocando maiúsculas por minúsculas.

</details>

<details>
<summary><b>O logotipo é feito de curvas, não de texto</b></summary>

<br>

`static/brand/` é gerado por `tools/build_logo.py`, que converte a fonte Space
Grotesk em curvas. O símbolo é um botão de play cortado em três degraus — a
escada de bitrates que a plataforma codifica. O mesmo script recorta as fontes
da interface só com os caracteres usados, guarda-as no repositório e monta o
sprite de ícones, então o site não depende de nenhuma CDN para funcionar.

</details>

<details>
<summary><b>As configurações falham de forma segura</b></summary>

<br>

`config/settings/prod.py` gera um erro já na importação quando falta
`SECRET_KEY` ou `ALLOWED_HOSTS`, em vez de subir em produção com um valor padrão
de desenvolvimento.

</details>

## Lives

Transmissões ao vivo para aulas e eventos, no estilo do Vimeo: quem apresenta
transmite pelo OBS, o público assiste na página da live (ou num embed no site da
escola) com chat, e a gravação vira um vídeo da biblioteca quando a live
termina.

```mermaid
flowchart LR
    agendada["🗓️ Agendada<br>contagem regressiva"] --> noar["🔴 No ar<br>HLS + chat"]
    noar -- "o OBS caiu" --> interrompida["⏸️ Interrompida<br>espera 2 min"]
    interrompida -- "voltou" --> noar
    interrompida -- "não voltou" --> encerrada
    noar -- "Encerrar live" --> encerrada["⏹️ Encerrada"]
    encerrada --> video["🎞️ Vídeo na biblioteca"]
```

**Como funciona.** O serviço `live` é o nginx com o módulo RTMP
(`docker/live`). O OBS publica com a chave mostrada na sala de controle; o nginx
pergunta ao portal se a chave vale, reempacota o sinal em HLS sem recodificar
(cabe numa máquina de dois núcleos) e avisa o portal quando o sinal cai e quando
a gravação de cada conexão termina. Se o OBS cair, a live fica "interrompida"
por `LIVE_RECONNECT_GRACE_SECONDS` (dois minutos) esperando a volta; depois
disso, ou com o botão "Encerrar live", ela termina. O portal junta as gravações
e publica o resultado como um vídeo comum, que passa pelo pipeline de sempre. O
mesmo código de embed mostra a contagem regressiva, a transmissão e, no fim, a
gravação.

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>🎥 Pelo OBS</h4>
      <p>Em Configurações → Transmissão, escolha o serviço Personalizado, com o servidor e a chave da sala de controle. Em Saída: vídeo H.264 com intervalo de quadro-chave de 2 s e áudio AAC; para 720p, de 2.500 a 4.000 Kbps. Como o servidor não recodifica, o público recebe exatamente a qualidade que o OBS envia.</p>
    </td>
    <td width="50%" valign="top">
      <h4>🌐 Pelo navegador</h4>
      <p>Na sala de controle, a aba "Por este navegador" transmite a câmera, ou a tela com o microfone, sem instalar nada. O navegador grava o vídeo em pedaços de um segundo e os envia ao portal; um processo do servidor (<code>apps/live/relay.py</code>) os entrega ao serviço <code>live</code> como se fosse o OBS, então o resto da live funciona igual. O vídeo do Chrome e do Edge, que já vem em H.264, segue como chegou; o dos outros navegadores é recodificado com o ffmpeg.</p>
    </td>
  </tr>
</table>

O que uma transmissão pelo navegador custa ao servidor depende do navegador. O
Chrome e o Edge enviam o vídeo em H.264, e o servidor o repassa sem
recodificar: só o áudio é convertido. Numa máquina de dois núcleos, uma
transmissão dessas em 720p ocupa cerca de 0,15 núcleo. O Firefox envia VP8, que
o servidor precisa recodificar: cerca de 0,6 núcleo em 720p, em rajadas a cada
segundo, e mais em 1080p. Conte com uma transmissão assim por vez. A sala de
controle mostra, ao lado da taxa de envio, se o vídeo está sendo repassado ou
recodificado, e o log do serviço `web` diz o motivo (veja
[CPU de uma transmissão pelo navegador](OPERATIONS.md#cpu-de-uma-transmissão-pelo-navegador)).

Repassado, o vídeo é o que o navegador codificou, a 2,5 Mbps em 720p e a
4,5 Mbps em 1080p: como no OBS, o público recebe o que foi enviado. A
transmissão pelo navegador exige o site em HTTPS (ou aberto como localhost); no
Safari não foi testada. Câmera e tela no mesmo quadro ainda pedem o OBS.

**Transmitir pela Escola.** O facilitador de um treinamento online transmite a
live pela própria Escola, sem OBS: a página `/embed/live/<id>/transmitir/` abre
dentro da Escola, com a câmera ou a tela do navegador, e tem o botão de encerrar
a live. O direito vem da claim `broadcast` do token da Escola, fica na sessão que
esse token abriu e dura até o `exp` desse token (no máximo 10 minutos, com 2 de
folga para o relógio, como no contrato). Outra sessão da mesma pessoa, como a do
espectador em outra aba, não o concede nem o retira, e a renovação do token pelo
quadro não interrompe o envio. Vale uma transmissão pelo navegador por vez no
servidor (`LIVE_BROWSER_MAX_STREAMS`): a Escola recebe 409 com `code: "limit"`
enquanto outra estiver no ar, e um relay que morreu não conta para esse limite.
As transmissões da sala de controle não são recusadas por esse limite, mas contam
para ele. Sem ffmpeg no servidor, o início responde 503. No celular, a captura de
tela depende do navegador: onde ele não a oferece, só a câmera é usada, e a
transmissão para se a tela apagar. As rotas usam a sessão do quadro no cabeçalho
`Authorization` e não usam cookie. A chave de transmissão do encoder não aparece
em logs nem em status: o redator de logs também a retira de qualquer endereço
RTMP. O contrato está em `docs/contrato-escola.md`
(seção 6, claim `broadcast`, e seção 6.1; SHA256
`1c1ec038e65e86adec69845281b8741361eea0de11d46671b368b0cee2636989`).

**Em produção.** Libere a porta TCP 1935 para o OBS. Sirva o HLS (porta 8080 do
serviço `live`, caminho `/hls/`) pelo mesmo proxy HTTPS do site: com o site em
HTTPS, o navegador bloqueia um HLS em HTTP. O `docker-compose.prod.yml` já faz
as duas coisas (veja [Colocar no ar](#colocar-no-ar)). As chamadas do nginx para
o portal chegam com o host `web`, que precisa estar em `ALLOWED_HOSTS` (o
`.env.docker` e o `deploy/configure.sh` já o incluem). Aulas longas demoram para
processar numa máquina pequena: a tarefa que publica a gravação ganha um limite
de tempo proporcional à duração.

> [!NOTE]
> **Limitações.** Uma qualidade só, a do OBS: converter a live em várias
> qualidades em tempo real exigiria muito mais processador. A latência é a do HLS
> comum, de 10 a 20 segundos, boa para aula com chat; para aula em que os alunos
> abrem câmera e microfone, use uma ferramenta de videoconferência. O endereço do
> HLS é aleatório e só aparece para quem pode ver a live, mas, como os arquivos
> de mídia, não pede login.

<details>
<summary><b>Variáveis das lives</b></summary>

<br>

| Variável | Para quê |
|---|---|
| `LIVE_HOOK_SECRET` | segredo compartilhado entre o serviço `live` e o portal; vazio, ninguém entra no ar |
| `LIVE_RTMP_URL` | o endereço que o OBS usa, ex. `rtmp://aulas.exemplo.com.br/live` |
| `LIVE_HLS_URL` | de onde o navegador busca o HLS, ex. `https://aulas.exemplo.com.br/hls` |
| `LIVE_CONTROL_URL` | controle interno do nginx (`http://live:8081/control`), usado para encerrar uma live |
| `LIVE_RECORDINGS_DIR` | onde o portal enxerga as gravações (`/app/live/recordings` no Docker) |
| `LIVE_RECONNECT_GRACE_SECONDS` | quanto tempo esperar o OBS voltar antes de encerrar a live |
| `LIVE_RTMP_INTERNAL_URL` | para onde o portal envia as transmissões pelo navegador (`rtmp://live:1935/live` no Docker) |
| `LIVE_BROWSER_DIR` | pasta de trabalho das transmissões pelo navegador (`/app/live/browser` no Docker) |
| `LIVE_BROWSER_MAX_STREAMS` | quantas transmissões pelo navegador podem estar no ar ao mesmo tempo no servidor (padrão 1); a Escola recebe 409 além disso |

</details>

<details>
<summary><b>Lives sem Docker, para desenvolver</b></summary>

<br>

Instale o nginx com o módulo (`apt install nginx-light libnginx-mod-rtmp`) e
rode o mesmo modelo de configuração apontando para o `runserver`, com o mesmo
segredo nos dois lados:

```bash
LIVE_HOOK_SECRET=dev-secret LIVE_PORTAL_URL=http://127.0.0.1:8000 \
LIVE_DATA_DIR=$PWD/.live LIVE_NGINX_USER=$(whoami) \
LIVE_NGINX_CONF=$PWD/.live/nginx.conf LIVE_NGINX_TEMPLATE=docker/live/nginx.conf.template \
sh docker/live/entrypoint.sh
```

```bash
LIVE_HOOK_SECRET=dev-secret python manage.py runserver
```

</details>

## Integração com a sua escola

A live e o chat dela podem aparecer dentro do site da sua escola virtual, com
os alunos comentando e reagindo com o nome e a foto que já têm lá, sem criar
conta aqui. Mensagens e reações são as mesmas da página da live: quem assiste
pelo portal e quem assiste pela escola conversa no mesmo chat.

No portal, em **Estúdio › Integrações**, crie uma integração com o endereço do
site (por exemplo `https://escola.com.br`). Ela tem uma **chave** (pública) e um
**segredo** (só no servidor da escola). A página da integração traz os exemplos
prontos em PHP, Node.js e Python, gera o código de cada live e abre uma prévia
com um aluno de teste.

A escola também fica sabendo quem concluiu cada vídeo: veja
[Conclusão de vídeo](#conclusão-de-vídeo). O que ainda falta (nota no LMS,
concluir a aula no WordPress e os testes que não foram feitos) está em
[`docs/integracao-fases-pendentes.md`](docs/integracao-fases-pendentes.md).

1. **No servidor da escola**, para o aluno logado, gere um JSON Web Token HS256
   assinado com o segredo e com a chave no cabeçalho (`kid`):

   | Campo | | |
   | --- | --- | --- |
   | `sub` | obrigatório | pseudônimo estável do aluno: um HMAC do id dele na escola, com um sal guardado na configuração da escola. Nunca o id cru, a chapa, o CPF ou o e-mail; a plataforma guarda e usa o mesmo valor em cada login |
   | `name` | obrigatório | nome mostrado no chat |
   | `exp` | obrigatório | validade; no máximo 24 h à frente (10 min é o bastante) |
   | `picture` | opcional | foto do aluno, só `https`; vira o avatar dele |
   | `moderator` | opcional | `true` para professores (veja as ferramentas abaixo) |
   | `groups` | opcional | as turmas do aluno, ex. `["3A", "3B"]`; `["*"]` vale por todas (para professores e equipe) |
   | `email` | opcional | só para referência no Admin |

2. **Na página da aula**, cole:

   ```html
   <div data-qqplay-live="ID_DA_LIVE" data-layout="both" data-token="TOKEN"></div>
   <script src="https://SEU_PORTAL/embed/sdk.js" async></script>
   ```

   `data-layout` é `both` (live e chat), `player` ou `chat`; `data-theme` é
   `dark` ou `light`. Em aulas longas, use `data-token-url="/qqplay-token"` no
   lugar de `data-token`: um endereço do site que responde `{"token": "…"}`
   para o aluno logado (`{"token": ""}`, 401 ou 403 para um visitante),
   chamado de novo quando a sessão do quadro termina. Como o token não fica
   escrito na página, ela pode ser guardada por um cache.
   Pelo script, `QQplay.mount(elemento, {live, layout, token, tokenUrl})`.

   Em sites que trocam de página sem recarregar (React, Vue, Next), o elemento
   pode entrar na página a qualquer momento: o script o encontra, e limpa o
   quadro quando o elemento sai. `data-lang="en"` mostra o quadro em inglês.
   O elemento recebe os eventos `qqplay:signed-in`, `qqplay:signed-out`,
   `qqplay:status` (agendada, no ar, encerrada) e `qqplay:error`; no quadro
   de um vídeo, também `qqplay:progress` e `qqplay:completed`
   ([Conclusão de vídeo](#conclusão-de-vídeo)). Se o
   navegador recusar o quadro (site fora da lista da integração, por
   exemplo), o script mostra uma explicação no lugar de um quadro em branco.

   Um vídeo da biblioteca entra do mesmo jeito, com os comentários dele:
   `<div data-qqplay-video="ID_DO_VIDEO" data-layout="both" …>` (ou `player`,
   `comments`). Os alunos comentam, respondem e clicam no tempo de um
   comentário para ir até aquele ponto do vídeo.

**Na escola, como no portal:**

- **Professores** (`moderator: true`) aparecem no chat com o selo
  **Streaming** e podem fixar uma mensagem no topo, responder perguntas,
  silenciar alguém por alguns minutos, ligar o modo lento e ocultar mensagens e
  comentários. O apresentador da live tem as mesmas ferramentas.
- **Perguntas:** o aluno marca a mensagem como pergunta; elas ficam numa aba
  própria, ordenadas pelos votos dos colegas, até alguém marcar como
  respondida.
- **Turmas:** uma live com o campo *Turmas da escola* preenchido (ou criada pela
  API com `classes`) só abre para quem traz uma dessas turmas em `groups`, e a
  gravação também. Vazio, abre para todos os alunos do site.
- **Lives privadas** e **vídeos privados** do dono da integração aparecem só para
  os alunos que o site conecta. Quando uma live termina, a gravação passa a
  tocar no mesmo quadro, com o chat.
- **Presença:** cada live guarda quem assistiu e por quantos minutos; o botão
  *Presença* na sala de controle mostra a lista e baixa um CSV, e a API devolve
  o mesmo com o id de cada aluno na escola.
- **Conclusão de vídeo:** cada vídeo guarda quanto dele cada aluno assistiu de
  verdade; com 90% está concluído. O botão *Quem assistiu*, na edição do
  vídeo, mostra a lista e baixa um CSV; a API e um webhook levam o mesmo ao
  servidor da escola ([detalhes](#conclusão-de-vídeo)).
- **Aparência:** cor de destaque, título do chat, o texto do selo e a opção de
  esconder os links para o portal, na página da integração.
- **Pessoas:** a página da integração lista quem entrou pelo site; dá para
  bloquear alguém (as sessões terminam na hora) ou excluir os dados de uma
  pessoa (LGPD), mantendo as mensagens como “Pessoa removida” ou apagando tudo.
- **Troca do segredo** com carência: o segredo antigo continua valendo por 1 h
  ou 24 h, para dar tempo de atualizar o servidor da escola, ou para na hora.
- **Sites:** os quadros só abrem dentro dos sites listados na integração
  (`Content-Security-Policy: frame-ancestors`). Vale `https://*.escola.com.br`
  para todos os subdomínios e `capacitor://localhost` para um app em Capacitor
  ou Ionic. Se a página da escola aparece dentro do quadro de outro site (um
  construtor de páginas, um LMS), esse site também precisa estar na lista. Com
  a lista vazia, os quadros abrem em qualquer lugar.
- **App de celular e links:** com a opção *abrir direto* ligada, o endereço do
  quadro pode ser aberto sozinho, com o token (`…/embed/live/ID/?layout=both&school=CHAVE&token=TOKEN`),
  numa WebView do app da escola. O token sai do endereço assim que é usado.
- **Diagnóstico:** a página da integração lê um token colado como a entrada
  leria e diz o que há de errado com ele, e lista as últimas entradas
  recusadas com o motivo e o site de onde vieram.

### Conclusão de vídeo

Para cada aluno conectado pela escola e cada vídeo (ou áudio) da biblioteca, o
portal guarda quanto foi assistido, até onde o aluno chegou e se concluiu. A
presença das lives continua separada: uma live não vira "vídeo concluído".

**A regra.** Um vídeo está concluído quando o aluno **assistiu de verdade a
90% da duração**. O limiar fica em um lugar só (`COMPLETE_PERCENT`, em
`apps/integrations/progress.py`).

- **O que conta é o que o aviso declara, no ritmo permitido.** Os trechos são
  guardados como uma união de intervalos: rever o mesmo minuto conta uma vez.
  O servidor não vê a reprodução. Um aviso que declara um trecho ainda não
  visto o credita, limitado ao ritmo (abaixo): arrastar a barra até o fim não
  soma o vídeo inteiro, mas um aviso pode declarar um trecho à frente do que foi
  visto, contando só o tempo que o ritmo permite.
- **O servidor não confia no navegador.** Enquanto toca, o player do quadro
  avisa o portal a cada 10 s (e ao pausar, pular, terminar ou sair da página)
  com a posição e o trecho tocado desde o aviso anterior. O que o portal
  credita acompanha o **próprio relógio**, em um **ritmo acumulado**: desde o
  primeiro aviso daquele aluno naquele vídeo, a soma creditada nunca passa de
  `tempo de relógio × 2 + 1,5 s` (reprodução em até 2×, com uma folga que é
  dada **uma vez**, não a cada aviso). Muitos avisos pequenos e apressados
  valem o mesmo que um só; o que passa do ritmo é cortado. Um relógio
  **adiantado** (outro processo do portal, ou uma data errada gravada no
  registro) segura o crédito por **no máximo 15 s de relógio** (`MAX_SPAN ÷
  MAX_RATE`), não por mais: o ponto de partida do ritmo nunca fica mais de 15
  s à frente do relógio, e a folga não se renova com o aviso seguinte. A hora
  de cada aviso é lida **depois** de obtida a trava do registro daquele aluno
  e vídeo, não antes: um aviso que esperou a vez não usa um relógio mais velho
  que o do aviso anterior, já gravado. Tempo parado não
  vira saldo: quem volta depois de uma hora tem direito a um aviso (30 s de
  vídeo), não a sessenta. Um aviso com mais de 30 s de vídeo, ou com posição
  fora da duração, é recusado inteiro. Na prática, um vídeo de 10 minutos não
  é concluído em menos de 4 min 29 s de relógio, faça o navegador o que fizer.
- **Só aluno identificado gera registro.** Um visitante sem sessão da escola
  assiste (se o vídeo é público), mas não fica registrado. As regras de
  acesso são as do quadro: vídeo privado só para os alunos do site, gravação
  de live só para as turmas dela.
- **A conclusão é gravada uma vez** (`completed_at`) e não é desfeita. O
  registro vive enquanto a pessoa existir: é apagado com ela (exclusão pela
  página da integração ou `DELETE students/<id>/`), mantendo ou não as
  mensagens. As entregas de webhook `video.completed` daquela pessoa, que
  trazem o id dela e o que assistiu, são apagadas junto e não podem mais ser
  reenviadas.

**Onde a escola vê:**

| | | Serve para |
| --- | --- | --- |
| Estúdio | *Quem assistiu*, na edição do vídeo (`/studio/videos/<id>/progress/`), com CSV. Abre para o dono do vídeo e para administradores, como as páginas da integração; quem só edita vídeos dos outros (editor, gestor) não vê a lista de alunos | o professor conferir |
| API | `GET /api/integrations/v1/videos/<id>/progress/` | o servidor da escola consultar; **fonte de verdade** |
| Webhook | `video.completed` | o servidor da escola ser avisado na hora; **fonte de verdade** |
| Eventos na página | `qqplay:progress`, `qqplay:completed` | atualizar a tela do aluno; **não é prova** |

> Um evento no navegador pode ser forjado pelo próprio aluno (basta um
> `dispatchEvent` no console). Use os eventos para marcar a aula na tela; para
> liberar certificado, nota ou a próxima aula, confie no webhook ou na API.

**Eventos no elemento (com o script).** No quadro de um vídeo com um aluno
conectado:

```js
const aula = document.querySelector("[data-qqplay-video]");
aula.addEventListener("qqplay:progress", (e) => {
  // e.detail = {video, position, seconds, duration, percent, completed}
});
aula.addEventListener("qqplay:completed", (e) => {
  // e.detail = {video, seconds, duration, percent, completed_at}
});
```

`qqplay:progress` chega quando o aluno é conectado (onde ele parou) e a cada
resposta do portal a um aviso do player: a cada 10 s enquanto toca e ao
pausar, pular ou terminar. `qqplay:completed` chega **uma vez por carregamento
do quadro**, quando a resposta do **servidor** diz que o vídeo está concluído;
para quem já tinha concluído antes, logo que é conectado.

Essas duas mensagens (e só elas) vão **só para a página que entregou o token
do aluno**: a origem de quem enviou o `postMessage` do token ou, quando o
token veio no endereço, a origem da página pai. Quando essa origem não é
conhecida (o token veio pelo LMS, ou o quadro não tem origem de pai), elas
vão para `*`, como as demais mensagens do quadro; `signed-in`, `status` e
`error` não mudam.

**Sem o script (iframe puro).** O quadro manda as mesmas mensagens à página
com `window.parent.postMessage`. A origem é a do portal (`event.origin ===
"https://SEU_PORTAL"`); confira-a, e confira que `event.source` é o seu
iframe:

```html
<iframe id="aula" src="https://SEU_PORTAL/embed/ID_DO_VIDEO/?layout=player&school=CHAVE"
        allow="autoplay; fullscreen; picture-in-picture" allowfullscreen></iframe>
<script>
  const PORTAL = "https://SEU_PORTAL";
  const quadro = document.getElementById("aula");
  window.addEventListener("message", (event) => {
    if (event.origin !== PORTAL || event.source !== quadro.contentWindow) return;
    const m = event.data || {};
    if (m.type === "qqplay:ready") {
      // o quadro está pronto: entregue o token do aluno (nunca no endereço)
      quadro.contentWindow.postMessage({ type: "qqplay:token", token: TOKEN_DO_ALUNO }, PORTAL);
    } else if (m.type === "qqplay:token-needed") {
      // a sessão acabou: peça um token novo ao seu servidor e mande de novo
    } else if (m.type === "qqplay:progress") {
      // {type, video, position, seconds, duration, percent, completed}
    } else if (m.type === "qqplay:completed") {
      // {type, video, seconds, duration, percent, completed_at}
    }
  });
</script>
```

| Mensagem (`event.data.type`) | Campos | Quando |
| --- | --- | --- |
| `qqplay:loaded` | `missing: true` se o conteúdo não existe | o quadro apareceu |
| `qqplay:ready` | | o quadro espera o token (`{type: "qqplay:token", token}`) |
| `qqplay:token-needed` | | a sessão acabou ou o token foi recusado: mande outro |
| `qqplay:signed-in` | `name` | o aluno foi conectado |
| `qqplay:status` | `status`: `scheduled`, `live`, `interrupted`, `ended` | só no quadro de live, quando o estado muda |
| `qqplay:error` | `message`, `code`: `token`, `origin`, `blocked`, `rate`, `network`, `refused` | a entrada falhou |
| `qqplay:progress` | `video` (id), `position` (s), `seconds` (assistidos), `duration` (s), `percent` (0 a 100), `completed` (booleano) | só no quadro de vídeo |
| `qqplay:completed` | `video`, `seconds`, `duration`, `percent`, `completed_at` (ISO 8601) | só no quadro de vídeo, uma vez |

O quadro de uma live é `https://SEU_PORTAL/embed/live/ID_DA_LIVE/?layout=both&school=CHAVE`
(`layout`: `both`, `player` ou `chat`); o de um vídeo, `…/embed/ID_DO_VIDEO/`
(`layout`: `both`, `player` ou `comments`). Os dois aceitam `theme=dark|light`
e `lang=pt-br|en`. O site da página precisa estar na lista de sites da
integração. O token também pode ir no endereço (`&token=TOKEN`, que o quadro
tira do endereço assim que usa), mas aí ele passa por históricos e logs: a
mensagem é o caminho recomendado.

**API.** `GET /api/integrations/v1/videos/<id>/progress/`, com o mesmo
`Authorization: Bearer <token com "scope": "api">` das outras rotas. Só devolve
alunos da integração que assina o token, e só de vídeos do dono dela.

| Parâmetro | |
| --- | --- |
| `ctx=<id da aula>` | só o que foi assistido naquela aula (o `ctx` que o token do aluno trouxe, ver abaixo). Sem `ctx`, só o que foi assistido fora de aula (treinamentos, visitas). Um `ctx` sem registros devolve lista vazia; um `ctx` mal formado devolve 400 com `field: "ctx"` |
| `student=<id do aluno na escola>` | só esse aluno (lista vazia se ele nunca tocou o vídeo) |
| `completed=1` ou `0` | só quem concluiu, ou só quem não concluiu |
| `page=2` | 200 por página, de quem mais assistiu para quem menos |

O mesmo vídeo pode estar em mais de uma aula da escola, e cada aula tem o seu
progresso e a sua conclusão. O token de **aula** (`scope` de pessoa, não de
API) traz a claim `ctx` (opcional, ver `docs/contrato-escola.md`, seção 6), e a
sessão que o quadro abre guarda essa aula: cada aviso do player é contado na
aula dele. Um token de treinamento, ou sem `ctx`, conta na aula vazia. Para
saber a conclusão de uma aula, a escola consulta com o `ctx` dessa aula. A mesma claim de pessoa traz `player` (opcional, objeto com as chaves `speed`, `stats`, `captions`, `quality`, `pip`, `fullscreen` e `seek`, cada uma `true` ou `false`, em aulas e treinamentos). A escola manda `false` no que quer tirar do player: o menu de velocidade e as teclas `<` e `>` (na live a velocidade nunca muda), o painel "estatísticas para nerds", as legendas (botão, item e a tecla `c`), o item de qualidade (a automática segue), o picture-in-picture e a tela cheia (botão, tecla `f`, duplo clique e duplo toque) e o avanço (`seek`): com `false`, a pessoa pode voltar e rever a aula, mas o player não o deixa avançar além do ponto mais distante que o servidor registrou para ela nesta aula. Esse ponto (`reached`, em `GET` e `POST` de `/embed/api/media/<id>/progress/`) é o fim do trecho mais distante registrado; o player o faz crescer com a reprodução contínua. O servidor não vê a reprodução, então o ponto não garante que cada trecho antes dele foi visto, só que o tempo creditado não andou mais rápido que 2× o relógio. Vale para a barra, as teclas, o console e o `fastSeek`. Na live não se aplica. Ausente, a opção fica liberada; outra chave ou valor não booleano recusa o token com 401. A escolha não vem do endereço da página: a troca de sessão a devolve em `player`, assim como `GET /embed/api/media/<id>/` e o estado da live (`/embed/api/live/<id>/state/`), sempre com as sete chaves. O smoke do avanço é `tools/e2e/player-seek.mjs`.

```bash
curl "https://SEU_PORTAL/api/integrations/v1/videos/ID_DO_VIDEO/progress/?student=123" \
  -H "Authorization: Bearer $QQPLAY_API_TOKEN"
```

```json
{
  "video": "k3x9w2aq71bz",
  "ctx": "",
  "duration": 600.0,
  "complete_at": 90,
  "total": 1,
  "page": 1,
  "progress": [
    {
      "student": "123",
      "name": "Ana Lima",
      "ctx": "",
      "seconds": 541.2,
      "duration": 600.0,
      "percent": 90.2,
      "position": 560.0,
      "completed": true,
      "completed_at": "2026-11-28T19:42:10.512345+00:00",
      "started_at": "2026-11-28T19:30:02.100000+00:00",
      "last_seen_at": "2026-11-28T19:42:10.512345+00:00"
    }
  ]
}
```

`seconds` é o tempo realmente assistido (trechos distintos), `position` é onde
o player estava no último aviso, `percent` é `seconds / duration`, e
`complete_at` é o percentual que conclui. `GET videos/` traz a duração de cada
vídeo (`duration`, em segundos).

**Webhook.** Quando a conclusão é gravada, o portal envia `video.completed`
para o endereço de *Avisos para o seu servidor* da integração pela qual o
aluno entrou, **uma única vez por aluno, vídeo e aula** (com `"ctx"` no corpo
quando a conclusão foi numa aula), com a assinatura, as novas
tentativas e o reenvio dos outros webhooks (seção *Webhooks*, mais abaixo):

```http
POST /seu/webhook
Content-Type: application/json
X-QQplay-Event: video.completed
X-QQplay-Delivery: 4812
X-QQplay-Signature: sha256=<HMAC-SHA256 do corpo com o segredo da integração>
```

```json
{
  "event": "video.completed",
  "sent_at": "2026-11-28T19:42:10.530000+00:00",
  "student": "123",
  "video": {
    "id": "k3x9w2aq71bz",
    "title": "Revisão para a prova",
    "duration": 600.0,
    "url": "https://SEU_PORTAL/view/k3x9w2aq71bz/"
  },
  "progress": {
    "seconds": 541.2,
    "duration": 600.0,
    "percent": 90.2,
    "position": 560.0,
    "completed": true,
    "completed_at": "2026-11-28T19:42:10.512345+00:00"
  },
  "delivery": "4812"
}
```

Use `delivery` (ou o par `student` + `video.id`) para não processar duas vezes
uma entrega repetida por nova tentativa.

Limites conhecidos: a gravação de uma live tocada **dentro do quadro da live**
não conta como vídeo (para contar, incorpore a gravação como vídeo, com
`data-qqplay-video`); o vídeo aberto na página do próprio portal, fora da
integração, também não; e um vídeo sem duração conhecida não é medido.

### Conector da Escola

A Escola (a plataforma de aprendizagem corporativa, o outro projeto) é a fonte da verdade: ela
cria, altera e apaga trilhas, cursos, lições, mídias e treinamentos, e avisa
o portal por avisos assinados. O contrato entre os dois está em
[`docs/contrato-escola.md`](docs/contrato-escola.md) (versão 1); aqui fica
o lado do portal. `GET /api/integrations/v1/` responde `"contract": [1]`.

**Avisos:** `POST /api/integrations/v1/school/events/` (`school_events.py`). Cada
aviso traz o estado completo de uma coisa, com uma `revision` que só cresce para
ela. O mesmo `event_id` é respondido como da primeira vez e não se aplica de
novo; uma `revision` que não passa da última aplicada responde
`{"applied": false, "reason": "stale"}` e não muda nada. A resposta de um
aviso é rápida: nada de conversão de vídeo acontece nela. Os recibos ficam
30 dias (tarefa `purge_school_receipts` no Celery beat); as revisões ficam.
Cada integração tem os seus avisos: um aviso por vez, com a linha da
integração travada na transação.

**Regras de organização (o portal decide; a Escola não sabe delas):**

- **Curso:** cada família de curso vira a playlist privada `course:<família>`
  (título "Curso: <título>"). Ela segue a versão *publicada* de maior número;
  sem versão publicada, a de maior número que não esteja arquivada. Versão
  arquivada nunca conta: se todas estão arquivadas, a playlist fica vazia e o
  curso sai das trilhas. Entram as lições de vídeo, áudio e
  PDF, na ordem de `position`. Cada lição aponta para a mídia da Escola
  (`media:<media_id>`); uma mídia que ainda não chegou fica de fora e entra
  sozinha depois que o envio termina, numa tarefa; se ela falhar, uma varredura a cada 10 minutos refaz até a playlist acompanhar a mídia. Lição de texto e prova não entram.
- **Trilha:** a playlist privada `path:<id>` (título "Trilha: <título>") tem as
  mídias dos cursos na ordem das etapas e, dentro de cada etapa, na ordem de
  `course_ids`, cada mídia uma vez. Trilha apagada: a playlist vai, as mídias
  ficam.
- **Mídia apagada na Escola** (`media.deleted`): a mídia sai do portal, e as
  playlists que a listavam são refeitas.
- **Treinamento online:** a live privada `event:<id>`, da turma `ev-<id>`
  (o id tem de caber em 57 caracteres, por causa do limite de 60 das turmas).
  A resposta traz `refs.live` com o `embed_url` do quadro
  (`/embed/live/<uid>/?school=<chave>`). Cancelado (por `event.cancelled` ou por
  `status: "cancelado"`, sem diferenciar maiúsculas), ou enviado como
  `modality: "presencial"` (deixou de ser online): apagado se nunca foi ao ar,
  encerrado se foi. Presencial sem live anterior não faz nada (responde 200).
  Situações fora do contrato (`agendado`, `realizado`, `cancelado`) são 400
  com `field`. Quando o treinamento volta a ser online depois de a live ter ido
  ao ar, ela ganha uma live nova; a antiga fica com a gravação, e o link dela
  passa a ter o nome `event:<id>#<uid>`.
- **Tudo é privado:** as playlists e as lives da Escola nunca aparecem no
  catálogo nem em listas de conteúdo não listado. Cada mídia que chega da
  Escola também é privada, e o `embed_url` dela leva `?school=<chave>` para
  abrir para as pessoas da integração depois do login.
- **Isolamento:** o conteúdo que uma escola criou é só dela, mesmo quando
  outra integração é do mesmo dono. Em todas as rotas (inclusive as antigas de
  lives e vídeos), no quadro, nos avisos de live e no progresso, a outra não
  lê, não lista, não altera e não exibe. Conteúdo criado no portal (sem link de
  escola) continua compartilhado pelas integrações do dono.
- **Estúdio:** o que a escola criou aparece como gerenciado pela escola. Não
  dá para torná-lo público nem trocar as turmas da live pelo estúdio nem pela
  API; a sincronização da escola também devolve o conteúdo ao privado.

### Escola sem servidor próprio

Quem vende por Hotmart, Kiwify, Memberkit, Cademí e parecidas não tem um
servidor para assinar tokens. Para essas escolas, a integração guarda uma
**lista de matrículas** (e-mail, nome, turmas, professor) e as pessoas dela
entram sozinhas. Tudo fica no painel *Sem servidor próprio?* da integração.

- **Código por e-mail:** a pessoa digita o e-mail no quadro, recebe um código
  de seis dígitos (vale 10 minutos) e entra. A sessão fica guardada naquele
  navegador por 30 dias, então o código é pedido uma vez, não a cada aula. A
  resposta a "enviar código" é a mesma para quem está e quem não está na
  lista. Exige o envio de e-mails configurado (`EMAIL_HOST` e companhia).
- **Na página da aula**, sem token:

  ```html
  <div data-qqplay-live="ID_DA_LIVE" data-layout="both" data-school="CHAVE"></div>
  <script src="https://SEU_PORTAL/embed/sdk.js" async></script>
  ```

- **Link da aula:** onde a plataforma só aceita um link, use
  `https://SEU_PORTAL/sala/CHAVE/ID_DA_LIVE/` (ou `…/sala/CHAVE/v/ID_DO_VIDEO/`):
  a live e o chat ocupam a página, com o mesmo login por código.
- **E-mail informado pela plataforma:** em plataformas que escrevem quem está
  logado no código da aula (`data-email="{{user.email}}"` e
  `data-name="{{user.full_name}}"` na Memberkit; `?email=` no endereço de um
  iframe), a opção *confiar no e-mail da página* dispensa o código para
  alunos matriculados. É uma escolha: a palavra da página não é prova, e
  quem souber o e-mail de um colega poderia escrever no lugar dele. Professores
  sempre passam pelo código.
- **Quem alimenta a lista:** o estúdio (um a um ou por planilha CSV), a API
  (`/api/integrations/v1/enrolments/`) e os **webhooks de compra** da
  plataforma de vendas. Encerrar o acesso de alguém derruba a sessão na hora.

**Webhooks de compra.** Cole o endereço mostrado no painel nas configurações
de webhook da plataforma. Uma compra aprovada matricula quem comprou; reembolso,
chargeback ou cancelamento encerra o acesso. `?classes=turma-a` no endereço
coloca os compradores daquele produto numa turma (um endereço por produto).
Formatos conferidos na documentação de cada plataforma:

| Plataforma | `?platform=` | Token conferido (opcional) |
| --- | --- | --- |
| Hotmart (Webhook 2.0) | `hotmart` | cabeçalho `X-HOTMART-HOTTOK` |
| Kiwify | `kiwify` | assinatura HMAC-SHA1 em `?signature=` |
| Eduzz (Developer Hub) | `eduzz` | cabeçalho `x-signature` (HMAC-SHA256) |
| Greenn | `greenn` | não documentado pela plataforma |
| Ticto (v2) | `ticto` | campo `token` no corpo |
| Memberkit | `memberkit` | assinatura Standard Webhooks |
| Cademí (v3) | `cademi` | cabeçalho `Cademi-Signature` |
| Monetizze | `monetizze` | campo `chave_unica` no corpo |

Sem `?platform=`, a plataforma é reconhecida pelo cabeçalho de assinatura
quando há um, e fora isso o e-mail e a situação são procurados onde essas
plataformas costumam colocá-los, o que cobre formatos parecidos de outras. O
painel mostra o que chegou e o que foi feito com cada aviso. Duas ressalvas:
na Kiwify, os nomes dos campos do comprador não aparecem na documentação
(vieram das entregas de teste; confira com o botão de teste dela); na Cademí,
o e-mail só vem quando o webhook está com `payload_detail` em `full`.

### WordPress

Para sites em WordPress há um plugin, sem nada para programar. Ele é baixado
da página da integração (painel *Em um site WordPress*), então é sempre o da
versão do seu portal.

1. No WordPress, *Plugins › Adicionar novo › Enviar plugin*, escolha o arquivo
   e ative.
2. Em *Configurações › QQplay*, preencha o **endereço do portal** e a
   **chave** e o **segredo** da integração. A página diz se conectou, avisa se
   o endereço do site falta na lista de sites da integração e lista as lives e
   os vídeos com o shortcode de cada um.
3. Cole o shortcode em uma página ou aula:

   ```
   [qqplay_live id="ID_DA_LIVE"]                    a live com o chat
   [qqplay_video id="ID_DO_VIDEO"]                  o vídeo com os comentários
   [qqplay_live id="ID_DA_LIVE" layout="player"]    só o player (ou "chat")
   [qqplay url="https://SEU_PORTAL/live/ID/"]       pelo endereço
   ```

   O endereço de uma live ou de um vídeo colado sozinho em uma linha faz o
   mesmo: a live vem com o chat, o vídeo só com o player. No editor, a prévia
   vem do oEmbed do portal.

O que o plugin decide por você:

- **Quem é a pessoa:** quem está logado no WordPress entra com o nome, o
  e-mail e a foto de lá (a do Gravatar ou de um plugin de avatar; sem foto,
  ficam as iniciais). Visitantes assistem ao que é público, sem escrever.
- **Turmas:** os cursos em que o aluno está matriculado no **LearnDash**, no
  **Tutor LMS** ou no **LifterLMS** (e os grupos e assinaturas deles) viram as
  turmas dele, pelo final do endereço do curso (`matematica-1`). A página de
  configurações lista as turmas para copiar nas turmas de uma live.
- **Quem modera:** os papéis marcados em *Quem modera* (administradores,
  editores e os professores dos plugins de curso, a princípio). Eles ficam em
  todas as turmas, então nunca são barrados em uma live do próprio site.
- **Cache:** o token não vai escrito na página: ela o pede quando abre, em um
  endereço que nenhum cache guarda. Um plugin de cache nunca entrega a
  identidade de uma pessoa a outra.
- **Segredo:** fica só no servidor. Para tirá-lo também do banco de dados,
  defina `QQPLAY_SECRET` (e, se quiser, `QQPLAY_PORTAL` e `QQPLAY_KEY`) no
  `wp-config.php`.

Os filtros `qqplay_user_classes`, `qqplay_user_is_teacher` e
`qqplay_token_claims` trocam essas regras pelas do seu site (turmas por nível
de assinatura, por exemplo).

O que foi testado e o que não: em um **WordPress 7.1 de verdade**, com
**Tutor LMS 4.2** e **LifterLMS 11** instalados, o plugin baixado do portal foi
instalado, configurado e usado por uma aluna, um aluno sem matrícula, um
editor e um visitante (veja o teste em [Testes](#testes)). O **LearnDash** é
pago e não foi testado: as funções dele que o plugin chama são as da
documentação pública. Plugins de cache também não foram testados; a proteção
é o token nunca estar na página. Outros plugins de curso (MasterStudy,
LearnPress, Sensei) ficam sem turmas até um filtro dizer quais são.

**oEmbed, sem o plugin.** O portal responde em `/oembed/?url=…` (JSON e XML)
com o player de qualquer vídeo ou live que o link sozinho abre, e as páginas
anunciam esse endereço, que é como serviços do tipo do Iframely descobrem o
player a partir do link (com eles não foi testado). O WordPress sem o plugin
não segue o anúncio: ele só incorpora sozinho os sites de uma lista própria.
O oEmbed não leva identidade, então o chat e os comentários ficam só para
leitura.

### Moodle, Canvas e outros LMS (LTI 1.3)

A escola que usa um LMS (Moodle, Canvas, Blackboard, Brightspace, Schoology,
Sakai, Open edX) abre o QQplay como uma **atividade do curso**, pelo padrão
LTI 1.3. O aluno clica na atividade e chega identificado pelo LMS: o nome, o
e-mail e a foto vêm de lá, quem ensina no curso modera o chat e o curso é a
turma. Não há token para assinar, script para colar nem lista de matrículas
para manter. Tudo fica no painel *Dentro do seu LMS* da integração.

1. **Cadastre o QQplay no LMS.**
   - *Do jeito rápido* (Moodle e os LMS com cadastro automático de
     ferramentas): copie o **endereço de cadastro** do painel e cole onde o
     LMS pede o endereço da ferramenta. No Moodle: *Administração do site ›
     Plugins › Módulos de atividade › Ferramenta externa › Gerenciar
     ferramentas*, campo *URL da ferramenta*, botão **Adicionar LTI
     Advantage**, e depois **Ativar** no cartão que aparece. O endereço vale
     por uma semana e cadastra o LMS naquela integração.
   - *À mão* (Canvas, Blackboard, Brightspace e os demais): informe ao LMS os
     endereços abaixo e escreva no painel o que ele devolver (ID da
     plataforma ou *issuer*, *Client ID*, *Deployment ID*, endereço de
     autenticação e endereço das chaves públicas).

     | No LMS | Endereço |
     | --- | --- |
     | URL da ferramenta, de redirecionamento e de seleção de conteúdo | `https://SEU_PORTAL/lti/launch/` |
     | URL de início de login (OIDC) | `https://SEU_PORTAL/lti/login/` |
     | Chaves públicas (JWKS) | `https://SEU_PORTAL/lti/jwks/` |

2. **No curso**, o professor adiciona a ferramenta como atividade e, em
   *Selecionar conteúdo*, escolhe a live ou o vídeo numa lista do que é do
   dono da integração (Deep Linking); o título da atividade vem preenchido.
   Onde o LMS não tem esse passo, o endereço da ferramenta pode terminar em
   `?live=ID` ou `?video=ID`, ou a atividade pode levar os parâmetros
   personalizados `qqplay_live=ID`, `qqplay_video=ID` e `qqplay_layout=player`.

Como as regras da integração valem aqui:

- **Turmas:** o curso é a turma, pelo nome curto dele (`MAT1`) e pelo id. Uma
  live privada com turmas abre só nos cursos com aquele nome curto; sem
  turmas, abre em qualquer curso daquele LMS.
- **Professores:** modera quem tem, **naquele curso**, o papel de professor,
  monitor, criador de conteúdo ou administrador, e os administradores do LMS.
  Ser professor de outro curso da mesma escola não conta. Só eles escolhem o
  conteúdo de uma atividade.
- **Idioma:** o quadro segue o idioma da pessoa no LMS.
- **Pessoas:** quem entra pelo LMS aparece na lista de pessoas da integração
  como os demais, e pode ser bloqueado ou ter os dados excluídos.
- **Segurança:** cada abertura é conferida: assinatura RS256 com as chaves
  públicas do LMS, emissor, ferramenta (*Client ID*), implantação, validade e
  uso único. O estado do login vai assinado no próprio pedido, sem depender de
  cookies de terceiros. A chave da ferramenta é criada no primeiro uso.

O que foi testado e o que não: contra um **Moodle 5.0 de verdade**, o cadastro
automático, a seleção de conteúdo e a abertura de uma live e de um vídeo, como
professor e como aluna, com chat e comentário enviados. Os outros LMS seguem o
mesmo padrão, mas não foram testados aqui. Notas (LTI AGS) e lista de alunos
(LTI NRPS) não são usadas: a presença de cada live está no estúdio e na API.

<details>
<summary><b>API para o servidor da escola</b></summary>

<br>

O servidor da escola assina um token como o dos alunos, com `"scope": "api"`
no lugar da pessoa e validade de no máximo uma hora, e o envia em
`Authorization: Bearer …`. A API age em nome do dono da integração, sobre as
lives e os vídeos dele e sobre os alunos daquela integração.

| | Endereço (`/api/integrations/v1/…`) | |
| --- | --- | --- |
| `GET` | *(a raiz)* | a própria integração: nome, chave e sites listados (é o que o plugin de WordPress usa para dizer "conectado") |
| `GET` | `lives/` | as lives, da mais nova; `?status=live` filtra |
| `POST` | `lives/` | agenda uma live: `title`, `description`, `scheduled_for` (ISO 8601 com fuso), `visibility` (privada por padrão), `classes`, `chat`, `record`; a resposta traz o servidor e a chave para o OBS |
| `GET` `PATCH` `DELETE` | `lives/<id>/` | lê, altera ou exclui (não no ar) |
| `POST` | `lives/<id>/end/` | encerra |
| `GET` | `lives/<id>/attendance/` | presença dos alunos da escola: id, nome, minutos, mensagens |
| `GET` | `videos/` | os vídeos prontos do dono, cada um com a duração (`duration`, em segundos) |
| `GET` | `videos/<id>/progress/` | quem assistiu ao vídeo, quanto e quem concluiu, por aula: `student`, `ctx`, `seconds`, `duration`, `percent`, `position`, `completed`, `completed_at`; `?ctx=<aula>`, `?student=<id>`, `?completed=1`, `?page=` ([Conclusão de vídeo](#conclusão-de-vídeo)) |
| `POST` | `students/<id>/block/`, `…/unblock/` | bloqueia ou libera um aluno |
| `DELETE` | `students/<id>/` | exclui os dados do aluno; `?keep_messages=1` mantém as mensagens anônimas |
| `GET` `POST` | `enrolments/` | a lista de matrículas: `?q=` busca; `POST` de um `{email, name, classes, teacher, id, active}` ou de `{"enrolments": [...]}` (até 1000) adiciona ou atualiza |
| `GET` `DELETE` | `enrolments/<e-mail>/` | lê ou tira da lista (a sessão da pessoa termina) |

```bash
curl -X POST https://SEU_PORTAL/api/integrations/v1/lives/ \
  -H "Authorization: Bearer $QQPLAY_API_TOKEN" -H "Content-Type: application/json" \
  -d '{"title": "Revisão", "scheduled_for": "2026-11-20T19:00:00-03:00", "classes": ["3A"]}'
```

**O que mudou nesta versão para quem já usa esta API** (as rotas e os formatos de
sucesso são os mesmos):

- **Corpo inválido vira 400.** Antes, um corpo que não era JSON (ou não era um
  objeto) era tratado como `{}`, e um `PATCH` com corpo quebrado respondia 200 sem
  mudar nada. Agora responde `400` com `{"detail": "…", "code": "bad_json"}`. Texto
  com o caractere NUL, ou um surrogate solto, também é recusado com `400` e
  `field: "body"`.
- **Conteúdo de outra escola é invisível.** Se o mesmo dono tem duas integrações e
  uma delas criou a live ou o vídeo pela API de conteúdo (a escola sincronizando
  seus cursos), a outra integração não vê esse item: ele some de `lives/` e
  `videos/`, e `lives/<id>/`, `videos/<id>/progress/` e os demais acessos por
  id respondem `404`. Conteúdo criado no portal, sem vínculo com escola,
  continua compartilhado pelas integrações do dono, como antes.
- **Live da escola não muda pelo caminho antigo.** `PATCH lives/<id>/` com
  `visibility` diferente de `private`, ou com `classes` diferentes das que a
  escola enviou, responde `400` com `field`: as turmas e a visibilidade são da escola.
- **Texto impossível de guardar na URL ou na query.** Caractere NUL (ou sequência que
  não é UTF-8 válido) no caminho responde `404`; num parâmetro de query, `400` com o
  nome do parâmetro. Ver a seção de erros da API de conteúdo, abaixo.

</details>

<details>
<summary><b>API de conteúdo: vídeos, playlists e lives da escola</b></summary>

<br>

A escola é a fonte da verdade. Ela manda o estado desejado sob os **seus**
ids (`external_id`: até 200 caracteres, sem espaços), e o QQplay cria, atualiza
ou apaga o que for preciso. Repetir o mesmo pedido não muda nada, então a
escola pode reenviar depois de uma falha. Usa o mesmo token de `"scope": "api"`
da seção acima e age em nome do dono da integração. Tudo o que é criado aqui
é privado.

Mídia de lição tem `external_id` no formato do contrato: `media:<id da mídia na Escola>`. É esse prefixo que a lição do curso usa para apontar a mídia (`media_id`): a reconstrução das playlists de curso e de trilha só associa mídias com o prefixo `media:`. Uma mídia com outro `external_id` fica no portal, mas não entra em playlist da Escola.

| | Endereço (`/api/integrations/v1/…`) | |
| --- | --- | --- |
| `POST` | `media/uploads/` | começa o envio de um arquivo: `external_id`, `kind` (`video`, `audio` ou `document`, que é PDF), `title`, `description`, `filename`, `total_size` (até 4 GB), `chunk_size` (de 1 a 32 MB, padrão 5 MB). Responde `upload_id` |
| `GET` | `media/uploads/<upload_id>/` | onde o envio chegou (`received`, `next_index`), para retomar; `refused` traz o motivo, se o envio foi recusado |
| `PUT` | `media/uploads/<upload_id>/chunk/?index=N` | uma parte, em ordem, no corpo binário. Parte fora de ordem: 409 com `expected_index`. Cada parte tem `chunk_size` bytes, exceto a última |
| `POST` | `media/uploads/<upload_id>/complete/` | transforma os bytes em mídia (201) e começa o processamento |
| `DELETE` | `media/uploads/<upload_id>/` | cancela o envio e apaga os bytes |
| `GET` | `media/by-ref/<external_id>/` | a mídia daquele id |
| `GET` `PATCH` `DELETE` | `media/<uid>/` | lê; muda `title` e `description`; ou apaga, junto com as notícias de conclusão daquele vídeo |
| `PUT` `DELETE` | `media/<uid>/subtitles/<idioma>/` | legenda em WebVTT ou SubRip, até 1 MB, que substitui a anterior. `pt-BR` vira `pt-br` |
| `PUT` | `playlists/by-ref/<external_id>/` | `title`, `description`, `items` (uids de mídia, em ordem). A playlist fica com exatamente esses itens: 201 na criação, 200 na atualização |
| `GET` `DELETE` | `playlists/by-ref/<external_id>/` | lê ou apaga a playlist. As mídias ficam |
| `GET` | `playlists/` | as playlists da integração, 200 por página (`?page=`) |
| `PUT` | `lives/by-ref/<external_id>/` | `title`, `description`, `scheduled_for`, `classes`, `chat`, `record`. Sempre privada: `visibility`, se vier, tem de ser `private` (outro valor dá 400), e a gravação também é privada. Campo omitido volta ao padrão. Responde a live com o servidor e a chave do OBS: 201 na criação, 200 na atualização |
| `GET` `DELETE` | `lives/by-ref/<external_id>/` | lê ou apaga. Apagar uma live no ar dá 409 |

As rotas novas respondem erros como `{"code": "…", "message": "…", "field": "…"}`, com `field` quando for
validação. As rotas antigas de `api.py` (lives e vídeos) respondem `{"detail": "…", "code": "…"}`, com `field` quando houver. Os códigos são `invalid` (400), `bad_json` (400, o corpo não é um

Nas rotas antigas de `api.py`, todo texto da URL e da query é checado antes de qualquer consulta ao banco. Caractere NUL (que o PostgreSQL recusa) ou sequência que não é UTF-8 válido: o identificador no caminho (`uid` de live ou de vídeo, `email` de matrícula, `external_id` de aluno) responde 404 com `code: "not_found"`; o valor de um parâmetro de query (`page`, `status`, `student`, `completed`, `q`, `keep_messages`) responde 400 com `code: "invalid"` e `field` com o nome do parâmetro. Corpo JSON segue a regra da seção de erros acima (`field: "body"`).
objeto JSON), `incomplete` (400), `refused` (400, o envio foi recusado), `completed`
(400), `out_of_order` (409), `exists` (409, com a mídia que já existe), `on_air`
(409), `invalid_items` e `duplicate_items` (400, com as listas), `too_large` (413),
`not_found` (404) e `server_error` (500, sem detalhes). Texto com o caractere NUL
é recusado com 400.

A mídia tem `id`, `external_id`, `kind`, `title`, `description`, `state`
(`pending`, `processing`, `ready` ou `failed`), `failure_reason`, `duration`,
`visibility`, `created_at` e `embed_url`.

```json
{"media": {"id": "k2x9m4q7", "external_id": "media:m-1f3", "kind": "video",
           "title": "Aula 1", "state": "pending", "visibility": "private",
           "duration": 0.0, "embed_url": "https://SEU_PORTAL/embed/k2x9m4q7/"}}
```

```bash
# 1. começa o envio
curl -X POST https://SEU_PORTAL/api/integrations/v1/media/uploads/ \
  -H "Authorization: Bearer $QQPLAY_API_TOKEN" -H "Content-Type: application/json" \
  -d '{"external_id": "media:m-1f3", "kind": "video", "title": "Aula 1", "filename": "aula1.mp4", "total_size": 10485760}'
# 201 {"upload_id": "3f1c…", "chunk_size": 5242880, "next_index": 0}

# 2. envia cada parte, em ordem
curl -X PUT "https://SEU_PORTAL/api/integrations/v1/media/uploads/3f1c…/chunk/?index=0" \
  -H "Authorization: Bearer $QQPLAY_API_TOKEN" -H "Content-Type: application/octet-stream" \
  --data-binary @parte0.bin
# 200 {"next_index": 1}

# 3. conclui o envio
curl -X POST https://SEU_PORTAL/api/integrations/v1/media/uploads/3f1c…/complete/ \
  -H "Authorization: Bearer $QQPLAY_API_TOKEN"
# 201 {"media": {"id": "k2x9m4q7", "state": "pending", …}}

# 4. monta o curso com os itens na ordem
curl -X PUT https://SEU_PORTAL/api/integrations/v1/playlists/by-ref/curso-3/ \
  -H "Authorization: Bearer $QQPLAY_API_TOKEN" -H "Content-Type: application/json" \
  -d '{"title": "Curso 3", "items": ["k2x9m4q7", "p7qa2x9b"]}'
```

- Um `external_id` que já tem mídia recusa um novo envio (409 `exists`), a menos
  que a mídia esteja `failed`. Nesse caso o novo envio **substitui** o arquivo:
  a mídia mantém o mesmo `id` e continua nas playlists.
- Um PDF (`kind: "document"`) precisa terminar em `.pdf` e começar por `%PDF-`; caso
  contrário o envio é recusado (400, com `refused` no `GET`) e não pode ser concluído.
  Um arquivo `.pdf` enviado como vídeo ou áudio também é recusado. O PDF fica pronto sem HLS.
- Apagar uma mídia a tira das playlists. A escola reenvia a playlist, que é a
  fonte da verdade.
- Uma integração só enxerga o que ela mesma criou. As rotas por `<uid>` (mídia,
  legendas e itens de playlist) respondem 404 para uma mídia de outra integração,
  mesmo do mesmo dono. As rotas por `external_id` só alcançam os objetos da
  própria integração.
- Um envio que não termina é apagado em 24 horas.
- Mídia que fica `pending` sem começar a ser processada (a fila aceitou o pedido e perdeu a mensagem) é enfileirada de novo depois de 30 minutos parada; se ainda não começou 30 minutos depois, vira `failed` com o motivo. A varredura roda a cada 10 minutos.

</details>

<details>
<summary><b>Webhooks</b></summary>

<br>

Com um endereço `https` em *Avisos para o seu servidor*, o portal envia um
`POST` em JSON quando uma live começa (`live.started`), termina (`live.ended`)
e quando a gravação fica pronta (`recording.ready`), uma vez por live e evento.
O corpo traz a live (id, título, estado, turmas, horários, endereço e a
gravação). Quando um aluno conclui um vídeo, o portal envia `video.completed`,
uma vez por aluno e vídeo, com o id do aluno na escola, o vídeo, os segundos
assistidos, o percentual e o instante (o corpo está em
[Conclusão de vídeo](#conclusão-de-vídeo)). Todos os eventos vão para o mesmo
endereço: não há escolha de eventos por integração. Os cabeçalhos `X-QQplay-Event` e `X-QQplay-Delivery` dizem o que é,
e `X-QQplay-Signature: sha256=…` é o HMAC-SHA256 do corpo com o segredo da
integração:

```python
expected = "sha256=" + hmac.new(SECRET.encode(), request.body, hashlib.sha256).hexdigest()
hmac.compare_digest(expected, request.headers["X-QQplay-Signature"])
```

Uma resposta fora de 2xx é tentada de novo depois de 30 s, 2 min, 10 min e
30 min, e uma entrega que falhou pode ser reenviada pela página (*Enviar de
novo*). Durante a carência de uma troca de segredo, o cabeçalho
`X-QQplay-Signature-Previous` traz a assinatura com o segredo antigo, para o
servidor que ainda não trocou. O botão *Enviar um teste* manda um evento
`test`, e a página mostra as últimas entregas com o código de resposta. Os avisos só vão para endereços
públicos, nunca para a rede interna do servidor.

</details>

<details>
<summary><b>Como funciona por dentro</b> (<code>apps/integrations/</code>)</summary>

<br>

- O token nunca passa pelo endereço da página: o script o entrega ao quadro
  com `postMessage`, e o quadro o troca por uma sessão própria
  (`/embed/api/session/`, válida por 12 h) que vai num cabeçalho em cada
  pedido. Não depende de cookies de terceiros, que Safari e Firefox bloqueiam
  em quadros de outros sites.
- Cada aluno ganha uma conta própria, ligada ao par integração + id na escola,
  sem senha e com um e-mail que não existe. Contas nunca são ligadas pelo
  e-mail do token, então um site não consegue falar em nome de uma conta do
  portal.
- Uma abertura por LTI (`lti.py`, `lti_views.py`) termina na mesma sessão do
  quadro que um token do site: o LMS envia um `id_token` assinado, o portal o
  confere e a página já nasce com a sessão, sem `postMessage` nem script da
  escola. Por isso bloqueio, exclusão, turmas e presença funcionam igual.
- Só páginas dos sites listados na integração conectam alunos. Desligar a
  integração, bloquear o aluno ou trocar o segredo sem carência encerra na hora
  as sessões abertas.
- Uma live **privada** do dono da integração aparece no site da escola para os
  alunos conectados, e em nenhum outro lugar. Públicas e não listadas aparecem
  para todos (o chat, sem login, fica só para leitura).
- A foto do aluno é baixada em segundo plano só de endereços públicos (nada da
  rede interna do servidor) e passa pelo mesmo tratamento de uma foto enviada.
- Uma turma inteira entra no mesmo minuto, muitas vezes pelo mesmo endereço de
  rede, então entradas válidas nunca contam contra um endereço: o limite é por
  pessoa (20 por minuto) e por entradas **recusadas** de um endereço (40 por
  minuto). Atrás de um proxy, `TRUSTED_PROXY_COUNT` diz quantos há na frente
  (1 com o Caddy, 2 com Traefik + Caddy; os arquivos de compose já definem),
  para o endereço do visitante ser lido de `X-Forwarded-For`.
- A sessão de um aluno só fala no conteúdo do dono da integração: nas lives e
  vídeos de outros criadores ela é um visitante, que só lê o que é público.
- O que cada aluno assistiu de um vídeo (`progress.py`, modelo
  `VideoProgress`) segue o desenho da presença das lives, com uma diferença:
  o player avisa por `POST /embed/api/media/<id>/progress/`
  (`{"position", "from", "to"}`, com a sessão do quadro) e cada aviso é
  gravado na hora, dentro de uma transação que trava o registro daquele aluno
  e vídeo (`select_for_update`), para dois avisos simultâneos não perderem
  trecho nem concluírem duas vezes. O crédito segue o relógio do servidor em
  ritmo acumulado (o campo `paced_until` guarda até que instante o que já foi
  creditado está "pago": o que cada aviso **acrescenta** o adianta em
  `acréscimo ÷ 2`, e um trecho novo vale `(agora − paced_until) × 2 + 1,5 s`;
  `paced_until` nunca passa de `agora + 15 s` (`MAX_SPAN ÷ MAX_RATE`), e a hora
  de cada aviso é lida depois da trava do registro, dentro da transação; um
  aviso repetido, reenviado porque a resposta se perdeu, não acrescenta nada e
  não custa nada); os avisos são limitados a 90 por minuto por pessoa
  e o corpo a 2 KB. A resposta da entrada do quadro traz `user.id`, uma chave
  derivada (não é o id do aluno na escola nem o número interno) que o player
  usa para saber se quem entrou é a mesma pessoa: se outra pessoa entra no
  mesmo quadro, mesmo com o mesmo nome, o que a anterior assistiu é
  descartado, nunca enviado com a sessão nova.
  `static/js/embed-progress.js` é o lado do player; ele só é carregado em
  quadros com `school=`, então o player fora de integração não muda. Trechos
  que não puderam ser enviados (queda de rede, `429`, erro do servidor)
  ficam em uma fila e saem um a um, cada um quando o relógio do portal já o
  aceita inteiro (duração do trecho ÷ 2 depois do anterior, respeitando
  `Retry-After`); a 1× a fila se esvazia sozinha, a 2× só quando o vídeo para
  ou desacelera. `node tools/e2e/progress-player.mjs` testa esse lado sem
  navegador, com relógio e rede simulados.
- A API do quadro (`/embed/api/…`) responde a qualquer origem (CORS): ela só
  aceita a sessão no cabeçalho `Authorization`, nunca cookies, então a página
  ou o app da própria escola pode usá-la direto.
- Dentro de um iframe em sandbox sem origem própria (`sandbox` sem
  `allow-same-origin`), o navegador não deixa entregar o token com segurança:
  o script avisa e pede que o código vá na própria página.
- O estado do chat de cada live (mensagens, reações, perguntas, mensagem
  fixada) é montado uma vez por mudança e guardado no cache, compartilhado por
  todos os alunos; uma página que já está em dia recebe só “nada mudou”, sem
  consultas ao chat. No `docker-compose.prod.yml`, o serviço `events` avisa as
  páginas na hora em que algo muda (Server-Sent Events), e elas passam a
  consultar o estado só a cada 20 s no resto do tempo. Sem ele (no
  `runserver`, por exemplo), as páginas seguem consultando a cada poucos
  segundos.

</details>

## Desenvolvimento

### Testes

```bash
python manage.py test apps
```

Os testes do pipeline só rodam onde o ffmpeg está instalado.

<details>
<summary><b>Teste de ponta a ponta no navegador</b> · 45 verificações</summary>

<br>

`tools/e2e/smoke.mjs` conduz um navegador de verdade pelo produto: cadastro,
upload de um vídeo em partes com uma delas derrubada de propósito, espera da
codificação, reprodução do HLS e troca de qualidade, comentário e resposta,
criação e reprodução de uma playlist, edição de detalhes, capítulos e miniatura,
inclusão e edição de legendas, estúdio, busca, temas, troca do idioma da
interface, upload e exclusão de uma imagem (com a confirmação cancelada e depois
aceita na janela do próprio portal), embed, layouts de celular e um gestor
mudando um papel. O teste falha diante de qualquer erro de JavaScript ou janela
de confirmação do navegador. Os seletores seguem o idioma padrão da interface, o
português do Brasil.

```bash
npm i -D playwright && npx playwright install chromium   # só uma vez
python manage.py seed_demo && python manage.py runserver &
BASE_URL=http://127.0.0.1:8000 \
E2E_MANAGER_EMAIL=kai@example.com E2E_MANAGER_PASSWORD=demo-pass-123 \
node tools/e2e/smoke.mjs
```

</details>

<details>
<summary><b>Teste de ponta a ponta das lives</b> · 35 verificações</summary>

<br>

`tools/e2e/live.mjs` testa as lives contra o servidor de ingestão de verdade,
com o ffmpeg no papel do OBS: a live é criada com o horário escolhido no
calendário do portal, a página espera com a contagem regressiva e passa sozinha
para a transmissão, espectadores e apresentador conversam no chat, uma mensagem
é ocultada, o codificador cai e volta, a live é encerrada e a gravação vira um
vídeo que o mesmo embed passa a exibir. Depois, uma segunda live vai ao ar
transmitida pelo próprio navegador, com a câmera e o microfone falsos do
Chromium. Ele precisa do servidor de ingestão rodando (veja [Lives](#lives)) e
do ffmpeg.

```bash
BASE_URL=http://127.0.0.1:8000 \
E2E_HOST_EMAIL=studio@example.com E2E_VIEWER_EMAIL=ana@example.com \
E2E_PASSWORD=demo-pass-123 node tools/e2e/live.mjs
```

</details>

<details>
<summary><b>Teste de ponta a ponta da transmissão pela Escola</b> · 6 etapas</summary>

<br>

`tools/e2e/transmit.mjs` faz o papel da Escola: abre o quadro de transmissão
numa página de outra origem, entrega um token com o direito de transmitir e
verifica no servidor que a live foi ao ar, depois a encerra pelo quadro com
confirmação e confere que ela encerrou. Antes, um token sem o direito é recusado
no início. Usa o servidor de ingestão de verdade (veja [Lives](#lives)), o
ffmpeg e a câmera falsa do Chromium. Precisa de uma integração cuja origem seja
`E2E_PARENT_ORIGIN` (padrão `http://127.0.0.1:8955`) e de uma live da turma
`E2E_LIVE_CLASS`, criadas à mão no portal (o endereço, a chave e o segredo da
integração aparecem na página da integração no portal). A live precisa estar agendada.

```bash
BASE_URL=http://127.0.0.1:8000 E2E_SCHOOL_KEY=<chave> E2E_SCHOOL_SECRET=<segredo> \
E2E_LIVE_UID=<uid da live> E2E_LIVE_CLASS=ev-smoke node tools/e2e/transmit.mjs
```

</details>

<details>
<summary><b>Teste de ponta a ponta da integração</b> · 41 verificações, 49 com os e-mails, 55 com o LMS</summary>

<br>

`tools/e2e/integration.mjs` sobe um site de escola de mentira, em outra origem,
que conecta os alunos com o segredo da integração. A integração é criada no
estúdio, o servidor da escola agenda pela API uma live privada para uma turma,
uma aluna e um professor conversam no chat (selo Streaming, pergunta
respondida, mensagem fixada, modo lento, aluna silenciada e liberada), uma
aluna de outra turma fica de fora, uma aula desenhada depois do carregamento
(site de página única) é encontrada pelo script, um endereço fora da lista de
sites recebe a explicação, os dois comentam um vídeo da biblioteca e o
professor oculta um comentário; a aluna pula para o fim de um vídeo (o que não
conclui nada) e depois assiste a ele inteiro: a página da aula recebe
`qqplay:progress` e `qqplay:completed`, o servidor da escola lê a conclusão
pela API e o criador a vê no estúdio; no fim, o servidor da escola lê a
presença, bloqueia a aluna e exclui os dados dela. Com `E2E_LIVE_HOOK_SECRET` (o
`LIVE_HOOK_SECRET` do portal), a live entra no ar pela chamada do servidor de
ingestão, sem precisar do OBS. Com `E2E_MAIL_DIR` apontando para a pasta onde
o portal grava os e-mails (em desenvolvimento:
`EMAIL_BACKEND=django.core.mail.backends.filebased.EmailBackend EMAIL_FILE_PATH=pasta`),
o teste cobre também a escola sem servidor: uma aluna matriculada abre o link
da aula, entra com o código do e-mail, continua conectada depois de recarregar
e perde o acesso quando a plataforma de vendas avisa um reembolso. Com
`E2E_LTI=1` (e o portal iniciado com `LTI_ALLOW_LOCAL_PLATFORMS=1`, uma opção
só de desenvolvimento que deixa o portal falar com um LMS na própria
máquina), o mesmo servidor faz o papel de um LMS com o seu par de chaves: uma
aluna e um professor abrem a atividade pela página do curso, uma aluna de
outro curso fica de fora e o professor escolhe a live na seleção de conteúdo,
cuja resposta o LMS confere com as chaves públicas do portal.

```bash
BASE_URL=http://127.0.0.1:8000 E2E_HOST_EMAIL=studio@example.com \
E2E_PASSWORD=demo-pass-123 E2E_LIVE_HOOK_SECRET=… node tools/e2e/integration.mjs
```

Contra a stack de produção rodando na própria máquina (`PORTAL_DOMAIN=localhost`,
com o certificado local do Caddy), acrescente `BASE_URL=https://localhost
E2E_INSECURE_TLS=1 NODE_TLS_REJECT_UNAUTHORIZED=0`: assim o teste passa também
pelo Caddy, pelo serviço `events` e pelo PostgreSQL.

</details>

<details>
<summary><b>Teste de ponta a ponta do plugin de WordPress</b> · 28 verificações</summary>

<br>

`tools/e2e/wordpress.mjs` roda contra um WordPress de verdade com o plugin
ativo. Ele cria a integração no estúdio e as lives pela API, preenche as
configurações do plugin, cria as próprias páginas e confere: a conexão e os
shortcodes na página de configurações, a prévia do editor vinda do oEmbed, o
token de cada pessoa (nome, turmas, validade, sem cache e fora da página),
uma aluna matriculada conversando na live privada do curso e comentando um
vídeo, um aluno sem matrícula barrado, um editor moderando, um visitante que
não vê a live privada (e o site consultado uma única vez) e os endereços
colados virando a live e o player. No fim, apaga o que criou.

O cabeçalho do arquivo traz os comandos para subir um WordPress de teste em
Docker; `tools/e2e/wordpress-seed.php` (com `wp eval-file`) cria as pessoas e
os cursos. O WordPress só busca o oEmbed em endereços nas portas 80, 443 ou
8080, por isso o portal roda na 8080 neste teste (pare o servidor de ingestão
das lives, que usa essa porta em desenvolvimento; o teste não transmite nada).

```bash
python manage.py runserver 127.0.0.1:8080 &
BASE_URL=http://127.0.0.1:8080 WP_URL=http://127.0.0.1 \
E2E_WP_ADMIN=admin E2E_WP_ADMIN_PASSWORD=… node tools/e2e/wordpress.mjs
```

</details>

### Idiomas

A interface abre em português do Brasil por padrão e também está disponível em
inglês. Todo visitante recebe o `LANGUAGE_CODE` (`pt-br`, a menos que o ambiente
defina outro); o seletor no rodapé e no menu da conta grava outra escolha no
cookie de idioma do Django. O cabeçalho `Accept-Language` do navegador é
ignorado de propósito, para que a interface nunca mude de idioma sem a pessoa
pedir.

<details>
<summary><b>Traduzindo textos novos</b></summary>

<br>

Templates, código Python e os três scripts são todos traduzíveis: os scripts
leem os textos do catálogo JavaScript do Django (`/jsi18n/`). Números e datas
também seguem o idioma ("9,4 mil", "20 de out. de 2026"); os formatos compactos
de data ficam em `config/formats/`. Onde o próprio catálogo em português do
django-allauth deixa algo em inglês, `apps/users/translations.py` registra a
mensagem para que o catálogo do projeto possa corrigi-la. Os arquivos `.mo`
compilados ficam no repositório, então rodar o portal não exige nada a mais.

Depois de mudar ou acrescentar textos, gere os catálogos de novo (isso exige o
GNU gettext, por exemplo `apt install gettext`), traduza as entradas novas em
`locale/pt_BR/LC_MESSAGES/*.po` e compile:

```bash
python manage.py makemessages -l pt_BR --ignore=.venv --ignore="static/vendor/*"
python manage.py makemessages -d djangojs -l pt_BR --ignore=.venv --ignore="static/vendor/*"
python manage.py compilemessages -l pt_BR --ignore=.venv
```

O plugin de WordPress tem o próprio catálogo, em `wordpress/qqplay/languages/`:

```bash
cd wordpress/qqplay
xgettext --language=PHP --from-code=UTF-8 --no-location --add-comments=translators: \
  --keyword=__ --keyword=_e --keyword=esc_html__ --keyword=esc_html_e --keyword=esc_attr__ \
  -o languages/qqplay.pot qqplay.php includes/*.php
msgmerge --update languages/qqplay-pt_BR.po languages/qqplay.pot
msgfmt -o languages/qqplay-pt_BR.mo languages/qqplay-pt_BR.po
```

</details>

### Kit da marca

```bash
uv pip install -r requirements-dev.txt     # fonttools, brotli, cairosvg…
python tools/build_logo.py                 # ou: brand | fonts | icons
python tools/build_avatars.py              # os personagens do perfil
```

Os personagens são desenhados em código (formas simples sobre os gradientes da
marca) e gravados em `static/avatars/<chave>.svg`. A chave é o que fica salvo na
conta de quem o escolheu: um personagem pode ser redesenhado, mas não renomeado
nem removido.

### Ambiente

Veja o [`.env.example`](.env.example). Nada é obrigatório para desenvolvimento
local; em produção são necessários, no mínimo, `SECRET_KEY`, `ALLOWED_HOSTS` e um
banco de dados. O `deploy/configure.sh` escreve um `.env` de produção completo a
partir do domínio.

### Estrutura

<details>
<summary><b>Onde fica cada coisa</b></summary>

<br>

```
config/
  settings/base.py      tudo lido do ambiente
  settings/dev.py       padrões locais permissivos
  settings/prod.py      falha de forma explícita se faltar um segredo
  formats/              formatos de data por idioma (en, pt_BR)
  urls.py               admin, contas, API, páginas públicas, favicon, robots
  context.py            valores de que todo template precisa
  celery.py             descoberta de tarefas
apps/
  core/                 páginas: biblioteca, vídeo, busca, canal, estúdio,
                        edição, playlists, legendas, gerenciar; template tags;
                        health
  rbac/                 escada de papéis e o único lugar que a interpreta
  users/                modelo de conta, imagem do perfil (avatars.py), admin,
                        API de sessão
  media/                modelos, regras de acesso, API REST, pipeline ffmpeg,
                        tarefas, entrega com byte ranges, gerador da demo
  uploader/             sessões de upload em partes retomáveis e sua limpeza
  live/                 lives: chamadas do servidor de ingestão, estado, chat,
                        sala de controle, transmissão pelo navegador (relay.py)
                        e a gravação publicada como vídeo
  integrations/         lives e chat no site de uma escola: token assinado pelo
                        site, sessão do quadro, script de incorporação,
                        matrículas com código por e-mail, webhooks de compra,
                        a ferramenta LTI 1.3 para Moodle, Canvas e outros e
                        a entrega do plugin de WordPress
wordpress/qqplay/       o plugin de WordPress, que o portal entrega em .zip
docker/live/            servidor de ingestão das lives (nginx + módulo RTMP)
docker-compose.prod.yml a stack para a internet: Caddy com HTTPS, workers
                        ajustados para dois núcleos
docker-compose.dokploy.yml  a mesma stack atrás do Traefik do Dokploy
deploy/                 Caddyfile, .env de produção (configure.sh), backup
                        do banco e os guias da Oracle Cloud (oracle/) e do
                        Dokploy (dokploy/)
templates/              HTML escrito só para este projeto (allauth incluído)
locale/pt_BR/           catálogos em português (fontes .po e .mo compilados)
static/css/app.css      o design system: tokens, temas, layout, componentes
static/css/player.css   a aparência do player
static/js/              app.js, player.js, upload.js, live.js, cast.js, avatar.js,
                        integrations.js
static/brand/           símbolo, logotipos, favicons, ícones de app, imagem OG
static/avatars/         os personagens que se pode escolher para o perfil
static/icons/sprite.svg sprite de ícones (Lucide, veja Licenças)
static/vendor/          builds e fontes de terceiros, com a licença ao lado
tools/build_logo.py     regenera o kit da marca, as fontes e o sprite de ícones
tools/build_avatars.py  regenera os personagens do perfil
tools/e2e/smoke.mjs     teste de ponta a ponta no navegador
tools/e2e/live.mjs      teste de ponta a ponta das lives
tools/e2e/integration.mjs  teste de ponta a ponta da integração com escolas
tools/e2e/progress-player.mjs  o player que avisa o progresso, com relógio e rede simulados
tools/e2e/wordpress.mjs teste do plugin contra um WordPress de verdade
```

</details>

## Licenças

O código da aplicação é **MIT**. Os arquivos de terceiros mantêm as próprias
licenças, guardadas ao lado deles em `static/vendor/` (veja
[`static/vendor/README.md`](static/vendor/README.md)):

| Componente | Licença |
|---|---|
| [hls.js](https://github.com/video-dev/hls.js) | Apache-2.0 |
| Inter, Space Grotesk e JetBrains Mono | SIL Open Font License 1.1 |
| Ícones [Lucide](https://lucide.dev), usados para montar `static/icons/sprite.svg` | ISC |

<br>

<div align="center">
  <img src="static/brand/logo-mark.svg" alt="" width="40"><br>
  <sub>Feito do zero, para rodar no seu próprio servidor.</sub>
</div>
