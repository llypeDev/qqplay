# Integração com escolas: o que falta

Este documento registra o que ainda não foi feito na integração do QQplay com
sistemas de escola: o que resta da **fase 6** (as partes 6.4 a 6.6) e as
**pendências** que ficaram das fases já entregues. Ele descreve o estado do
código em 28 de novembro de 2026, com as partes 6.1 a 6.3 feitas na branch
`fase-6-conclusao`, sobre o
[llypeDev/qqplay#22](https://github.com/llypeDev/qqplay/pull/22).

O que já funciona está no [README](../README.md#integração-com-a-sua-escola).

## Onde estamos

O plano tem seis fases. Cinco estão no ar, e o núcleo da sexta está feito.

| Fase | Entrega | Situação |
| --- | --- | --- |
| 1 | Correção dos defeitos achados na revisão do código | feita ([#19](https://github.com/llypeDev/qqplay/pull/19)) |
| 2 | Embed que funciona, ou se explica, em qualquer site | feita ([#19](https://github.com/llypeDev/qqplay/pull/19)) |
| 3 | Escola sem servidor próprio: matrículas, código por e-mail, link da aula, webhooks de compra | feita ([#20](https://github.com/llypeDev/qqplay/pull/20)) |
| 4 | Moodle, Canvas e outros LMS, por LTI 1.3 | feita ([#21](https://github.com/llypeDev/qqplay/pull/21)) |
| 5 | Plugin de WordPress e oEmbed | feita ([#22](https://github.com/llypeDev/qqplay/pull/22)) |
| 6 | Conclusão de aula | **parcial**: registro, avisos à página e webhook feitos (6.1 a 6.3); LMS, WordPress e SCORM **pendentes** (6.4 a 6.6) |

Das nove formas de integrar levantadas na pesquisa, sete estão prontas. Duas
não:

| Forma de integrar | Situação |
| --- | --- |
| Script com token assinado, iframe puro, identidade declarada pela plataforma, código por e-mail, LTI 1.3, link da aula, plugin de WordPress e oEmbed | prontas |
| App de celular (WebView) | **parcial**: a abertura direta existe; faltam o guia para quem programa o app e um teste em uma WebView de verdade ([pendências](#fases-1-e-2-embed)) |
| Pacote SCORM ou cmi5 | **pendente**, opcional ([6.6](#66-pacote-scorm-ou-cmi5-só-sob-demanda)) |

## Fase 6: conclusão de aula

### O problema

Até a fase 5, o QQplay sabia quem assistiu a uma **live** e por quantos
minutos (a presença, no estúdio e na API), mas para **vídeos gravados** não
havia registro nenhum, e a página da escola não era avisada de nada do que
acontecia no player. Na prática:

- a escola não conseguia marcar uma aula como concluída sozinha
  (**resolvido** pelas partes 6.1 a 6.3);
- não havia como saber, depois, quem viu qual vídeo (**resolvido** pela 6.1);
- um LMS não recebe nota nem conclusão (**continua assim**: é a 6.4).

### O que a fase entrega

Seis partes. A primeira é a base das outras; as três primeiras formam o
núcleo e fazem sentido juntas. Os tamanhos são estimativa minha, não medida.

#### 6.1 Registro do que cada aluno assistiu

*Tamanho: médio. Tudo o mais depende disto.*

> **Feita.** Modelo `VideoProgress` (migração `0006_video_progress`) e as
> regras em `apps/integrations/progress.py`; o player avisa por
> `POST /embed/api/media/<id>/progress/` (`static/js/embed-progress.js`); a
> lista está em *Quem assistiu*, na edição do vídeo
> (`/studio/videos/<id>/progress/`, com CSV), e em
> `GET /api/integrations/v1/videos/<id>/progress/`. O registro é apagado em
> `identities.erase`. O uso está descrito no
> [README](../README.md#conclusão-de-vídeo). Abaixo, o plano como foi escrito.

- **O que é:** para cada pessoa e vídeo, quanto ela assistiu, até onde chegou
  e se concluiu.
- **Como fazer:** seguir o que a presença das lives já faz
  (`LiveAttendance` em `apps/live/models.py` e `apps/live/attendance.py`).
  O player do quadro avisa o portal de tempos em tempos, pela API do quadro
  (`/embed/api/media/<id>/…`), com a sessão que ele já tem. O registro é
  apagado junto com a pessoa (`identities.erase`), como o resto.
- **Onde aparece:** uma página por vídeo no estúdio, como a de presença, e
  `GET /api/integrations/v1/videos/<id>/progress/` para o servidor da escola.
- **Como testar:** testes de unidade para a contagem, e um passo novo em
  `tools/e2e/integration.mjs` com um aluno assistindo a um vídeo até o fim.

#### 6.2 Avisos para a página da escola

*Tamanho: pequeno.*

> **Feita.** O quadro do vídeo manda `qqplay:progress` e `qqplay:completed`
> à página, e o script os repassa como eventos no elemento. O formato das
> mensagens para quem usa iframe puro está no
> [README](../README.md#conclusão-de-vídeo), com o aviso de que evento de
> navegador não é prova. As duas mensagens vão só para a página que entregou o
> token do aluno (a origem de quem enviou o `postMessage`, ou a do pai quando o
> token veio no endereço); sem origem conhecida (token pelo LMS), vão para `*`,
> como as demais mensagens do quadro.

- **O que é:** o elemento da aula recebe eventos novos do script de
  incorporação: progresso e conclusão do vídeo. Hoje ele recebe só
  `qqplay:signed-in`, `qqplay:signed-out`, `qqplay:status` e `qqplay:error`.
- **Como fazer:** os quadros já mandam mensagens à página (`static/js/live.js`
  e `static/js/embed-comments.js`), e o script (`templates/integrations/sdk.js`)
  já as repassa como eventos. Falta o player mandar as novas.
- **Cuidado:** um evento no navegador pode ser forjado pelo próprio aluno.
  Serve para atualizar a tela; para liberar certificado ou nota, a escola deve
  confiar no webhook (6.3) ou na API (6.1).

#### 6.3 Webhooks de conclusão

*Tamanho: pequeno, depois da 6.1.*

> **Feita** para vídeos: evento `video.completed`, uma vez por aluno e vídeo,
> para a integração pela qual o aluno entrou. Não há aviso de presença
> mínima em live: ficou decidido que live não vira aula concluída.

- **O que é:** o servidor da escola é avisado quando um aluno conclui um
  vídeo, e possivelmente quando cumpre a presença mínima em uma live.
- **Como fazer:** acrescentar os eventos aos que já existem (`live.started`,
  `live.ended`, `recording.ready`, em `apps/integrations/webhooks.py`). A
  assinatura, as novas tentativas e o reenvio pela página já estão prontos.

#### 6.4 Nota e conclusão para o LMS (LTI)

*Tamanho: médio. **Pendente.***

- **O que é:** o Moodle ou o Canvas recebe a conclusão da atividade no diário
  de notas (serviço AGS do LTI). Opcionalmente, o portal lê a lista de alunos
  do curso (NRPS).
- **O que já existe:** a chave da ferramenta e o endereço de token do LMS
  (`auth_token_url`, guardado no cadastro do LMS).
- **O que falta:** pedir as permissões no cadastro (hoje o cadastro
  automático pede nenhuma), obter o token de acesso assinando com a chave da
  ferramenta, e enviar a nota para a linha que o LMS informa na abertura.
- **Como testar:** no Moodle real em Docker, como na fase 4.

#### 6.5 Concluir a aula no WordPress

*Tamanho: médio. Depende de cada plugin de curso. **Pendente.***

- **O que é:** quando o aluno conclui o vídeo, a aula do LearnDash, do Tutor
  LMS ou do LifterLMS é marcada como concluída.
- **Como fazer:** o plugin recebe o webhook (6.3) ou consulta a API (6.1) e
  chama a função de conclusão de cada plugin de curso. Pelo motivo da 6.2,
  não deve confiar só no aviso do navegador.
- **Limite conhecido:** o LearnDash é pago e não pôde ser testado na fase 5.

#### 6.6 Pacote SCORM ou cmi5 (só sob demanda)

*Tamanho: médio. Não recomendo fazer sem um cliente pedindo. **Pendente.***

- **O que é:** um arquivo pequeno, gerado pelo portal para um vídeo, que um
  LMS corporativo importa. Ele abre o player e repassa tempo e conclusão ao
  LMS.
- **Limite:** o SCORM não assina quem é o aluno, então o pacote não serve
  para identificar ninguém. A identidade teria de vir de outra forma (código
  por e-mail, por exemplo).

### Decisões que são suas

Quatro das cinco escolhas foram feitas antes das partes 6.1 a 6.3:

1. **O que é "concluir" um vídeo?** **Decidido:** ter assistido de verdade a
   pelo menos 90% da duração. O limiar fica em um lugar só
   (`COMPLETE_PERCENT`, em `apps/integrations/progress.py`), sem tela para
   mudá-lo.
2. **Pular conta?** **Decidido: não.** Só vale o tempo realmente reproduzido,
   em trechos distintos (união de intervalos), e o servidor só credita o que
   cabe no tempo do próprio relógio, em ritmo acumulado: a soma creditada
   nunca passa de `relógio × 2 + 1,5 s`, com a folga dada uma vez, não a cada
   aviso. Um relógio adiantado (outro processo, ou uma data errada gravada)
   segura o crédito por no máximo **15 s de relógio** (`MAX_SPAN ÷ MAX_RATE`),
   e não por um dia: o ponto de partida do ritmo nunca passa de `agora + 15 s`.
   A hora de cada aviso é lida depois da trava do registro, para que um aviso
   que esperou a vez não seja julgado por um relógio mais velho que o do aviso
   anterior, já gravado.
3. **Live conta como aula concluída?** **Decidido: não.** A presença de live
   continua como está.
4. **O que vai para o LMS:** concluído ou não, ou uma porcentagem.
   **Em aberto**: é da parte 6.4.
5. **Por quanto tempo guardar** o registro de quem assistiu. **Decidido:**
   enquanto a pessoa existir; é apagado junto com ela.

## API de conteúdo: a escola cria e mantém o que é dela

A escola envia cada vídeo, áudio e PDF de lição, cada curso ou trilha como
playlist e cada treinamento online como live, sob os seus próprios ids
(`external_id`). O QQplay cria, atualiza e apaga tudo isso sozinho. O código
está em `apps/integrations/content_api.py`, com o vínculo em `ContentRef` (um
por integração, tipo e `external_id`, apagado junto com o objeto) e os
metadados de envio em `ApiUpload`. O envio em partes é o de
`apps/uploader/services.py`, que as rotas do navegador também usam. Uso e
exemplos estão no [README](../README.md#integração-com-a-sua-escola), e os
testes em `apps/integrations/test_content.py`.

Decisões tomadas. Quem discordar muda o código e os testes juntos:

- As rotas novas devolvem erros como `{"code", "message"}` (e `field`, na
  validação). As de `api.py` continuam com `{"detail"}`, então a API tem dois
  formatos.
- `PUT` substitui por completo: campo omitido volta ao padrão. Em uma live, isso
  quer dizer privada, com chat e gravação ligados e sem turmas.
- `DELETE` de algo que não existe responde 404. A escola trata como já apagado.
- Um item `failed` sob o mesmo `external_id` é substituído no lugar: mesmo
  `uid`, mesmas playlists. O novo envio recebe o arquivo e os derivados antigos
  são apagados antes.
- As rotas por `uid` (mídia, legendas, itens de playlist) só alcançam mídia que
  a própria integração criou: outra integração do mesmo dono recebe 404. Uma
  revisão apontou que a versão anterior deixava uma integração alterar a mídia
  de outra.
- Live da escola é sempre privada, e a gravação também. `visibility` com outro
  valor que não `private` é recusado com 400.
- Corpo que não é um objeto JSON é recusado com 400 `bad_json`, nas rotas novas
  e nas de `api.py`. Antes, um `PATCH` com corpo quebrado respondia 200 sem mudar
  nada. Texto com o caractere NUL é recusado (o PostgreSQL responderia 500).
- A mídia que chega da Escola entra nas playlists numa tarefa (`rebuild_school_playlists`), enfileirada quando o envio confirma. A resposta do envio não espera a reconstrução. Se a fila recusar a tarefa, a reconstrução roda na própria requisição, para a playlist acompanhar a mídia.
- Qualquer falha das rotas novas volta em JSON (`server_error`, 500, sem detalhe
  técnico), nunca na página de erro do Django.
- Cada parte do envio tem `chunk_size` bytes, exceto a última. A ordem é
  conferida depois de ler a parte, sob trava de linha (`select_for_update`): dois
  pedidos para a mesma parte não gravam duas vezes.
- Um PDF precisa começar por `%PDF-`. Um envio recusado perde os bytes e fica
  marcado com o motivo (`refused`); a escola começa outro.
- Legenda guarda só os trechos (`SubtitleCue`); o arquivo enviado não é
  guardado.

| Pendência | Por que importa | Como fechar |
| --- | --- | --- |
| Não rodou em PostgreSQL | A unicidade de `ContentRef` e o `select_for_update` das corridas só foram exercitados com SQLite, que ignora a trava. As corridas são simuladas nos testes, fazendo a primeira busca voltar vazia | Subir a stack de produção e mandar o mesmo `external_id` em paralelo |
| `process_media` no envio do navegador sem `on_commit` | A API de conteúdo já espera o commit (com teste). O envio do navegador (`apps/uploader/views.py`) ainda chama `delay` depois da transação: se o broker cair nesse instante, o item fica `pending` e nada o recupera | Trocar por `transaction.on_commit`, como na API, e varrer itens `pending` antigos |
| Limpeza antes do commit na substituição | Os arquivos do item `failed` são apagados antes do novo envio ser gravado. Se o envio falhar depois, o item fica `failed` sem arquivo, e só um novo envio resolve | Mover a limpeza para depois do commit, em uma pasta com nome de geração |
| Trava das partes só provada em SQLite | O teste da corrida de partes intercala dois pedidos na mesma thread. O `select_for_update` de verdade, com dois processos, só se prova em PostgreSQL | Mandar a mesma parte em paralelo contra a stack de produção |
| Playlist sem limite de itens | O `PUT` aceita a lista inteira, sem teto | Fixar um limite (por exemplo 500) se a escola mandar listas grandes |

## Pendências das fases entregues

Nada aqui impede o uso. São coisas não testadas, ou complementos que ficaram
de fora de propósito.

### Valem para todas as fases

| Pendência | Por que importa | Como fechar |
| --- | --- | --- |
| Testes de navegador só no Chromium | Safari e Firefox tratam quadros de outros sites de forma mais restrita. O desenho não depende de cookies de terceiros, mas isso não foi visto rodando neles | Instalar o Firefox e o WebKit do Playwright e rodar `tools/e2e/integration.mjs` neles (o roteiro hoje abre sempre o Chromium) |
| Stack de produção em Docker não rodada desde antes da fase 1 | As fases 1 a 5 só rodaram no servidor de desenvolvimento. Caddy, PostgreSQL, Redis e o serviço `events` não viram este código | Subir `docker-compose.prod.yml` na máquina e rodar o teste de integração contra ele (o README explica como) |

### Fase 6, partes 6.1 a 6.3 (conclusão de vídeo)

| Pendência | Por que importa | Como fechar |
| --- | --- | --- |
| Não rodou em PostgreSQL | Dois avisos simultâneos do mesmo aluno são tratados com `select_for_update`, que o SQLite dos testes ignora (ele já escreve um de cada vez). A trava e a unicidade estão cobertas por testes, a disputa de verdade não | Subir a stack de produção e mandar avisos em paralelo para o mesmo aluno e vídeo |
| Webhook `video.completed` sem uma entrega real | Os testes trocam a rede por um dublê, e o teste de navegador não tem um endereço `https` público para receber | Apontar a integração para um endereço de teste e concluir um vídeo |
| Só no Chromium, só no player do quadro | O aviso ao sair da página usa `fetch` com `keepalive`; Safari e Firefox não foram vistos. Em um celular que suspende a aba, o último trecho (até 10 s) pode não chegar | Rodar `tools/e2e/integration.mjs` nos outros navegadores |
| Gravação tocada dentro do quadro da live não conta | Quando a live termina, a gravação toca no mesmo quadro, com o chat: isso não gera registro de vídeo | Incorporar a gravação como vídeo (`data-qqplay-video`), ou estender o registro ao quadro da live se a escola pedir |
| Vídeo visto no portal, fora da integração, não conta | Só há registro para pessoa conectada pela escola, no quadro com `school=` | Decidir se contas do portal também devem ter registro |
| Fila de trechos a 2× | Depois de uma queda de rede, o player reenvia os trechos espaçados para o servidor aceitá-los inteiros. A 1× a fila se esvazia sozinha; a 2× não sobra ritmo, e o que ficou para trás só é creditado quando o vídeo para ou desacelera (ou se perde, se a aba fecha antes) | Aceitar, ou deixar o servidor creditar atrasados com outro limite |
| Entregas de webhook de um vídeo apagado | Apagar a **pessoa** apaga as entregas `video.completed` dela. Apagar o **vídeo** apaga o registro, mas as entregas daquele vídeo ficam até a integração ser excluída. Pela API de conteúdo (`DELETE media/<uid>/`) elas são apagadas junto; pelo estúdio e pelo admin, não | Usar o mesmo caminho no estúdio e no admin |
| Professores também geram registro | Quem entra como moderador é uma pessoa da integração como as outras, e aparece na lista e na API | Filtrar por papel se a escola pedir |
| CSV de presença da live sem proteção contra fórmulas | O CSV novo de *Quem assistiu* neutraliza nomes que começam com `=`, `+`, `-` ou `@`; o de presença, mais antigo, não | Aplicar o mesmo tratamento em `apps/live/views.py` |

### Fases 1 e 2 (embed)

| Pendência | Por que importa | Como fechar |
| --- | --- | --- |
| Guia para app de celular e teste em WebView | A abertura direta existe, mas uma WebView vem com recursos desligados (no Android, JavaScript e armazenamento; no iPhone, vídeo dentro da página). Quem programa o app precisa saber o que ligar | Escrever o guia no README e abrir uma aula em uma WebView de verdade |
| Três suspeitas da revisão não conferidas | A revisão levantou, sem confirmar: mensagem de chat pulada sob concorrência no PostgreSQL; presença com menos de 30 s pendentes nunca gravada; foto reanexada se o download termina depois da exclusão da pessoa | Tentar reproduzir cada uma; corrigir ou descartar |
| Sessão guardada no navegador dentro de um quadro, no Safari | O login por código guarda a sessão para não pedir o código a cada aula. O Safari pode não manter esse armazenamento em quadros de outros sites; o aluno teria de pedir o código de novo | Testar no Safari (primeira linha da tabela anterior) |

### Fase 3 (escola sem servidor)

| Pendência | Por que importa | Como fechar |
| --- | --- | --- |
| Webhooks de compra feitos pela documentação, sem uma entrega real | Hotmart, Kiwify, Eduzz, Greenn, Ticto, Memberkit, Cademí e Monetizze foram lidos da documentação de cada uma. Um campo com outro nome faria a matrícula não ser criada | Com uma conta em cada plataforma, usar o botão de teste dela e conferir no painel da integração o que chegou |
| Kiwify: nomes dos campos do comprador | Não estão na documentação dela | O mesmo teste acima |
| Kirvano e Braip sem leitura própria | Caem na leitura genérica, que procura o e-mail e a situação onde costumam estar | Acrescentar a leitura de cada uma se houver cliente |
| Envio de e-mail | O login por código só funciona com o envio de e-mails configurado (`EMAIL_HOST` e companhia). É configuração, não código | Configurar no servidor de produção |

### Fase 4 (LTI)

| Pendência | Por que importa | Como fechar |
| --- | --- | --- |
| Só o Moodle 5 foi testado | Canvas, Blackboard, Brightspace, Schoology, Sakai e Open edX seguem o mesmo padrão, mas cada um tem particularidades. O Moodle real já mostrou uma (o domínio com porta) | Testar no Canvas, que tem imagem Docker pública, e nos demais conforme houver cliente |
| LMS em outro domínio | No teste, o Moodle e o portal estavam na mesma máquina. A entrada vinda de outro domínio não foi exercitada com um LMS real | Testar com o LMS e o portal em domínios diferentes, com HTTPS |
| Notas e lista de alunos (AGS e NRPS) | Não existem. É a parte 6.4, que agora tem de onde tirar a conclusão (6.1) | Fase 6, parte 6.4 |

### Fase 5 (WordPress e oEmbed)

| Pendência | Por que importa | Como fechar |
| --- | --- | --- |
| LearnDash não testado | É pago. O plugin chama as funções da documentação pública dele; se uma mudou, as turmas dos alunos do LearnDash vêm vazias (o plugin não quebra a página) | Testar com uma licença |
| Plugins de cache não testados | A proteção é o token nunca estar na página, e isso foi conferido. Não foi visto com WP Rocket, LiteSpeed e parecidos ligados | Instalar um e repetir `tools/e2e/wordpress.mjs` |
| MasterStudy, LearnPress e Sensei sem turmas | Com eles, todo aluno logado fica sem turma, e uma live restrita a um curso não abre para ninguém além de quem modera | Acrescentar a leitura de cada um, ou usar o filtro `qqplay_user_classes` |
| Atualização do plugin | Não há aviso de versão nova no WordPress: a escola baixa o arquivo de novo no portal | Um canal de atualização próprio, ou publicar no diretório do WordPress.org |
| Bloco do editor | Só há shortcode e link colado. Um bloco próprio deixaria escolher a live em uma lista | Opcional |
| oEmbed com Iframely e parecidos | As páginas anunciam o oEmbed, mas nenhum serviço desses foi testado | Testar com um deles |

## O que não depende do QQplay

Três limites vêm de fora e nenhuma fase resolve:

- **Plataformas que só aceitam links de uma lista fixa de players** (Skool,
  Ticto, Astron, HeroSpark e o campo de mídia da Cademí): o QQplay só aparece
  dentro da aula se a plataforma o incluir na lista. Até lá, o caminho é o
  link da aula.
- **Google Classroom e Microsoft Teams** não têm LTI. O caminho é o link da
  aula.
- **Sistemas de gestão escolar brasileiros** (TOTVS Educacional, Sponte,
  Lyceum, Agenda Edu, ClassApp): não há documentação pública sobre embutir
  conteúdo externo. Depende de cada fornecedor.

## Ordem sugerida

1. **Safari, Firefox e a stack de produção.** São testes, não código novo, e
   dizem se o que já foi entregue aguenta o uso real. Faria antes de
   construir mais.
2. ~~**Fase 6, partes 6.1 a 6.3.** O núcleo: registro, avisos e webhooks.~~
   Feitas.
3. **Partes 6.4 e 6.5**, conforme as escolas atendidas usem LMS ou WordPress.
4. **Webhooks de compra com entregas reais**, conforme houver conta em cada
   plataforma.
5. **Parte 6.6 e os complementos opcionais**, só com um cliente pedindo.
