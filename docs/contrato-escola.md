# Contrato de integração: Escola ↔ plataforma de vídeo (versão 1)

Este documento é a única ligação entre a **Escola** (plataforma de aprendizagem) e a **plataforma de vídeo** (QQplay). Cada projeto implementa só o seu lado. Mudança que quebre o que está aqui exige `contrato: 2`; acréscimo opcional não exige.

## 1. Princípios

1. **A Escola é a fonte da verdade.** Ela cria, altera e apaga trilhas, cursos, lições, mídias e treinamentos. A plataforma de vídeo espelha e organiza.
2. **Só a Escola chama a plataforma.** A plataforma nunca chama a Escola (a Escola fica na rede da empresa; a plataforma, na internet). Tudo o que a Escola precisa saber volta na resposta das chamadas dela.
3. **Instantâneo, mas resistente a falhas.** A Escola avisa assim que algo muda, por uma fila própria com novas tentativas. Se a plataforma estiver fora do ar, nada se perde e o T&D não fica travado.
4. **Estado completo, não diferença.** Cada aviso traz o estado inteiro da entidade naquele momento. Avisos repetidos ou fora de ordem não estragam nada.
5. **A regra de organização é da plataforma.** A Escola não sabe se um curso vira playlist, pasta ou outra coisa. Ela só descreve o que existe.
6. **Privado por padrão.** Tudo o que a Escola cria na plataforma é privado e só abre para pessoas que a Escola autentica.

## 2. Configuração (feita à mão, uma vez)

Na plataforma, o dono cria uma **integração** para a Escola e recebe:
- **endereço** da plataforma (`https://…`);
- **chave** (pública, identifica a integração);
- **segredo** (assina as chamadas; só no servidor da Escola).

O endereço do site da Escola entra na lista de sites da integração (para o player embutido abrir).

Na Escola, o T&D abre **Configurações › Integração de vídeo**, cola endereço, chave e segredo, clica em **Testar conexão** e **Liga**. O segredo nunca volta para o navegador (a tela só mostra se está preenchido). Desligar para os avisos novos; o que já está na fila espera até religar.

## 3. Autenticação das chamadas da Escola

Toda chamada leva `Authorization: Bearer <JWT>`:
- algoritmo HS256, assinado com o segredo; cabeçalho `kid` = chave;
- claims: `scope: "api"`, `iat`, `exp` (no máximo 5 minutos à frente).

A plataforma recusa com 401 token vencido, de outra integração ou de integração desligada.

**Testar conexão:** `GET /api/integrations/v1/` → `200 {"name", "key", "sites": [...], "contract": [1]}`.

## 4. Avisos de conteúdo

`POST /api/integrations/v1/school/events/`

```json
{
  "contract": 1,
  "event_id": "9b2c…-uuid",
  "occurred_at": "2026-11-29T14:03:11.120Z",
  "type": "course.upserted",
  "revision": 17,
  "data": { … }
}
```

- `event_id`: único por aviso. A plataforma ignora um `event_id` já aplicado e responde como da primeira vez.
- `revision`: número crescente por entidade, mantido pela Escola. A plataforma ignora um aviso com `revision` menor ou igual ao último que aplicou para aquela entidade (responde `200 {"applied": false, "reason": "stale"}`).
- Corpo de no máximo 1 MB. Textos sem caractere nulo.

### Tipos

| `type` | `data` |
|---|---|
| `path.upserted` | trilha completa (abaixo) |
| `path.deleted` | `{ "id" }` |
| `course.upserted` | uma versão de curso completa (abaixo) |
| `media.deleted` | `{ "id" }` (mídia da Escola apagada) |
| `event.upserted` | treinamento completo (abaixo) |
| `event.cancelled` | `{ "id" }` |

Curso não tem `course.deleted`: na Escola, curso não se apaga, só arquiva (vem como `status: "archived"`).
Lição não tem aviso próprio: qualquer mudança de lição (criar, editar, mover, apagar) gera `course.upserted` do curso dela.

### `data` de trilha

```json
{
  "id": "t_vend",
  "title": "Vendedor de alta performance",
  "description": "…",
  "type": "funcao",
  "status": "published",
  "stages": [
    { "id": "e1", "name": "Primeiros passos", "course_ids": ["a-ponte", "crediario"] }
  ]
}
```
`course_ids` são **famílias** de curso (o curso sem a versão). Etapa é o que a Escola chama de módulo da trilha.

`status` da trilha: `draft` ou `published`. Só a trilha `published` vira playlist com itens (os das suas etapas, na ordem). Trilha `draft` vira playlist vazia, sob o título dela. Dentro de uma trilha publicada, cada família de curso entra com os itens da sua versão publicada (ver a versão de curso abaixo).

### `data` de versão de curso

```json
{
  "id": "a-ponte-v2",
  "family_id": "a-ponte",
  "version": 2,
  "title": "Alinhamento A PONTE",
  "description": "…",
  "area": "Vendas",
  "status": "published",
  "lessons": [
    { "id": "l1", "title": "As etapas do A PONTE", "kind": "video", "position": 1, "media_id": "m-1f3…" },
    { "id": "l2", "title": "Leitura", "kind": "pdf", "position": 2, "media_id": "m-9aa…" },
    { "id": "l3", "title": "Prova", "kind": "quiz", "position": 3, "media_id": null }
  ]
}
```
`status`: `draft`, `review`, `approved`, `published` ou `archived`. Só a versão `published` entra em playlist: a playlist do curso segue a versão publicada de número mais alto; sem versão publicada, a playlist do curso fica vazia, sob o título da versão de número mais alto. Uma família sem versão publicada não traz itens para as trilhas. `kind`: `video`, `audio`, `pdf`, `text` ou `quiz`. Gabarito, perguntas e respostas **nunca** vão para a plataforma. `media_id` é o id da mídia **na Escola**; a plataforma a reconhece pelo envio da seção 5.

### `data` de treinamento

```json
{
  "id": "ev-3f9a",
  "title": "A Ponte – turma de outubro",
  "description": "…",
  "modality": "online",
  "starts_at": "2026-12-03T09:00:00-03:00",
  "ends_at": "2026-12-03T12:00:00-03:00",
  "status": "agendado"
}
```
`modality` é `online` ou `presencial`; `status` é `agendado`, `realizado` ou `cancelado` (a plataforma compara sem diferenciar maiúsculas). `status: "cancelado"` tem o mesmo efeito de `event.cancelled`.

A Escola envia `event.upserted` de treinamento que é `online` e também de treinamento que **deixou** de ser online (mudou para `presencial`). A plataforma trata `modality: "presencial"` como cancelamento da live: apaga se nunca foi ao ar, encerra se já foi. Treinamento que sempre foi presencial não é enviado. Nomes de participantes **não** vão. A turma da live é `ev-<id do treinamento>` exatamente como escrito (com o id `ev-3f9a`, a turma é `ev-ev-3f9a`); os dois lados usam essa mesma regra, comparando sem diferenciar maiúsculas, e o id cabe em 57 caracteres.

### Resposta

`200` (aplicado ou ignorado por ser repetido/antigo) com o que a Escola precisa guardar:

```json
{
  "applied": true,
  "refs": {
    "live": { "id": "liv3k9…", "embed_url": "https://…/embed/live/liv3k9…/?school=<chave>" }
  }
}
```
`refs` só traz o que existir para aquele tipo (hoje: `live` em `event.upserted`). Erros: `400 {"code","message","field"}` (aviso malformado; `field` sempre presente, `"body"` quando o problema é o corpo inteiro) e `413` (grande demais) — nos dois a Escola NÃO tenta de novo e mostra na tela de pendências, `401`, `409 contract_unsupported`, `5xx` ou falha de rede (a Escola tenta de novo).

## 5. Envio de arquivos (vídeo, áudio, PDF de lição)

Quando o T&D sobe um arquivo numa lição de vídeo, áudio ou PDF, a Escola guarda a própria cópia (como hoje) e coloca na fila o envio para a plataforma, com `external_id = "media:<id da mídia na Escola>"`. Capas, banners e imagens não vão.

Envio em partes (API de conteúdo da plataforma):
1. `POST /api/integrations/v1/media/uploads/` `{external_id, kind: "video"|"audio"|"document", title, description, filename, total_size, chunk_size}` → `201 {upload_id, chunk_size, next_index}`; `409 {"code":"exists","media":{…}}` se já foi enviada (a Escola só guarda o `media.id`).
2. `PUT /api/integrations/v1/media/uploads/<upload_id>/chunk/?index=N` (bytes) → `{next_index}`. Todas as partes do mesmo tamanho, menos a última.
3. `POST /api/integrations/v1/media/uploads/<upload_id>/complete/` → `201 {"media": {"id", "state", "embed_url", …}}`.
4. Retomada: `GET /api/integrations/v1/media/uploads/<upload_id>/` → `{next_index}`.

Estado da conversão: `GET /api/integrations/v1/media/by-ref/media:<id>/` → `{"media": {"id", "state": "pending|processing|ready|failed", "failure_reason", "duration", "embed_url"}}`. A Escola consulta até `ready` ou `failed`.

Apagar: quando a mídia some da Escola, vai `media.deleted` (seção 4); a plataforma apaga a mídia dela.

## 6. Player embutido na Escola

Enquanto a mídia da lição não está `ready` na plataforma (ou com a integração desligada), a Escola toca a **própria cópia**, como hoje. Quando está `ready`, a lição de vídeo ou áudio passa a tocar pelo **embed** da plataforma (`embed_url`), num `<iframe>` com `title`, `allow="autoplay; fullscreen; picture-in-picture"`. PDF continua sendo exibido pela Escola.

Identidade do aluno no player: a Escola gera, no servidor, um token de pessoa e o entrega ao quadro por `postMessage` (nunca na URL):
- HS256 com o segredo, `kid` = chave; claims `sub` (um **pseudônimo estável** da pessoa, gerado pela Escola como HMAC do id interno com um sal guardado na configuração da integração; nunca o id cru, CPF, chapa ou e-mail, porque em contas vindas do RM o id é a própria chapa), `name`, `exp` ≤ 10 min, `groups` (para live: `["ev-<id do treinamento>"]`; para aula: `[]`), `moderator: true` só para o facilitador do treinamento e o T&D. `name` é obrigatório em todo token de pessoa (aula e treinamento); a plataforma recusa o token sem ele. `ctx` (opcional; acréscimo da versão 1): presente só nas aulas. Identifica a aula em que a pessoa assiste à mídia, para que a mesma mídia em aulas diferentes seja contada em separado. Forma: `aula.` seguido de 22 caracteres base64url, derivados pelo HMAC-SHA256 do sal da configuração sobre `courseId` e `lessonId`. A plataforma aceita qualquer `ctx` de até 64 caracteres (letras, dígitos, `.`, `_` e `-`); outro valor recusa o token com 401. Treinamentos não levam `ctx`. Sem `ctx`, o progresso é o que não é de aula (treinamentos e visitas).
`player` (opcional; acréscimo da versão 1): objeto com as chaves `speed` (menu de velocidade e teclas `<` e `>`; na live a velocidade nunca muda), `stats` (painel "estatísticas para nerds"), `captions` (legendas: botão, item do menu e a tecla `c`), `quality` (item de qualidade; a qualidade automática segue), `pip` (picture-in-picture: botão e pedido ao navegador) `fullscreen` (tela cheia: botão, tecla `f`, duplo clique e duplo toque) e `seek` (avanço: com `false`, o player não deixa a pessoa avançar além do ponto mais distante que o servidor registrou para ela nesta aula, o `reached` do progresso, abaixo; ela pode voltar e rever. Vale para a barra (arrastar e clicar), as teclas de avanço, o `currentTime` e o `fastSeek`; ao pular além do ponto, o player volta a ele e avisa em texto; na live não se aplica). Cada chave é `true` ou `false`. A Escola decide o que o player oferece ao aluno e manda `false` no que quer tirar; os padrões que ela escolhe na própria tela são os valores que envia. Padrão da plataforma: ausente = liberado. Uma chave ausente, ou o objeto `null`, deixa a opção liberada. Uma chave que não seja uma dessas sete, ou um valor que não seja booleano, recusa o token com 401. A plataforma devolve a escolha na resposta da troca de sessão (`player`, em `POST /embed/api/session/`), na informação do vídeo (`player`, em `GET /embed/api/media/<id>/`) e no estado da live (`player`, em `GET /embed/api/live/<id>/state/`), sempre com as sete chaves; o player só desliga o que a Escola desligou, até a página ser carregada de novo. Nada disso vem do endereço da página: a Escola decide pelo token.

`reached` (acréscimo opcional da versão 1): o progresso que o quadro recebe de um vídeo (`GET` e `POST` de `/embed/api/media/<id>/progress/`) traz `reached`, em segundos: o fim do trecho mais distante que o servidor registrou para a pessoa nesta aula (o `ctx` da sessão; `0` se nenhum). É o limite do `seek: false` no player, que o quadro recebe (`AkonPlayer.reached`, que só aumenta). O servidor não vê a reprodução: recebe avisos do player com o trecho declarado desde o aviso anterior (no máximo 30 s de vídeo por aviso) e credita cada um ao ritmo permitido: a soma creditada, por vídeo e somando as aulas, não passa de `tempo de relógio × 2 + 1,5 s`. A conclusão segue a mesma conta. Assim, o `reached` não garante que cada trecho antes dele foi visto: garante só que o tempo creditado não andou mais rápido que 2× o relógio. Um aviso pode declarar um trecho à frente do que foi visto, e então o `reached` é o fim desse trecho, com o tempo creditado só no ritmo permitido.
- Mensagens do quadro (origem = endereço da plataforma; a Escola confere `event.origin` e `event.source`): `qqplay:ready`, `qqplay:token-needed`, `qqplay:progress`, `qqplay:completed`, `qqplay:error`. Elas só atualizam a tela. Outras mensagens que o quadro envie (`qqplay:loaded`, `qqplay:signed-in`, `qqplay:status`) não mudam nada na Escola e são ignoradas.
- Mensagem da Escola para o quadro: `{"type": "qqplay:token", "token": "<JWT>"}`, enviada com `postMessage` tendo como alvo exatamente a origem da plataforma, ao receber `qqplay:ready` e a cada `qqplay:token-needed`.
- `broadcast: true` (acréscimo opcional da versão 1; só em token de live, com `groups` = `["ev-<id do treinamento>"]`): dá o direito de transmitir a live pelo quadro de transmissão (6.1) à sessão que esse token abre: o direito fica nessa sessão, não na pessoa. A Escola põe a claim só para o facilitador do treinamento e o T&D, e só dentro da janela da live (início − 30 min até fim + 30 min). O direito vale até o `exp` do token, que nesse caso não pode passar de 10 min à frente (com 2 min de folga para o relógio); um `exp` além disso, ou um `broadcast` que não seja `true` ou `false`, recusa o token com 401. Sem a claim, ou com `false`, a sessão não transmite. Outras sessões da mesma pessoa não mudam o direito: um token sem a claim (a pessoa vendo a live em outra aba, por exemplo) não o concede nem o retira. Renovar o token antes do vencimento renova a sessão de transmissão sem interromper o envio que está no ar.

### 6.1 Transmissão da live pela Escola (acréscimo opcional da versão 1)

A Escola abre o quadro de transmissão na janela do treinamento online: um `<iframe>` com `src` = `<endereço da plataforma>/embed/live/<id da live>/transmitir/?school=<chave>` e `allow="camera; microphone; display-capture"`. A plataforma só deixa a própria página usar câmera, microfone e captura de tela (`Permissions-Policy`). O quadro usa o mesmo aperto de mãos do player (`qqplay:ready`, `qqplay:token`, `qqplay:token-needed`, `qqplay:loaded` e `qqplay:error`, com o token da seção 6), troca o token por uma sessão do quadro e envia o vídeo da câmera ou da tela pelo navegador. A chave de transmissão do encoder nunca aparece no quadro.

Rotas do quadro, com a sessão em `Authorization: Bearer` (sem cookie e sem CSRF):
- `POST /embed/api/live/<id>/transmitir/`: começa a transmissão. `201 {"session", "chunk_url", "stop_url"}`. `409` com `code: "limit"` quando já há `LIVE_BROWSER_MAX_STREAMS` transmissões pelo navegador no servidor (padrão 1); `409` sem `code` quando a live tem um codificador conectado, quando a transmissão anterior da mesma live ainda está parando ou quando a live já encerrou.
- `POST /embed/api/live/<id>/transmitir/<session>/<seq>/` (pedaços, `202`) e `POST /embed/api/live/<id>/transmitir/<session>/stop/` (para, `200`).
- `POST /embed/api/live/<id>/transmitir/encerrar/`: encerra a live como o estúdio faz e para a transmissão do navegador. `200 {"state": "ended"}`; `409` com `code: "ended"` se a live já tinha encerrado.

Recusas, nesta ordem: sem sessão (ou sessão vencida) `401` com `code: "session"`; live de outra integração, ou de outra turma, `404`; sem o direito de transmitir, ou com o direito vencido (inclusive no meio de uma transmissão), `403` com `code: "broadcast"`.

Estados do quadro, dados em texto a leitores de tela (`aria-live`): "Pronto para entrar no ar", "No ar" e "Esta live foi encerrada". A página não mostra o título da live: quem tem a chave e o endereço não vê o conteúdo da Escola.

## 7. Conclusão da aula e presença

A Escola **não** confia no navegador para dar XP, moedas ou certificado. Para concluir uma aula de vídeo ou áudio tocada pela plataforma, o servidor da Escola consulta:

`GET /api/integrations/v1/videos/<id da mídia na plataforma>/progress/?student=<sub>&ctx=<ctx>` → `{"video", "ctx", "duration", "complete_at", "total", "page", "progress": [{"student", "name", "ctx", "seconds", "duration", "percent", "position", "completed", "completed_at", "started_at", "last_seen_at"}]}`

Com `ctx`, a resposta traz só o progresso daquela aula: o `ctx` vem ecoado no topo e em cada linha, e um `ctx` sem registros devolve `progress: []`. Sem `ctx`, traz só o progresso que não é de aula. Um `ctx` mal formado devolve 400, com `field: "ctx"`. A lista vem em páginas de 200 (`total` e `page`). A Escola confere que o `ctx` da resposta é o pedido; se não for, é falha de integração e a lição não conclui.

A conclusão de uma aula usa `completed` verdadeiro e `seconds ≥ 90%` da duração, no mesmo `ctx`. O `student` é o mesmo pseudônimo do `sub`. O sal do pseudônimo não muda ao trocar o segredo; se ele se perder, a plataforma passa a ver pessoas novas e o progresso anterior fica órfão.

Casos de falha definitiva da Escola, sem nova tentativa: arquivo ausente no disco, conversão `failed` na plataforma e mídia que não fica pronta depois de 96 consultas. `404` em `media.deleted` conta como sucesso (já não existe).

Presença de treinamento online: `GET /api/integrations/v1/lives/<id da live>/attendance/` → `{"attendance": [{"student", "minutes", …}]}`. A Escola pré-marca presente quem passou de 75% da carga horária; o facilitador ajusta e fecha.

## 8. O que cada lado garante

**Escola**
- Fila persistida no banco: cada mudança vira um aviso; novas tentativas em 30 s, 2 min, 10 min, 30 min, 2 h, depois a cada 6 h; erro `400` não se repete.
- Tela **Integração de vídeo** com: conexão, ligar/desligar, pendentes, falhas (com o motivo) e **Reenviar**; botão **Sincronizar tudo** que coloca na fila o estado atual de tudo.
- Nenhum dado de pessoa nos avisos. Segredo nunca no navegador nem em log.

**Plataforma**
- Idempotência por `event_id` e por `revision` de entidade; por `external_id` nos arquivos.
- Tudo o que vier da Escola é privado e só abre para pessoas DESSA integração (e, nas lives, só para a turma do treinamento). Outra integração, mesmo do mesmo dono, não lê, não lista, não altera e não exibe esse conteúdo, e o estúdio da plataforma não permite torná-lo público.
- Organização livre (hoje: a versão publicada de cada curso e cada trilha publicada viram playlists; cada treinamento online vira uma live), sem exigir mudança na Escola.
- Resposta em até 10 s (processamento pesado, como conversão de vídeo, fica para depois).

## 9. Fora deste contrato

Pessoas, cargos, notas, provas, moedas, Arena, comunicados e qualquer dado do RM. Planos do Consultor (trilhas pessoais). A plataforma nunca escreve na Escola.
