# ANCAPSI — distribuição automática do canal ANCAPSU

O `ancapsi.py` roda 24/7 num VPS Windows e, a cada vídeo novo do canal:

- gera legendas localmente (Whisper) e produz a cópia normalizada com legenda queimada;
- posta no **X** (vídeo cortado em até 10 min + reply com o link);
- gera a versão vertical e publica **Instagram, TikTok e YouTube Shorts** via Ayrshare;
- reescreve a transcrição como artigo em 1ª pessoa no **Substack** e manda o **resumo do dia** às 22h;
- faz o mesmo (X + Substack) para os **canais convidados** e o **Classic do dia**;
- replica cada **short novo do Palácio Assombrado** para X/Instagram/Facebook/TikTok, como está.

A **live 24/7** com os últimos 20 vídeos em loop — propósito original do projeto, quando ele se chamava "TV ANCAPSU" — continua no código como módulo opcional (`LIVE_ENABLED = True` no `config.py`). Com `False`, nada é transmitido e só a distribuição roda.

Erros viram aviso por e-mail/Telegram (`ALERTS`), e um heartbeat externo (healthchecks.io) avisa se o script parar. Contexto completo para manutenção: `CLAUDE.md`.

## 1. Instalar no VPS Windows

Abra o PowerShell **como administrador** e rode:

```powershell
winget install Python.Python.3.12
winget install Gyan.FFmpeg
winget install yt-dlp.yt-dlp
pip install faster-whisper tweepy requests anthropic
```

Use SEMPRE o Python 3.12 (há um 3.9 antigo na máquina). Feche e reabra o PowerShell e confirme: `python --version`, `ffmpeg -version`, `yt-dlp --version`.

## 2. Configurar

```powershell
copy config.example.py config.py
```

Preencha `CHANNEL_URL` e as integrações que for usar — cada bloco do `config.example.py` está comentado: X (OAuth 1.0a), Ayrshare (API key e perfil), Substack (cookie `substack.sid`), Anthropic (`ANTHROPIC_API_KEY`), convidados, classic, replicação de shorts (`SHORT_REPOST`), alertas (`ALERTS`). O `config.py` está no `.gitignore`.

Para a live (opcional): `LIVE_ENABLED = True`, `STREAM_KEY` do YouTube Studio e o `vinheta.mp4` na pasta.

## 3. Rodar

```powershell
cd C:\git\ancapsi
run_loop.bat
```

O `.bat` sobe o `ancapsi.py` e o religa sozinho se ele cair (registro em `restarts.txt`). Na partida, confira a linha **"Integrações:"** do log — mostra ON/OFF de cada módulo.

Comandos avulsos: `python ancapsi.py alerta` (testa os avisos) e `python ancapsi.py repost <id>` (replica um short na mão).

## 4. Iniciar automático

Agendador de Tarefas → Criar Tarefa: "Executar estando o usuário conectado ou não"; disparador **Ao inicializar o sistema**; ação: `C:\git\ancapsi\run_loop.bat`, iniciar em `C:\git\ancapsi\`.

## 5. Legendas

Modelo em `WHISPER_MODEL` (`medium` em uso; `small` é 3x mais rápido com qualidade boa). `vocabulario.txt` (nomes próprios) e `correcoes.txt` (`errado => certo`) melhoram a transcrição.

O texto de cada transcrição e os links de referência ficam em `acervo/` (só texto). O limite é `ACERVO_MAX_MB` (500 MB por padrão); ao atingi-lo, os mais antigos são apagados.

## Roteiros diários por IA

Em cada horário da aba **Horários** da página de revisão, o `roteiros.py` escolhe uma notícia do Visão Libertária, checa os fatos na internet, escreve, revisa e põe o roteiro na [página de revisão](#posts-no-x-e-página-de-revisão).

**Nada é narrado, pago nem publicado antes de você aprovar.** Aprovado, o programa grava a voz, faz o vídeo e o envia ao YouTube já público, em uns 20 minutos, um vídeo por vez; se ele cair no meio, continua de onde parou. Dá para mudar o texto e o título antes. Se o áudio passar de 2min55s, o texto é encurtado e volta para você aprovar de novo. Sem decisão em 72 horas, o roteiro é descartado. A página precisa estar no ar: sem ela, nenhum roteiro é gerado.

- Requer `python -m pip install anthropic` e `ANTHROPIC_API_KEY`.
- Horários: aba **Horários** da página de revisão, para os vídeos de cada apresentador e os posts de cada conta. Inclua ou tire quantos quiser e salve; valem em até uns 5 minutos, sem reiniciar. É a hora de escrever o texto; a publicação depende de você aprovar. Os horários do `config.py` e da pasta `contas/` só valem até você salvar a tabela pela primeira vez.
- Tamanho: `max_palavras`, o limite do texto falado, no bloco `ROTEIROS` do `config.py`.
- Horário que passar mais de 1 hora sem ser feito (programa parado, por exemplo) é pulado, para não sair tudo de uma vez.
- Estilo: edite `roteiros_estilo.md`; o exemplo aprovado fica em `roteiros_exemplo.md`.
- Fazer um agora, além dos horários: `python ancapsi.py roteiros`. Cada passo aparece no console e no `log.txt` com `[roteiros]`.

## Narração com o ElevenLabs

Depois que você aprova o roteiro, o `narracao.py` gera o áudio em `roteiros/AAAA-MM-DD/audio/`. Voz com `"genero": "f"` recebe o texto adaptado para narradora, já na página de revisão.

- Achar uma voz: `python narracao.py vozes feminina`. Copie o `voice_id` para o `config.py`.
- Comparar vozes gastando pouco: `python narracao.py amostra`.
- Narrar os roteiros do último dia: `python narracao.py narrar`, com `--voz feminina` para escolher a voz ou `--so-texto` para só ver o texto adaptado.
- Corrigir uma fala: edite o `.txt` em `audio/` e narre de novo. O que não mudou não é cobrado outra vez.

## Vídeo com o avatar do HeyGen

O `video.py` parte do áudio da narração e entrega o vídeo em `roteiros/AAAA-MM-DD/video/`. A Sibila aparece no gancho, na chamada, nas opiniões e no encerramento; logo depois da chamada, um balão sobre ela pede o like, sem parar a fala; no resto entram imagens ou a manchete, sempre com legendas. O vídeo é vertical (1080x1920) e sempre tem menos de 3 minutos, para entrar no YouTube como Short: narração acima de 175 s é encurtada antes, e o corte passa por você. Só os trechos dela são cobrados pelo HeyGen (`fracao`, no bloco `VIDEO` do `config.py`).

A API do HeyGen tem saldo próprio, separado do plano do site. Chave e saldo: app.heygen.com/developers/api. Permissões da chave: assets, videos, avatars e account.

- Conferir chave, saldo e avatar, sem gastar: `python video.py conferir`.
- Comparar o modelo simples e o realista: `python video.py teste` (10 s em cada um).
- Trocar o cenário ou a roupa dela: `python video.py visuais` mostra os visuais do avatar e salva as fotos em `roteiros/amostras/visuais/`, sem gastar. Teste um com `python video.py teste --avatar ID --motor avatar_iii` (10 s, uns US$ 0,17) e, se gostar, ponha o ID em `avatar_id`, no `config.py`. Visual novo se cria no site do HeyGen, dentro do mesmo avatar.
- Fazer o vídeo do roteiro 1 do dia: `python video.py gerar 1`. Se cair no meio, rode de novo: o que já foi pedido não é cobrado outra vez.
- Usar os créditos do plano do site: `python video.py preparar 1`, suba o `.wav` no HeyGen, salve o vídeo com o nome que o programa mostrar e rode `python video.py montar 1`.

### Imagens nos trechos sem a Sibila

A montagem chama o `imagens.py`, que troca a manchete por uma imagem a cada 7 segundos, mais ou menos: a página da notícia, fotos de arquivo do Wikimedia Commons (só domínio público, CC0 e CC BY), fotos genéricas do Openverse e ilustrações por IA. O Claude escolhe olhando as candidatas; se nenhuma serve, fica a manchete. O crédito aparece na tela, e a lista para a descrição do vídeo fica em `video/<roteiro>--<voz>--imagens.json`.

- Funciona sem chave nova. O Openverse (grátis) e as ilustrações do Gemini (pagas) entram ao preencher o bloco `IMAGENS` do `config.py`.
- Chave do Openverse: `python imagens.py registrar seu@email.com`, copie as duas linhas para o `config.py`, clique no link que chegar por e-mail e rode `python imagens.py conferir`.
- Ver só as imagens, sem montar: `python video.py imagens 1`. Escolher outras: `python video.py imagens 1 --refazer`.
- Trocar uma: ponha outra com o mesmo número na pasta `--imagens` e rode `python video.py montar 1`. Apagar o arquivo volta à manchete. Não gasta HeyGen.

## Envio ao YouTube (canal de teste)

O `envio.py` envia o vídeo pronto ao [@ancap_si](https://youtube.com/@ancap_si) com título, descrição (fontes, créditos das imagens e aviso de IA) e thumbnail. O roteiro aprovado na página de revisão sai **público**; o que for enviado pelos comandos abaixo entra como **não listado**. Ele se recusa a enviar para qualquer outro canal.

Preparar, uma vez só, com a conta Google dona do canal:

1. Crie um projeto no [modo pessoal do Google](https://console.cloud.google.com/auth/overview/personal), com cliente do tipo **Desktop**. Copie o Client ID e o Client secret para o bloco `YOUTUBE` do `config.py` (modelo no `config.example.py`).
2. No mesmo projeto, ative a [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com).
3. Rode `python envio.py autorizar` e escolha o canal ANCAPSI. Dá para abrir o endereço em outro computador e colar o resultado.

Se o Google recusar o canal no passo 3, ele deve ser uma "conta de marca", que o modo pessoal pode não aceitar. Nesse caso, crie outro projeto com público **External**, adicione seu e-mail como usuário de teste e use **Publish app**. Sem publicar, a autorização vence a cada 7 dias.

Uso:

- Ver título, descrição e thumbnail sem enviar: `python envio.py preparar 1`. Para mudar, edite o `--youtube.json` ou troque o `--capa.jpg`, na pasta `video/`.
- Enviar: `python envio.py enviar 1`. Se cair no meio, rode de novo: continua de onde parou, sem duplicar.
- Refez um vídeo já enviado: o programa avisa e mostra o comando para enviar a versão nova (`--de-novo`). A antiga continua no canal até você tirá-la do ar no Studio.
- Para o roteiro aprovado virar vídeo sozinho: `"automatico": True` no bloco `VIDEO`. Isso gasta saldo do HeyGen a cada vídeo aprovado.

## Frida Luxemburgo, a segunda apresentadora

Personagem de sátira: elogia o governo para criticá-lo. Começa sem horários, e a Sibila continua com todos os horários.

1. Copie o bloco `FRIDA` do `config.example.py` para o `config.py` e preencha `voice_id` (ElevenLabs) e `avatar_id` (HeyGen).
2. Faça um vídeo de teste: `python ancapsi.py roteiros frida`. O roteiro aparece na página de revisão; aprovado, vira vídeo público, e o avatar é cobrado.
3. Se gostar, inclua horários na linha dela, na aba **Horários** da página de revisão, e tire os que quiser da Sibila.

O aviso de sátira vai na descrição do YouTube e na legenda do Instagram e do TikTok; não aparece na tela. O tom sai de `REGRAS_FRIDA`, no `roteiros.py`, e do exemplo em `roteiros_frida.md`.

## Peter Turguniev, o avatar do Ricardo

Usa as mesmas regras de texto da Sibila, que já são escritas na voz do Peter. Só gera depois de ter voz e avatar.

1. Copie o bloco `PETER` do `config.example.py` para o `config.py`.
2. `avatar_id`: rode `python video.py avatares` e copie o ID que aparece ao lado do nome.
3. `voice_id`: clone a sua voz no ElevenLabs, rode `python narracao.py vozes` e copie o ID.
4. Ponha as fotos da capa em `fotos/peter/`: PNG com fundo transparente, com a expressão no nome (`indignada.png`, `seria.png`...).
5. Faça um vídeo de teste: `python ancapsi.py roteiros peter`. O roteiro aparece na página de revisão; aprovado, vira vídeo público, e o avatar é cobrado.

Os horários dele são os da linha do Peter, na aba **Horários** da página de revisão.

## Vídeos da Sibila no Instagram, TikTok e X

O `redes.py` publica no Instagram e no TikTok pela Ayrshare, em um perfil só do ANCAPSI, e no X direto. Quando o vídeo está **público no YouTube**, em alguns minutos ele sai nas redes, com o título que estiver no YouTube, a capa (menos no X) e o rótulo de conteúdo feito com IA. Vale para os vídeos enviados ao YouTube depois de ligar isto, por até 7 dias. Sai o arquivo do servidor: cortes feitos no Studio não vão junto.

1. O Instagram precisa ser conta profissional (Criador ou Empresa).
2. Na Ayrshare, crie o perfil em **User Profiles**, troque para ele e conecte as contas do ANCAPSI em **Social Accounts**.
3. Copie o bloco `REDES` do `config.example.py` para o `config.py` e preencha `profile_key` e o @ de cada rede em `contas`. Rede com @ vazio fica de fora.
4. Rode `python redes.py conferir`. Se a chave faltar, ou se a conta ligada for outra, o programa se recusa a publicar.

O X vai direto, sem a Ayrshare. Um problema na Ayrshare não impede o X, nem o contrário. Para ligar, uma vez só:

1. No [console do X](https://console.x.com), abra o app do ANCAPSI e, nas configurações de autenticação (**User authentication settings**), deixe a permissão **Read and write**, o tipo **Web App, Automated App or Bot** e inclua esta Callback URL, igual, com a barra no fim: `http://127.0.0.1:8765/`
2. Copie o **Client ID** e o **Client Secret** (OAuth 2.0) para `x_client_id` e `x_client_secret`, no `config.py`. API Key, Access Token e Bearer Token não são usados.
3. Compre créditos no mesmo console: US$ 0,015 por post, sem link.
4. No servidor, entre no X com a conta do ANCAPSI no navegador e rode `python redes.py autorizar`. Com outra conta, o programa recusa.

O limite é de 20 minutos por vídeo, mesmo sem Premium. Enquanto o X não estiver ligado, os vídeos são pulados nele; depois, `python redes.py publicar 1 --rede x --de-novo` publica um pulado.

- Ver os textos sem publicar: `python redes.py preparar 1`. Publicar na hora: `python redes.py publicar 1`.
- Se uma rede falhar, chega um aviso e nada se repete sozinho. Veja se o vídeo saiu e rode `python redes.py publicar 1 --de-novo`: só repete onde não saiu. Com `--rede x`, só no X.
- Só por comando: `"automatico": False` no bloco `REDES`.

## Posts no X e página de revisão

O `posts.py` escreve posts de texto para quatro contas do X (@ancapsu, @mundoemrevo, @palacioassombra e @ralbuque) nos horários da aba **Horários**. Cada post espera a sua decisão em uma página, no celular ou no computador: aprovar, editar ou reprovar. **Nada sai sem você aprovar**; aprovado, sai na hora. O que ficar 72 horas sem decisão é descartado, e dá para recuperar na aba Descartados.

Preparar, uma vez só, no servidor:

1. Instale o que falta: `python -m pip install "pyjwt[crypto]" pillow`.
2. Copie os blocos `POSTS` e `REVISAO` do `config.example.py` para o `config.py`. Em `POSTS`, `openai_key` é para as charges e `x_bearer_token`, opcional, para os assuntos em alta. O app do X é o mesmo do bloco `REDES`.
3. Ligue cada conta: `python posts.py autorizar ancapsu`, com o navegador aberto no X **na conta certa**. Repita com `mundoemrevo`, `palacioassombra` e `safesrc` (esta é a @ralbuque). Autorização da conta errada é recusada. Use uma janela normal do Prompt de Comando, com o mesmo usuário que roda o programa, e não "como administrador". Se já autorizou como administrador e a publicação dá erro de permissão, abra uma janela de administrador e rode uma vez, trocando `USUARIO` pelo que o comando `whoami` mostra na janela normal: `icacls "C:\Git\ancapsi\x_tokens" /grant "USUARIO:(OI)(CI)F" /T`. Depois clique em "Tentar de novo" na página.
4. Ponha a página na internet, em [dash.cloudflare.com](https://dash.cloudflare.com). O domínio precisa estar ativo na sua conta da Cloudflare. O endereço é o domínio puro (`ancapsuper.com`); se já houver um site nele, a página de revisão toma o lugar.
   1. Zero Trust: no menu, **Zero Trust**. Na primeira vez, escolha um nome de equipe (vai em `equipe`) e o plano **Free**; ele pede um cartão, mas não cobra.
   2. Código por e-mail: em **Zero Trust > Integrations > Identity providers**, **Add new identity provider**, **One-time PIN**. Não vem ligado em contas novas.
   3. Login, antes de publicar: em **Zero Trust > Access controls > Applications**, **Create new application**, **Self-hosted and private**, **Add public hostname**. Escolha o domínio, com subdomínio e caminho vazios. Crie uma política com ação **Allow** que inclua só o seu e-mail e marque **One-time PIN**.
   4. Túnel: em **Networking > Tunnels**, **Create Tunnel**, escolha Windows. No servidor, instale o [cloudflared](https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.msi) e rode o comando que a tela mostrar, em um Prompt de Comando aberto como administrador. O comando tem uma senha: não mande para ninguém.
   5. Endereço: abra o túnel, **Add route**, **Published application**. Subdomínio vazio, o mesmo domínio, e em **Service URL** ponha `http://127.0.0.1:8770`. Se ele reclamar que o registro já existe, apague em **DNS** o registro A, AAAA ou CNAME do domínio puro, só depois de confirmar que nenhum site o usa. Não mexa nos registros MX e TXT, que são do e-mail.
   6. Erro 502 ao abrir a página: o programa está parado, ou o bloco `REVISAO` está incompleto (veja o `log.txt`). Erro 1033: o cloudflared está parado.
5. Preencha o bloco `REVISAO`: o endereço, `"https://ancapsuper.com"`; o seu e-mail; `aud`, que fica em **Zero Trust > Access controls > Applications**, no **Edit** da aplicação, em **Additional settings**; e `equipe`, que fica em **Zero Trust > Settings**, em **Team name and domain**: só o NOME de `NOME.cloudflareaccess.com`.
6. Rode `python posts.py conferir`. Se estiver tudo certo, mude `POSTS["enabled"]` para `True` e reinicie o programa. O log mostra `[posts] LIGADO`.

Uso:

- Ver um post sem pôr na fila: `python posts.py simular ancapsu`. Pôr um na fila agora: `python posts.py gerar ancapsu`. Os dois gastam a API do Claude.
- Tom e assuntos: `contas/<conta>/prompt.md`. Horários e tamanho: `config.json`, na mesma pasta.
- Item com erro: "Tentar de novo". Se o post pode ter saído, o programa procura na conta antes de publicar.

## Publicação automática no X (opcional)

Com `X_ENABLED = True` no `config.py`, cada vídeo novo processado (já cortado e legendado) é postado no X com o título do vídeo. Requer `python -m pip install tweepy`.

Para obter as credenciais:

1. Acesse [developer.x.com](https://developer.x.com) logado com a conta do X que vai postar e crie uma conta de desenvolvedor. Novas contas usam o plano **pay-per-use**: é preciso cadastrar pagamento e comprar créditos (~US$ 0,015 por post com vídeo; 8–10 posts/dia ≈ US$ 4–5/mês).
2. Crie um **Project** e dentro dele um **App**.
3. No App: **User authentication settings** → habilite **OAuth 1.0a** com permissão **Read and Write** (as URLs de callback/website podem ser a do seu canal — não são usadas).
4. Em **Keys and tokens**, copie: **API Key**, **API Key Secret**, e gere o **Access Token e Secret** (confira que aparecem como "Read and Write" — se gerou antes de mudar a permissão, regenere).
5. Cole os quatro valores no `config.py`.

Detalhes: contas comuns só aceitam vídeos de até 2min20s — o script corta o post nesse limite por padrão (`X_IF_TOO_LONG = "trim"`; use `"skip"` para não postar os longos, ou aumente `X_MAX_VIDEO_SECONDS` se a conta tiver Premium). Evite `{url}` no `X_TEXT_TEMPLATE`: post com link custa ~US$ 0,20 em vez de US$ 0,015.

**Importante:** na primeira execução o script registra os vídeos já existentes no canal sem publicá-los; só o que for lançado depois é distribuído.

**Publicar um vídeo que ficou para trás** (com `LIVE_ENABLED = False`): com o programa rodando, abra outro terminal na mesma pasta e use `python ancapsi.py publicar <id ou link>`. O que esta versão já distribuiu não sai em dobro.

**Recuperar artigos atrasados no Substack**, com a data original dos vídeos, sem e-mail e sem redes: `python ancapsi.py recuperar <id do primeiro vídeo que faltou> [quantos]`. Teste com `1` no final antes de pedir todos.

## Observações importantes

- **Espaço em disco**: 20 vídeos a ~4,5 Mbps ocupam na faixa de 0,5–2 GB no total (depende da duração). O script apaga automaticamente os que saem do loop.
- **Troca de vídeo novo**: quando um vídeo novo entra, há uma interrupção de ~2–5 s na transmissão. Com "encerrar automaticamente" desativado, o YouTube segura a live no ar.
- **CPU**: a transmissão em si quase não usa CPU (é cópia direta). O processamento de cada vídeo novo (transcrição + conversão) usa CPU por alguns minutos, 8–10× por dia — o vídeo entra no loop assim que fica pronto.
- **Vídeos muito curtos** (menos de ~15 s) não têm o final cortado, para não sumirem.
- **Vinheta**: só o `vinheta.mp4` original precisa estar na pasta — o `bumper.ts` (versão convertida) é gerado automaticamente.
- **Se o yt-dlp começar a falhar** com erro de "confirm you're not a bot": IPs de datacenter às vezes são bloqueados pelo YouTube. Solução: exporte os cookies do seu navegador logado no YouTube (extensão "Get cookies.txt LOCALLY") e adicione `"--cookies", "cookies.txt",` nos dois comandos `yt-dlp` do script.
- **Direitos**: os vídeos são seus, então não há problema de direitos autorais — mas se usar músicas com Content ID, a live pode receber claims normalmente.
- **Não use a aba inicial do canal** na `CHANNEL_URL` — o `/videos` garante que só uploads entram (a própria live do loop nunca é baixada).
