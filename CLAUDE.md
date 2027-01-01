# CLAUDE.md — ANCAPSI

Contexto do projeto para o Claude (e humanos). Construído em conversa com
Ricardo (Peter Turguniev, canal ANCAPSU) entre ago-set/2026. Leia antes de
mexer em qualquer coisa.

## O que é

Automação completa de distribuição de conteúdo do canal ANCAPSU (notícias,
8–10 vídeos/dia) e canais associados. Um único script (`ancapsi.py`, ex-`loop_live.py`; o
projeto nasceu como "TV ANCAPSU", live 24/7, e virou o hub de distribuição) roda
24/7 num **VPS Windows** (8 vCPU/32 GB, caminho `C:\Git\ancapsi`) e faz:

1. **Live 24/7 no YouTube**: loop dos últimos 20 vídeos do ANCAPSU + canais
   convidados em posições fixas + shorts promocionais do Palácio Assombrado
   + "Classic do dia" (sorteio). Lower third dinâmico com relógio, barra
   AGORA e ticker de últimos vídeos/alerta de lançamento.
2. **X (Twitter)**: cada vídeo novo → post com vídeo (corte em 10 min com
   tela final "veja no YouTube, link no primeiro reply") + reply com link.
   Contas separadas por canal (convidados podem usar a conta principal).
3. **Instagram/TikTok/YouTube Shorts via Ayrshare**: versão vertical
   1080x1920 (layout: faixa superior com título 3 linhas + thumb grande,
   vídeo com 1/3 direito cortado, legenda re-queimada centrada, faixa
   inferior "Canal ANCAPSU"), corte em ~177 s, 1º comentário com link.
4. **Substack**: artigo por vídeo (IA reescreve a transcrição em 1ª pessoa,
   web-only no principal, COM e-mail nos convidados) + "Resumo do dia" às
   22h com e-mail, links inline para os artigos e arte com data carimbada.

**O foco é o YouTube** (Ricardo, 26/12/2026). Instagram, TikTok e X entram como
reforço da identidade digital: quando houver conflito entre as redes, vale o que
for melhor para o YouTube.

## Arquitetura (threads no ancapsi.py)

- **streamer** (thread principal): FFmpeg lê `playlist.txt` (concat, SEM
  -stream_loop) e transmite ao RTMP. Re-codifica quando `LOWER_THIRD=True`.
  Ao fim do ciclo/queda/playlist nova → religa retomando posição
  (`resume.json`, rotação da playlist). Watchdog: sem avanço >120 s religa.
  Prioridade de processo ACIMA do normal.
- **watcher** (detecção, a cada 300 s): lista canais (janela top-53 p/
  atravessar filas de members-only), detecta novos ("novo" = acima do
  primeiro id conhecido), dispara alerta no ticker na hora, enfileira jobs,
  poda arquivos (nunca os referenciados na playlist ativa/pendente,
  histerese top-23), sincroniza playlist/grade, agenda classic/resumo.
- **worker** (fila serial, PriorityQueue): downloads, Whisper, conversões e
  publicações. Prioridade 0 = vídeos novos/convidados/classic; 1 = shorts e
  reposições ("silent": sem alerta/sem repostar). Dedupe por chave; backoff
  progressivo de falhas (5→30 min) em `titles.json["fail"]`.
- **ticker**: escreve `ticker/alert/agora/data/hora.txt` (drawtext reload=1
  relê a cada frame). Escrita SEM rename e SEM truncar a zero (ver Lições).
- **short_repost** (thread independente, `SHORT_REPOST` no config): a cada
  600 s lista os 5 shorts mais recentes do Palácio Assombrado; short novo →
  baixa como está (sem legenda/corte) → X (`x_post_file`, texto = título,
  sem reply) + Ayrshare (instagram/facebook-reels/tiktok, legenda = título,
  desde 24/12/2026 o Palácio é um perfil da conta principal, com
  `ayrshare_profile_key`; a segunda conta foi cancelada. `ayrshare_api_key` só
  serve para OUTRA conta Ayrshare;
  `Profile-Key` só para perfis dentro da MESMA conta — API key de outra
  conta como Profile-Key dá 403). Estado em
  `titles.json["short_repost"]` {seen, posted}; na 1ª execução só registra
  os atuais. Trava `posted` antes de postar (envio único).
- **progress reader**: lê `-progress` do FFmpeg → posição de exibição →
  AGORA (com `AGORA_DELAY` p/ latência do YouTube) e retomada.

## Pipeline de um vídeo novo (canal principal)

download (yt-dlp+cookies, título/refs via .info.json UTF-8) → rejeita
vertical → transcrição faster-whisper `medium` (word timestamps, blocos ≤2
linhas/7 s, vocabulario.txt + correcoes.txt) → normalização FFmpeg (1080p30
CFR, corte 10 s finais, legenda queimada, banner 30 s com thumb+título) →
entra na playlist (restart com cooldown 90 s) → X → vertical/Ayrshare →
artigo Substack → registra p/ resumo do dia. `mark_posted` ANTES de postar
(máx. 1 tentativa histórica; últimos 300 ids em `titles.json["posted"]`).

## Roteiros por IA (`roteiros.py`, bloco `ROTEIROS`)

Primeira etapa do canal de teste feito por IA. O watcher chama
`detect_roteiros()` a cada ciclo; na hora, a geração roda em thread própria
(`roteiros`), para não atrasar a distribuição. Desde 24/12/2026 são 10 vídeos por
dia em horários espalhados (pedido do Ricardo); a tabela é dele (ver Horários), no
fuso de `CLOCK_UTC_OFFSET`: o relógio do servidor está 5 h atrás de Brasília. No
horário começa a escrita de UM roteiro, com pauta escolhida na hora, e para aí: o
resto espera o aval (ver Aprovação e produção). `hora`, `quantidade` e
`antecedencia`, ainda escritos no config.py do servidor, são ignorados. Etapas: listagem do Visão Libertária → escolha (1 + 3 reservas) → checagem com busca na web (dossiê com
VEREDITO) → rascunho → revisão contra os 9 roteiros anteriores → encurta até
2x se passar de `max_palavras` → `.md` + `.json` em `roteiros/<data>/` + fila de
revisão. O `.json` é a entrada das próximas etapas (voz, avatar, imagens).
`roteiros/estado.json` guarda a situação de cada horário (`dia.vagas`) e as URLs
usadas: queda da API retoma de onde parou, máx. 3 tentativas por horário, com 30
min de intervalo; o horário seguinte não espera. Horário com mais de `TOLERANCIA`
(60 min) de atraso é pulado de propósito, para religar o programa não gerar tudo
(e cobrar) de uma vez. `python ancapsi.py roteiros` faz um avulso.
Custo do Claude, medido em 23 e 24/12: US$ 0,96 a 2,55 por roteiro, uns 80% na
checagem, que relia todas as páginas a cada busca pelo preço cheio. A API só
guarda esses resultados em cache se o pedido tiver algum `cache_control`: não
tirar o de `checar()`. Lê 10 páginas de notícias (120, cerca de um dia).
Trava de arquivo impede loop e comando manual ao mesmo tempo. Se o layout do
site mudar, `extrair_noticias` devolve vazio e sai um ERRO. Ricardo quer
prints de cada passo: usar `self.p()`. O exemplo aprovado é longo de propósito
(ensina a voz); o tamanho vem do limite no pedido. O vídeo é um Short (até 3
min; alvo 2min30s), por isso `TETO_PALAVRAS` (440, com a chamada) vale mais que
o `max_palavras` do config.py: o do servidor tinha 600 escrito. Medido em
22/12/2026: a voz da Sibila fala ~2,75 palavras por segundo.
**O teto de palavras é estimativa; a garantia é `MAXIMO_SEGUNDOS` (175),
medido no áudio real** (pedido do Ricardo: sempre abaixo de 3 min). A narração
que passa é encurtada pelo Claude (`encurtar()`, só cortes, conferido por
`conferir_corte()`). No roteiro aprovado, o corte volta para a revisão
(`TextoLongo`); no comando `narracao.py narrar`, é refeita, até `MAX_NARRACOES`
(3), com o original em `--longo.txt`. Se ainda passar: ERRO, sem HeyGen (`gerar`/`preparar` recusam) e
sem envio. `montar` continua permitido, só para ver.

**Pergunta final**: desde 30/12/2026, a pedido do Ricardo, todo roteiro e todo post
do X termina em uma pergunta sobre o tema, para ter mais comentários; no roteiro, vem
depois o convite fixo `roteiros.CONVITE`. No X só a pergunta (escolha dele): o código
do algoritmo publicado em dezembro tira pontos de post marcado como isca de resposta. A IA escreve só a pergunta, específica do assunto; o programa
põe o convite (`com_convite()`). Post sem ela volta para a IA; roteiro sem ela vai
para a revisão com um aviso, e `conferir_corte()` não deixa o corte tirá-la. Ao texto
editado por ele nada disso é exigido. Os exemplos aprovados são anteriores à regra e
terminam sem pergunta.

## Horários (`agenda.py`, aba Horários da página)

Desde 29/12/2026: o Ricardo achava confuso ter horários espalhados pelo config.py.
Uma linha por conta do X e por apresentador, com quantos horários ele quiser (teto
de 24 por linha, 15 min entre dois, vídeos até 23:30). É a hora de GERAR; publicar
depende do aval. Fica no `revisao.db` (nota `agenda`). Até ele salvar a primeira
vez, valem `contas/*/config.json` e os blocos do config.py; depois, **só a tabela**:
mudar `horarios` ou `FRIDA["enabled"]` no config.py não tem mais efeito. As linhas
são independentes: Sibila e Frida às 12:00 dão dois roteiros. Cada horário guarda
quando foi incluído, para não gerar (e cobrar) na hora um que já passou no dia.
Apresentador sem voz ou avatar não gera, com aviso na tabela. Vaga do dia em
`estado.json`: "12:00" (Sibila) ou "12:00 frida". Resumo do dia, classic e
replicação de shorts continuam no config.py.

## Aprovação e produção (`producao.py`)

Desde 29/12/2026, a pedido do Ricardo: **todo roteiro passa pela página de
revisão, e nada é narrado nem pago antes**. `pedir_aval()` põe na fila o texto
exato que vai ser falado (já adaptado para a voz), o título que vai para o
YouTube, o que conferir e as fontes. Aprovado, a thread `producao` narra, faz o
vídeo e o envia **público** direto (escolha dele: já revisou o texto), sem esperar
horário; um por vez. Sem decisão em 72 h, descarta. Sem a página, nenhum roteiro é
gerado. Regras que não devem afrouxar: o que vai ao ar é o texto aprovado, e
qualquer corte volta para ele; público só por `producao.py`, os comandos continuam
não listados. A data da chamada é trocada pela do dia da gravação
(`trocar_data()`, `gravado_em` no `.json`). Falha vira "erro" com o motivo, e
"Tentar de novo" continua de onde parou; se o programa cair, retoma sozinho.
Depois que o envio começa (`dados.enviando`), o texto trava e o vídeo não é
refeito, para não ir em dobro. A capa entra depois que o YouTube processa; se
faltar, o programa tenta por um dia. Travas separadas: `TRAVA_FILE` para escrever
roteiros, `PRODUCAO_FILE` para voz, vídeo e envio (programa e comandos).

## Narração (`narracao.py`, bloco `NARRACAO`)

Segunda etapa do canal de teste, chamada por `producao.py`. A adaptação para a
voz (`texto()`) é feita antes, ao pedir o aval. O roteiro é sempre escrito para o
Peter; voz com `genero: "f"` ou `apresentacao` passa por `adaptar()` (Claude),
e `conferir_adaptacao()` recusa se números ou marcações mudarem ou se mais de
25% do texto for trocado. Assim o mesmo roteiro pode ser comparado em várias
vozes. A chamada (apresentação, data, quem sugeriu) é texto fixo:
`montar_chamada()` monta e a IA só marca o lugar com [CHAMADA]; a de cada voz
troca a do Peter. Desde 23/12/2026 ela termina no nome
de quem sugeriu: agradecimentos e pedido de like falado saíram porque tomam
tempo demais em vídeo curto (pedido do Ricardo); o like é um balão na tela (ver
Vídeo), e os pedidos à IA proíbem like falado. O ancap.si (domínio novo do
Ricardo) só é citado quando a sugestão não tem autor. A coleta de notícias continua em visaolibertaria.com (`fonte_url`). Grafias para a fala (ANCAPSÍ, "ancap ponto sí", Píter)
ficam em `PRONUNCIA` e só valem no áudio. É o caminho para nome lido errado: o
`eleven_multilingual_v2` não aceita marcação fonética (documentação, 12/2026).
Mudar a lista refaz (e cobra) voz e avatar de vídeo que ainda não foi enviado. A voz é opcional (pedido do Ricardo): o
padrão do código é `masculina`, mas o config usa `feminina`, que o vídeo exige.
A narradora é a Sibila Delfos, do canal ANCAPSI (escolha dele, 22/12/2026).
Saída em `roteiros/<data>/audio/` (subpasta de propósito: `roteiros_recentes`
lê todo `<data>/*.json`). O `.txt` manda: se existe, é ele que é falado. O
`.json` traz o tempo de cada palavra e de cada [NA TELA], para as próximas
etapas. As vozes "Default" do ElevenLabs acabam em 31/12/2026: usar vozes da
biblioteca (exigem plano pago na API) ou clone.

## Vídeo (`video.py`, bloco `VIDEO`)

Terceira etapa do canal de teste: áudio da narração → avatar no HeyGen (API v3)
→ montagem. O avatar é a parte cara, então a Sibila só aparece no gancho, na
chamada, no encerramento e nos parágrafos de opinião (o Claude ordena, o
programa enche até `fracao`; a opinião mais forte entra sempre). Ela também
fica na tela de 3,5 a 8 s depois da chamada (`corte_like()`, até uma pausa da
fala), para o balão "Deixe o seu like!" (`balao_like()`, desenhado no próprio
.ass, 4 s, sem parar a fala). Se a chamada ainda falar em "like", o balão não
entra; planos de vídeo antigos, sem a chave `like`, continuam sem ele. Os trechos dela
vão num áudio só e o vídeo que volta é recortado; o som final é sempre o MP3
original. Cortes em quadros inteiros, para imagem e som não se afastarem. O
resto é a manchete com crédito e legendas (.ass; `desfazer_pronuncia` volta a
grafia normal). Formato VERTICAL, 1080x1920 (escolha do Ricardo, 22/12/2026, para
o vídeo sair como Short e diferenciar do canal principal): a Sibila ocupa a tela
toda; nas outras cenas, manchete em cima, imagem na janela `JANELA_L` x
`JANELA_A` e legenda embaixo. Abaixo de y ~1530 e na borda direita o YouTube
cobre com título e botões: não pôr nada ali. O pedido ao HeyGen vai com
`aspect_ratio` 9:16 e `fit` cover; com a foto 4:5 antiga, sem isso voltavam faixas
claras em volta. Avatar pago antes, em 16:9, continua valendo: `animar()` aceita
a chave antiga e a montagem recorta o meio, um pouco menos nítido. Desde 22/12/2026 usamos o visual "Sibila Delfos in the office" (`0feed477…`,
1536x2752), o mesmo do vídeo do frigorífico; o anterior (`3c71241e…`, 4:5) tem
fundo cinza liso. O cenário faz parte do visual ("look") do avatar: para mudar o fundo, troca-se o
`avatar_id` por outro visual do mesmo grupo (`video.py visuais` lista os IDs e
baixa as fotos; `teste --avatar ID` experimenta). Não usamos `background` nem
`remove_background`: recorte de cabelo solto deixa halo, e a documentação não
garante o recorte em avatar de foto. Trocar o `avatar_id` muda a chave do pedido:
o vídeo já pago é refeito e cobrado se rodar `gerar`. `automatico: False` impede que o roteiro aprovado vire vídeo (nada é pago). `<base>.json` guarda trechos e `video_id`: cair e rodar de novo retoma
o pedido, e a Idempotency-Key evita cobrança dupla. O plano Pro do site NÃO cobre
a API (saldo à parte); quem quiser usar os créditos do plano faz `preparar` →
site → `montar`.

## Imagens (`imagens.py`, bloco `IMAGENS`)

Chamado por `Produtor.montar()`: divide os trechos sem a Sibila em cenas de ~7 s
(fim de frase), o Claude planeja as buscas (usa as marcações [NA TELA]), depois
OLHA as miniaturas e escolhe ou recusa. Fontes: página da notícia fotografada
pelo Edge/Chrome do servidor em modo headless, Wikimedia Commons, Openverse e
ilustração do Gemini. Regras que não devem afrouxar: do Commons só PD/CC0/CC BY
(BY-SA pode obrigar o vídeo a ter a mesma licença); IA só faz desenho (a exceção é o
fundo da capa, ver Capa), com rótulo na tela, e `nome_proprio()` recusa pedido que cite alguém, porque pessoa
real em cena inventada não cabe em canal de notícias; foto de pessoa é
conferida pela legenda, não pelo rosto. Cena sem imagem fica com a manchete, e
montagem que falhar com as imagens é refeita sem elas. O `--imagens.json` tem
`creditos`, que o envio ao YouTube põe na descrição (CC BY exige). Arquivo com
tamanho diferente do gravado = trocado à mão, perde o crédito antigo. A API de
imagem do ElevenLabs exige o plano Pro; ele tem o Creator, por isso o Gemini.
Banco de fotos: o Pexels parou de dar chaves (12/2026); Pixabay e Unsplash
pedem uso humano, não automático, e o Pixabay ainda veta contexto político;
por isso o Openverse. Chave com e-mail não confirmado vale igual a anônimo: 10
buscas/dia por IP, então o programa usa 1 por vídeo. A confirmação deles falha
às vezes ("Invalid verification code", issue 5613 do WordPress/openverse).
O Commons responde "Search is currently too busy" com frequência (servidor de
nuvem): não é defeito, é `Ocupado`. O programa espera, tenta a categoria de mesmo
nome (não passa pelo buscador) e repete no fim, por até `PACIENCIA`; antes
desistia na 2ª recusa, e o 1º vídeo real saiu com imagem em 3 de 14 cenas. Ele
também procura as fotos genéricas que o Openverse não vai procurar. O plano
grátis do Gemini tem cota zero para imagens: HTTP 429 = falta faturamento.
Jornal fechado para assinantes: `_cartao()` monta a tela com o título público
(og:title). O Ricardo assina os jornais, mas não usamos o login dele: os termos
do O Globo (12.2 e 15.2) proíbem acesso automatizado e publicação.
A página é fotografada em 540 px com escala 2 (layout de celular, letra legível)
e cortada no alto, o que também tira avisos de cookies do rodapé.
Foto da página (`pagina.py`): comanda o navegador por DevTools (WebSocket próprio,
sem biblioteca), acha a manchete e fotografa a partir dela, porque muitos jornais
põem propaganda e menu antes. Manchete ausente ou coberta por aviso = página
descartada, entra o cartão. Também é descartada a página com HTTP de erro ou sem
título parecido com o público: em 23/12/2026 o erro 522 do Poder360 e a
verificação de robô da Revista Oeste passaram por matéria. Não esconder avisos nem disfarçar o navegador. O
Brave, se instalado, vai primeiro e bloqueia propaganda; o perfil dele é fixo
(`brave_perfil/`), porque as listas de bloqueio são baixadas para lá depois de
abrir. Notícia abre primeiro sem JavaScript (ideia do Ricardo: evita promoções e
avisos) e depois com ele, se faltar manchete ou foto; redes sociais, só com ele e
no Edge/Chrome primeiro. Só o alto da matéria vai para a tela. Testar sem gastar: `python imagens.py pagina <link>`.
O movimento anda 1 ponto a cada 2 quadros em yuv444: outro passo treme.

## Envio ao YouTube (`envio.py`, bloco `YOUTUBE`)

Última etapa do canal de teste, que é o **@ancap_si** (não confundir com o
principal, @ancap_su). `conferir_canal()` compara o @ da autorização com
`YOUTUBE["canal"]` antes de todo envio e recusa qualquer outro. Sempre com
`containsSyntheticMedia`. Público só com `publico=True`, que só o `producao.py`
passa, para roteiro aprovado; pelos comandos, não listado. Os escopos (upload +
leitura) não permitem editar depois. `<base>--youtube.json` guarda título, frase
da capa, id e a sessão do envio, gravada ANTES dos bytes: cair no meio retoma e
não duplica. `--imagens.json` → `creditos` entra na descrição (licença CC BY);
ilegível = não envia. `refeito()`: se o .mp4 mudou depois do
envio, `enviar` não toca no vídeo antigo e mostra o comando com `--de-novo`;
`redes.py` também não publica esse arquivo, porque o aval foi para o antigo.
Thumbnail vertical, 1080x1920, colocada só DEPOIS de o
YouTube processar: antes disso ela pode não pegar em Short (documentação de
thumbnails.set). Se demorar mais de 30 min, rodar `envio.py enviar` de novo põe
só a thumbnail. Regras do Google conferidas em 12/2026: desde 02/11/2026
projeto não verificado não trava mais o vídeo como privado; 100 envios/dia;
autorização de projeto "External" em teste vence em 7 dias. Token em
`youtube_token.json`, só no servidor. Se a cadeia parar no meio (HeyGen fora do
ar), "Tentar de novo" na página continua de onde parou.

## Capa (`capas.py`)

Desde 26/12/2026, a pedido do Ricardo: um espectador reclamou que os vídeos tinham
todos a mesma cara, e o YouTube não mostra quais Shorts já foram vistos. A capa
tem fundo realista do tema (Gemini, `IMAGENS["modelo_capa"]`, US$ 0,067 cada, até 3
tentativas, cada uma com outra cena), a apresentadora recortada e grande de um lado (o fundo pede o tema do
outro), faixa com assunto e data, e a frase. A cor vem do assunto: `ASSUNTOS` tem
as 9 categorias e cores do canal principal, com os códigos exatos do Ricardo. Letra
escura na faixa, porque os tons são claros. A frase fica a `PE` pontos do pé da
capa; o Instagram corta a capa em 3:4 na página do perfil, por isso a dele e a do
TikTok são outro arquivo, `--capa-redes.jpg`, com a frase mais alta (`PE_REDES`).
Capa trocada à mão vale para todos. `YCbCr Matrix: None` no .ass é
obrigatório: sem ele o FFmpeg do servidor desbota as cores. O
Claude escolhe assunto, fundo e expressão vendo as 9 capas anteriores, para não
repetir; fica em `visual`, no `--youtube.json`. Fotos em `fotos/sibila/`,
`fotos/frida/` e `fotos/peter/`, só no servidor: PNG transparente, nome = expressão
(`indignada-2.png` é outra da mesma). O tamanho dela na capa
vem da largura da cabeça (`CABECA`), para o rosto ter destaque em qualquer foto;
ao mudar o desenho, somar 1 em `DESENHO`, e `preparar N` refaz a capa com o mesmo
fundo, sem pagar outro. Sem foto, ou com fundo opaco: quadro do vídeo,
e o Gemini não é chamado. **O tema tem de aparecer na capa pronta** (pedido do
Ricardo): o Claude confere a capa montada, não o fundo solto, porque o objeto pode
ficar atrás dela. A imagem ocupa todo o fundo, sem moldura nem colagem (pedido
dele): na 1ª capa real o Gemini desenhou uma foto pequena num canto, porque o
pedido falava em "quarto" da tela. Se o Gemini falhar ou for recusado, o Claude escolhe entre as
imagens que o vídeo já usa, com o crédito na capa. Só sem nenhuma delas fica a cor
do assunto: sai ERRO, o aviso de aprovação diz, e a próxima rodada tenta de novo.
Erro de programa: a capa antiga (`capa_ass`). Esta é a única imagem realista de IA permitida, e sem afrouxar:
nada de pessoas, marcas, texto ou encenação do fato; o Claude confere, e o rótulo
"Fundo: imagem de IA" fica na capa. Vídeos sem `visual` guardam a capa antiga;
`envio.py preparar N --nova-capa` refaz frase e visual sem mudar o título, e o
próximo `enviar` a coloca no vídeo. A capa não aparece no feed de Shorts, só na
página do canal, na busca e em listas: a abertura do vídeo continua igual.

## Frida Luxemburgo (`apresentadoras.py`, bloco `FRIDA`)

Segunda apresentadora, pedida pelo Ricardo em 25/12/2026: sátira. Militante
socialista que elogia o governo Lula; o elogio exagerado é a crítica. Nasce
sem horários, que são da tabela (ver Horários), e não gera sem `voice_id` e
`avatar_id`. `python ancapsi.py roteiros frida` faz um avulso, mesmo desligada; sem
`voice_id`, só o texto. A marca é `"apresentadora": "frida"` no `.json` do
roteiro: narração, vídeo, envio e redes escolhem voz, avatar, nome e avisos por
ela, e os arquivos terminam em `--frida`. Roteiro sem a marca é da Sibila. Sem o
avatar dela, o vídeo dá erro: nunca sai com o rosto da Sibila. O texto nasce na
voz dela e não passa por `adaptar()`. Pedidos próprios (`REGRAS_FRIDA`,
`REGRAS_ESCOLHA_FRIDA`); o exemplo aprovado por ele é `roteiros_frida.md`. Regra
que não deve afrouxar: fatos e falas de pessoas reais são verdadeiros, o exagero
fica só na opinião dela; nada de tragédia. SEM selo de sátira na tela, decisão
dele (a piada perde a graça); o aviso (`aviso_satira`) vai logo no começo da
descrição do YouTube e da legenda do Instagram e do TikTok, e nunca é cortado:
só os créditos têm versão curta. No X vai só o título, como nos da Sibila.

## Peter Turguniev (`apresentadoras.py`, bloco `PETER`)

Terceiro apresentador, pedido em 26/12/2026: o avatar do próprio Ricardo, para
ver a reação do público. Começou com 15:00 e 19:00 (escolha
dele), dentro dos 10 vídeos por dia; hoje os horários são da tabela. Só gera com
`voice_id` e `avatar_id`. O texto usa as regras da Sibila
(`REGRAS_ESCRITA` já é a voz do Peter) e não passa por `adaptar()`; a revisão
contra repetição junta os roteiros dos dois. O aviso de IA é próprio (`aviso_ia`),
porque o público conhece o Ricardo de verdade. A voz tem de ser do ElevenLabs: a
do HeyGen não serve, porque o programa manda o áudio pronto. Na capa, `cabeca`
(360) é menor que `CABECA`, que conta o cabelo solto da Sibila. Os pedidos ao
Claude falam em "quem apresenta", para servir aos três. Novo apresentador = nova
entrada em `apresentadoras.PADROES` + bloco no config.py com o mesmo nome em
maiúsculas. `video.py avatares` lista os IDs da conta do HeyGen.

## Redes da Sibila (`redes.py`, bloco `REDES`)

Instagram e TikTok pela Ayrshare, num perfil só do ANCAPSI (escolha do
Ricardo, 22/12/2026); X direto, desde 25/12/2026 (ver abaixo). O aval é o
vídeo estar público no YouTube (hoje ele já entra assim): o watcher
chama `detect_redes()` a cada ciclo, em thread própria, que lê a situação com a
autorização do `envio.py`. Só valem vídeos enviados depois de ligar
(`roteiros/redes_inicio.json`) e há menos de 7 dias. NUNCA chamar a Ayrshare sem
`Profile-Key` aqui: ela cairia no perfil principal. `conferir_contas()` recusa
chave vazia ou igual à do canal principal, @ diferente do de `contas` e @ igual
ao do perfil principal; rede ainda não ligada só é pulada. Não reaproveita `ayrshare_post()` de propósito: aquela
função cai no perfil principal quando falta a chave. Uma chamada por rede;
`<base>--redes.json` grava "enviando" ANTES do pedido, e resposta perdida não é
repetida sozinha (só com `--de-novo`). Vai com `isAIGenerated` nas três redes; o
rótulo não pode ser posto depois. Créditos das fotos entram no texto do
Instagram e do TikTok; no X vai só o título (o crédito já aparece na tela).
Se passarem dos 2.200 caracteres, `creditos()` encurta em dois passos: autor,
licença e link de cada foto; depois só autor e licença, com o link do vídeo no
YouTube, cuja descrição tem a lista completa. Autor e licença nunca saem. Até
25/12/2026 isso era erro e, como parava a rodada, um vídeo segurava todos os
outros, nas três redes; hoje `verificar()` segue para o próximo.
Posts por conta em 24 h: Instagram 50, TikTok uns 15 (varia por conta e soma tudo
que sai pela API; o canal principal já bateu nele): 10 por dia cabem.
Limites conferidos em 12/2026: Instagram 15 min, TikTok 10 min, X 20 min
sem Premium (6 h com).
**X direto (`x_direto.py`)**: a ligação do X pela Ayrshare dava erro, e ela
exigia de qualquer forma um app próprio com créditos. É OAuth 2.0 com PKCE,
porque app criado a partir de 01/12/2026 não tem OAuth 1.0a. `redes.py autorizar`
(uma vez) grava `x_token.json`, só no servidor; a Callback URL do app tem de ser
igual a `VOLTA`. O código da volta vale 30 s: é trocado na hora, sem esperar o
Enter. O acesso dura 2 h; a chave de renovação (~6 meses) só vale uma vez, por
isso é gravada antes do uso e há trava entre processos. Trava de conta: o @ e o
número da conta ficam no token e são comparados com `contas["x"]` e com o número
no início do `X_ACCESS_TOKEN` do canal principal, sem gastar crédito. O post vai com
`made_with_ai`. SEM capa: com `preview_media_id` o X respondeu 503
nas duas tentativas de 26/12/2026 (o vídeo não saiu) e aceitou o mesmo vídeo sem
ela; não há causa documentada. Em 5xx, `postar()` procura o texto na conta
(US$ 0,001 por post lido) e só repete, até 3 vezes, se ele não estiver lá. A `Idempotency-Key` vai
junto, mas o X não a garante para todo app. Se nem a conferência funcionar, fica
"enviando" e não repete; `--de-novo` procura na conta antes de publicar.
O X vai antes da Ayrshare, e erro de um lado não segura o outro. `x_premium`,
se ainda estiver no config.py, é ignorado. `publicar N --rede x --de-novo`
publica os pulados.
**O X desliga o OAuth 1.0a em 31/03/2027** (docs.x.com, conferido em
25/12/2026; a data já mudou duas vezes): até lá o canal principal, os
convidados e o `short_repost`, que postam com tweepy OAuth 1.0a, precisam migrar.

## Posts no X com revisão (`posts.py`, `fila.py`, `revisao.py`, blocos `POSTS` e `REVISAO`)

Desde 29/12/2026: veio do projeto safesrcbot, que rodava no GitHub Actions e
falhava sem controle (motivo do Ricardo). Quatro contas do X, todas Premium:
@ancapsu, @mundoemrevo, @palacioassombra e @ralbuque (pasta `safesrc`). Cada
pasta em `contas/` tem `config.json`, `prompt.md` (linha editorial, ajustada com
ele várias vezes) e `historico_inicial.json` (posts do projeto antigo, para não
repetir, e as edições dele). NASCE DESLIGADO.

**Tudo passa por ele, inclusive @ralbuque, que antes publicava sozinha.** Não
existe modo automático, de propósito: conteúdo político por IA sem revisão traz
risco de desinformação e de suspensão das contas. O horário é só o de gerar
(tolerância de 4 h, 3 tentativas): aprovou, publica na hora,
com um toque só e sem pergunta, como o reprovar (pedido dele, 29/12/2026); sem decisão em 72 h,
descarta (pedido dele). Regras que não devem afrouxar: fato só com fonte lida
(`fonte_url`), que aparece na revisão; nada de respostas, seguir ou curtir
automáticos; as contas não se citam; charge sempre desenho, com o carimbo de IA.
`verificar()` confere o texto da IA; ao dele só se exige não estar vazio nem
passar de `max_caracteres`. Sem o limite de 280 (pedido dele): `tamanho` orienta
a IA, e o teto é 25.000. As 12 últimas correções dele vão no pedido, para ele
editar cada vez menos. `trocas` força as grafias ucranianas.

`revisao.db` (SQLite, só no servidor) é a fila, com situação e `versao`: decisão
em página desatualizada dá conflito. `tipo` é `post` ou `roteiro` (ver Aprovação e
produção).

X: `x_direto.py`, uma autorização por conta em `x_tokens/`, com o app do bloco
`REDES`. O @ autorizado tem de ser o `usuario_x` da pasta. Erro que pode ter
publicado começa com `DUVIDA`: o texto fica travado e "Tentar de novo" procura na
conta antes; falha anterior ao envio nunca leva essa marca. Autorizar como administrador
deixou os arquivos de `x_tokens/` sem escrita para o usuário do programa
(29/12/2026): `conferir_escrita()` testa na partida e antes de renovar, porque
renovar sem poder gravar perderia a autorização. Post longo volta da API cortado em `text`; o inteiro vem em
`note_tweet`. `made_with_ai` é só para mídia (documentação do X).

Página em ancapsuper.com, sem subdomínio (escolha dele): o servidor atende só em
127.0.0.1; Cloudflare Tunnel + Access põem na
internet com código por e-mail. `Porteiro` confere de novo assinatura, `aud`,
emissor, validade e e-mail em todo pedido: não criar atalho sem isso. POST exige
`Origin` e `X-Revisao`. Na página, tudo entra como texto (`el()`), nunca HTML,
porque os títulos vêm da internet. Sem a página, nada é gerado. Sem
segunda pergunta, a lista não pode mudar de lugar sob o dedo: clique duplo chegou a
aprovar o post de baixo no teste. `botao()` ignora clique duplo e toque até 0,6 s
depois de redesenhar, e os botões ficam no lugar até a resposta.

## Revisão do que o Ricardo edita (`corretor.py`)

Desde 30/12/2026, a pedido dele, para posts e roteiros (texto e título do vídeo).
Ao aprovar um texto que ele mudou, o Claude (o modelo do bloco `ROTEIROS`) procura
erros de português e de sentido. Sem erro, a aprovação segue no mesmo toque. Com
erro, o item volta para a página com as trocas à mostra e "Desfazer" em cada uma,
porque só sai o texto que ele aprovou: não aplicar correção sem mostrar. "Salvar"
não revisa. A IA devolve trocas pequenas, nunca o texto reescrito, e o programa as
aplica; a que mexe em número, link, @ ou [NA TELA], ou muda palavras demais, vira
pergunta e não altera nada. `dados.revisao`: `aceitos` (textos que ele já viu e
aprova sem nova revisão) e `vistas` (sugestões já mostradas, que não voltam).
Falha ou demora da IA (`LIMITE`, 75 s, por causa da Cloudflare) avisa uma vez e o
toque seguinte publica. Texto não editado, corte do programa por tempo, vídeo já em
envio e post que pode ter saído não passam por aqui.

## Autenticações (tudo no config.py, fora do Git)

- **YouTube (leitura)**: `cookies.txt` de conta secundária NÃO-membro (para
  members-only falhar até virar público — comportamento desejado).
- **X**: OAuth 1.0a (4 chaves por conta), tweepy; >2 min exige
  `amplify_video` (conta Premium); limite da conta 10 min (fallback lê o
  limite do erro). Pay-per-use: post ~US$0,015; com link ~US$0,20 (por isso
  link vai no reply).
- **Ayrshare**: API key + `AYRSHARE_PROFILE_KEY` (as contas do ANCAPSU ficam
  num perfil da conta Business; o cabeçalho `Profile-Key` vai em todas as
  chamadas); YouTube em chamada SEPARADA de instagram/tiktok
  (título ≤80 chars, a Ayrshare anexa #Shorts; visibility public!).
  Com `Profile-Key`, o POST /post responde dentro da lista `posts`; sem ele, no
  primeiro nível. Ler sempre com `ayr_resposta.ler()`, que aceita os dois: até
  24/12/2026 o programa só lia o primeiro nível, e o canal principal ficou sem o
  1º comentário e com erros registrados como "publicado". Só conta como publicada
  a rede que vier em `postIds` com "success".
  Comentário TikTok falha (restrição da plataforma) — aviso esperado.
- **Substack**: cookie `substack.sid` (login/senha cai em captcha no VPS).
  Cliente próprio: POST /api/v1/drafts (ProseMirror; links via marks),
  /prepublish, /publish {send}; imagem via /api/v1/image (URL ou data URI).
- **Anthropic**: `ANTHROPIC_API_KEY`, modelo padrão claude-haiku-4-5.

## Estado em disco (gitignored)

`titles.json` = ordem/títulos, shorts, guests {slug:{id,title}}, posted,
skip (verticais banidos), fail (backoff), digest_pending/date,
classic_pick/hist, age (restrição de idade), ayr_sent. `schedule.json`(+_new) = grade do AGORA
(durações frame-exatas via contagem de pacotes). `durations.json` cache.
`resume.json` ponto de retomada (âncora sempre em item ÚNICO — vinhetas
repetem). `playlist.txt`(+_new): troca só com FFmpeg parado (lock Windows).
`log.txt` (rotação 5 MB).
`acervo/<canal>/<id>.json` = título, transcrição e referências de cada vídeo
processado (canal principal em `principal/`), gravado logo após o Whisper;
base de exemplos para o gerador de roteiros. Só texto, teto `ACERVO_MAX_MB`
(500), apaga os mais antigos. Depende de `BURN_SUBTITLES=True`.

## Lições aprendidas (NÃO reaprender do jeito difícil)

- **Windows + arquivos**: não renomear sobre arquivo aberto pelo FFmpeg
  (playlist → troca com processo parado; ticker → escrita direta r+b sem
  truncar a zero, "vazio" = "\n"; CreateFileMapping falha com 0 bytes).
  Apagar com `safe_unlink` (WinError 32).
- **-stream_loop -1 + concat**: loopava só o PRIMEIRO arquivo. Nunca
  reintroduzir; o ciclo religa a cada volta (e ressincroniza o AGORA).
- **Encoding**: título NUNCA do stdout do yt-dlp.exe (cp1252) — sempre do
  .info.json. PYTHONUTF8 não afeta exe congelado.
- **Anti-realimentação**: shorts verticais do próprio canal viravam "vídeo
  novo" (o corte em 180 s cravados virou 3:01 → vídeo comum → loop de
  repostagem com #Shorts acumulando). Proteções: corte 177 s, skip de
  verticais na detecção E no download, registro posted, envio único Ayrshare.
- **Fila members-only**: até 26 agendados já ocuparam o topo da listagem —
  janela de 53, ciclo = 20 mais recentes DISPONÍVEIS, backoff de falhas.
- **CPU**: transcrição medium + normalização + live re-codificando saturou
  4 vCPU e derrubou a live (40 min de stall → -10053). Prioridades de
  processo + WHISPER_THREADS=2 + watchdog. FFmpeg órfão após Ctrl+C:
  kill_stream no finally; se suspeitar, `taskkill /IM ffmpeg.exe /F`.
- **drawtext**: altura da caixa varia com o texto → "Áp" invisível atrás do
  badge normaliza; multilinha do FFmpeg 9 espaça demais → uma drawtext por
  linha com y explícito; %{localtime} tem escaping frágil → relógio via
  arquivos data.txt/hora.txt (fuso convertido em Python, UTC-3 fixo).
- **Clique na janela do console**: a Edição Rápida do Windows inicia uma
  seleção e todo `print()` para até alguém apertar uma tecla. Em 23/12/2026
  worker e watcher pararam juntos por 2h38 e voltaram no mesmo segundo (causa
  mais provável). Por isso só a thread `console` escreve na janela: usar
  `log()` ou `console()`, nunca `print()` nas threads do programa. O FFmpeg da
  live ainda escreve direto nela; se parar, o watchdog religa.
- **Não-monotonic DTS / "Failed to update header"**: ruído benigno.
- **Instagram**: não mencionar "veja no YouTube" NA IMAGEM (algoritmo pune);
  Reels >3 min não recomendados a não-seguidores (daí o corte 177 s).
- **Artigo truncado em ~2.000 palavras**: era `max_tokens=3500` + transcrição
  cortada em 24k chars. Agora `ARTICLE_MAX_TOKENS=16000` /
  `ARTICLE_MAX_CHARS=150000` e aviso no log quando `stop_reason=max_tokens`.
- **Título do artigo** = literal do vídeo, só caixa normalizada pela IA
  (validação: mesmas palavras ou usa o original).
- **Vídeo com restrição de idade** ("Sign in to confirm your age", 01/01/2027):
  sem conta com idade verificada no `cookies.txt` o YouTube não libera, e repetir
  não adianta. Em todo download e consulta, `ignore_age()` avisa uma vez, anota em
  `titles.json["age"]` e `is_skipped()` impede nova tentativa (pedido do Ricardo:
  apontar o erro e deixar para lá). No Classic sai só no log, sem ERRO, e outro é
  sorteado no mesmo dia. `publicar <id>` tira o vídeo da lista e tenta de novo.

## Alertas (`ALERTS` no config)

`log()` de linha "ERRO…"/"ALERTA…" → `notify()` por e-mail (SMTP, senha de
app do Gmail) e/ou Telegram, com dedupe por tipo de erro (`_alert_key`,
cooldown 6 h). `health_check()` no watcher: `titles.json["last_ok"]`
{video, article}; vídeo processado há >36 h depois do último artigo →
"ALERTA: Substack sem artigo" (típico de `substack.sid` expirado — o cookie
dura alguns meses). `python ancapsi.py alerta` manda um teste.
**Script morto não alerta**: em dez/2026 o processo ficou 8 dias parado
(13→21/12) sem ninguém notar. Por isso: `heartbeat()` pinga
`ALERTS["heartbeat_url"]` (healthchecks.io) a cada ciclo do watcher, e
`run_loop.bat` religa o script se ele cair (agendar na inicialização do VPS
pelo Agendador de Tarefas, "executar esteja o usuário conectado ou não").

## Modo sem live (`LIVE_ENABLED = False`)

Desliga só a transmissão: `streamer`/`ticker` não sobem, `STREAM_KEY` pode
ficar vazio, nada de vídeo antigo é baixado para encher o ciclo (sem
backfill), promo/playlist ficam parados. Continuam: detecção de
vídeos novos (`detect_main`, ver abaixo),
download+legenda+normalização (o X e a vertical dependem do .ts/.mp4), X,
Ayrshare, Substack e resumo, convidados E classic do dia (ambos postam no X
e o classic/convidados no Substack), replicação de shorts. Todo o código da live fica
intacto para religar com `True`.

**Como decide o que é novo (`detect_main`)**: consulta cada vídeo da listagem
uma vez e guarda em `titles.json["main"]["status"]`: `locked` (exclusivo para
membros, reconsulta com recuo), `new` (a distribuir; sobrevive a reinício e
falhas), `sent` (gravado ANTES de postar) ou `old`. Vira `new` se ficou público
depois de `main.since` (1º início desta versão) e há menos de
`NEW_MAX_AGE_HOURS` (24), ou se foi visto `locked` nas últimas 24 h. NÃO usar
posição na listagem nem `posted` aqui: até 22/12/2026 usava, e o vídeo
exclusivo, que aparece na lista horas antes de abrir, já contava como conhecido
ou postado; quando abria, era ignorado ou saía como "reposição de vídeo
antigo". Vídeo público desde o início também se perdia: (a) reinício ou falha no
download o deixavam em `order`, logo "conhecido"; (b) uma leitura falha do
`titles.json` parecia "1ª execução" e marcava os 20 do topo como postados,
inclusive o que estava sendo transcrito. Por isso `_load_titles` insiste e, se
não conseguir ler, levanta erro em vez de devolver estado vazio. Com a live ligada, a lógica antiga continua valendo.
`python ancapsi.py publicar <id ou link>` distribui um vídeo que ficou para
trás: anota em `publicar.txt`, e o programa em execução processa do zero
(recusa os `sent`; os publicados por versões anteriores ele não reconhece).

**Recuperar atrasados**: `python ancapsi.py recuperar <id do 1º vídeo> [quantos]`
põe em `titles.json["recover"]` todos os vídeos dali até hoje que não estão
`sent`. Só Substack (baixa o áudio, transcreve, publica), sem e-mail, fora do
resumo do dia, com a data original; prioridade 3, atrás de tudo. Data
retroativa: publicar com `send:false`, `PUT /drafts/{id} {post_date}` e
republicar com `send:false`; a API não é documentada, então o código confere a
data no post público e PARA a recuperação se ela não pegar.

## Operação

Deploy: commit/push aqui → `git pull` no VPS → reiniciar o script
(`run_loop.bat`, que chama o Python312 com `ancapsi.py`; usar SEMPRE o Python312 — há
um 3.9 fantasma na máquina). Na partida, conferir a linha "Integrações:"
(mostra ON/OFF de X/Ayrshare/Substack/convidados/classic/promo). Config
nova tem default — basta acrescentar linhas ao config.py do VPS. Vinhetas
(.mp4 na pasta) reconvertem sozinhas quando o arquivo muda; `bumper.ts` etc.
são derivados. NÃO renomear "name" de canais convidados (muda o slug e
repostaria — migração manual se precisar).

## Pendências / futuro

- **Rumble**: API oficial simple-upload (thumbnail + srt!) — aguarda token
  via bd@rumble.com. Integração pequena no worker quando chegar.
- **Projeto separado**: legado do Mundo em Revolução → Substack (~2.000
  vídeos, 1/dia de guerra). Plano: transcrever no PC Windows com RTX 4090
  do Ricardo (no Brasil, disponível fim do mês); testar retrodatação de
  posts via API (UI permite; senão, gerar export WordPress e importar).
  Repositório próprio quando começar.
- **Bilibili**: em observação (expansão no Brasil); upload via biliup se
  vingar. **Ayrshare comentário TikTok**: limitação da plataforma.
- Substack dos convidados (MeR/Safesrc): blocos "substack" por canal no
  GUEST_CHANNELS — Ricardo ativa quando quiser.

## Estilo de trabalho combinado

Merges: desde 22/12/2026 o Ricardo autorizou fazer todos sem perguntar, com o
trabalho pronto e testado. Depois, avisar que é hora do `git pull` no servidor.
Manter este arquivo atualizado em cada PR, sem chaves nem dados pessoais.

Respostas e commits em pt-BR. Mudanças pequenas e incrementais, sempre com
`python -m py_compile` e testes de lógica/render no sandbox antes de
entregar; frames de vídeo verificados visualmente. Erros novos: pedir o
trecho do log.txt. O Ricardo edita config.py direto no VPS; código só via
git. Custos de API importam (reply com link no X = 13x mais caro; artigos
IA = centavos). Tom: direto, sem cerimônia.
