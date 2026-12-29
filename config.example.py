# -*- coding: utf-8 -*-
# Configuração do ANCAPSI (distribuição automática do canal ANCAPSU).
# Copie este arquivo para "config.py" e preencha os seus dados.
# O config.py está no .gitignore — a chave da live nunca vai para o repositório.

# URL da aba "Vídeos" do canal (mantenha o /videos no final)
CHANNEL_URL = "https://www.youtube.com/@SEU_CANAL/videos"

# Chave de transmissão da live persistente (YouTube Studio > Transmitir ao vivo)
STREAM_KEY = "xxxx-xxxx-xxxx-xxxx-xxxx"

# Desligar a transmissão (live 24/7) mantendo todo o resto: detecção de vídeos
# novos, X, Instagram/TikTok/Facebook (Ayrshare), Substack, replicação de
# shorts, convidados. Com False, STREAM_KEY pode ficar vazio; nada de vídeo
# antigo é baixado para "encher o ciclo"; o promo fica parado. Convidados e
# classic do dia continuam (eles também postam no X/Substack).
LIVE_ENABLED = True

# --- Opcionais (valores padrão mostrados; apague o que não quiser mudar) ---

MAX_VIDEOS = 20          # quantos vídeos ficam no loop
CHECK_INTERVAL = 300     # segundos entre verificações do canal

BUMPER_SOURCE_NAME = "vinheta.mp4"  # vinheta exibida entre os vídeos
CUT_END_SECONDS = 10     # segundos removidos do final de cada vídeo

BURN_SUBTITLES = True    # legendas queimadas no vídeo
WHISPER_MODEL = "small"  # "base" (rápido) / "small" (recomendado) / "medium" (lento)
WHISPER_THREADS = 2      # núcleos usados na transcrição (deixe folga p/ a live)
SUBTITLE_STYLE = ("FontName=Arial,FontSize=16,PrimaryColour=&H00FFFFFF,"
                  "OutlineColour=&H00000000,BorderStyle=1,Outline=2,"
                  "Shadow=0,MarginV=60")  # 60 ≈ 225px do rodapé (folga p/ lower third)

# Formato de saída
WIDTH, HEIGHT = 1920, 1080
FPS = 30
VIDEO_BITRATE = "4500k"
AUDIO_BITRATE = "160k"
X264_PRESET = "veryfast"

# --- Banner de abertura (thumbnail + título no topo, início de cada vídeo) ---
INTRO_BANNER = True
INTRO_SECONDS = 30
INTRO_FONT = "C:/Windows/Fonts/arialbd.ttf"  # fonte do título

# --- Lower third (nome + canal + barra de títulos na base da tela) ---
# ATENÇÃO: liga a re-codificação contínua da transmissão (usa bastante CPU).
# Se pesar no servidor, volte para False e reinicie — o modo leve retorna.
LOWER_THIRD = False
LOWER_THIRD_NAME = "Peter Turguniev"
LOWER_THIRD_CHANNEL = "ANCAPSU"
LOWER_THIRD_PRESET = "veryfast"  # se a CPU sofrer, tente "superfast"
TICKER_COUNT = 3      # quantos títulos recentes ciclam na barra
TICKER_SECONDS = 8    # segundos que cada título fica na tela
ALERT_MINUTES = 10    # duração do aviso de vídeo novo
LOWER_THIRD_BADGE = "badge.png"  # PNG transparente com o emblema (nome+canal);
                                 # se existir, substitui os textos da esquerda
TICKER_LEAD_SPACES = 56          # espaços antes do texto (para sair do emblema)

# Barra "AGORA" (título do item em exibição) e relógio
AGORA_ENABLED = True
AGORA_SHORT_TEMPLATE = "Short do palácio assombrado {title}"
LT_CLOCK = True
CLOCK_UTC_OFFSET = -3            # Brasília (independe do fuso do servidor)
CLOCK_DATE_X = 190               # posições dentro do emblema (ajuste ao PNG)
CLOCK_DATE_Y = "h-110"
CLOCK_TIME_X = 190
CLOCK_TIME_Y = "h-64"
AGORA_LEAD_SPACES = 64           # recuo do texto AGORA (fonte menor = mais espaços)
ALERT_PREFIX = "LANÇADO: "       # prefixo do aviso de vídeo novo
TICKER_BOX = "0xF2B705"          # cor da barra normal (dourada)
ALERT_BOX = "0xEF7B6D"           # cor da barra de alerta (salmão)

# --- Bloco promocional do outro canal (alterna com a vinheta) ---
# Sequência: chamada.mp4 -> um short do outro canal -> continuidade.mp4
PROMO_ENABLED = False
PROMO_CHANNEL_URL = "https://www.youtube.com/@SEU_OUTRO_CANAL/shorts"
PROMO_INTRO_NAME = "chamada.mp4"        # "Conheça nosso projeto..."
PROMO_OUTRO_NAME = "continuidade.mp4"   # "Continue agora com a TV ANCAPSU"
PROMO_MAX_SHORTS = 10  # rodízio com os N shorts mais recentes
PROMO_EVERY = 2        # 2 = alterna vinheta/promo; 3 = promo a cada 3 intervalos

# --- Replicação de shorts novos do outro canal (Palácio Assombrado) ---
# Independente da live/promo: cada short novo do canal é baixado como está
# (sem legenda, sem corte) e publicado no X e, via Ayrshare, no Instagram/
# Facebook/TikTok, com o título do short como texto do post.
SHORT_REPOST = {
    "enabled": False,
    # "channel_url": "https://www.youtube.com/@SEU_OUTRO_CANAL/shorts",  # padrão: PROMO_CHANNEL_URL
    "check_every": 600,          # segundos entre verificações
    "window": 5,                 # quantos shorts recentes olhar
    "post_existing": False,      # True = replica também os já existentes na 1ª execução
    "text_template": "{title}",  # texto do post ({title}, {url}) — sem link = mais barato no X
    # X: credenciais da conta do outro canal; vazias = conta principal (X_ENABLED)
    "x": True,
    "x_api_key": "", "x_api_secret": "",
    "x_access_token": "", "x_access_token_secret": "",
    # Ayrshare: plataformas e a conta. Contas do outro canal em uma OUTRA
    # conta Ayrshare → "ayrshare_api_key" (API key dela). Se forem um perfil
    # dentro da mesma conta (plano Business) → "ayrshare_profile_key".
    # Ambos vazios = conta/perfil principal (AYRSHARE_API_KEY).
    "platforms": ["instagram", "facebook", "tiktok"],
    "ayrshare_api_key": "",
    "ayrshare_profile_key": "",
    "facebook_reels": True,      # Facebook como Reels até 90 s; acima vai como vídeo comum
}

# --- Instagram/TikTok via Ayrshare (versão vertical automática) ---
# Conecte as contas no painel da Ayrshare e cole a API Key aqui.
AYRSHARE_ENABLED = False
AYRSHARE_API_KEY = ""
AYRSHARE_PROFILE_KEY = ""   # Profile Key do perfil com as contas do canal (plano
                            # Business, "Profile Key" no painel); vazio = perfil principal
AYR_PLATFORMS = ["instagram", "tiktok", "youtube"]  # youtube = Shorts no canal
AYR_CAPTION_TEMPLATE = "{title}"
AYR_COMMENT_TEMPLATE = "Veja o vídeo completo em {url}"
AYR_MAX_SECONDS = 1190   # corte da versão vertical (Reels aceita até 20 min;
                         # OBS: Reels >3 min não são recomendados a não-seguidores)
VERT_BG = "0xD35A25"     # cor das faixas superior/inferior
VERT_CHANNEL_TEXT = "Canal ANCAPSU"

# --- Canais convidados (1 vídeo de cada no ciclo, em posição fixa) ---
# Coloque as vinhetas .mp4 de cada canal na pasta do script.
GUEST_CHANNELS = [
    # {
    #     "name": "Mundo em Revolução",
    #     "url": "https://www.youtube.com/@canal/videos",  # aba /videos
    #     "position": 10,               # posição no ciclo (1-based)
    #     "intro": "mundo_intro.mp4",   # vinheta apresentando o canal
    #     "outro": "mundo_outro.mp4",   # vinheta de volta à programação
    #     "x_api_key": "",              # credenciais da conta X desse canal
    #     "x_api_secret": "",           # (ou as da conta principal, para
    #     "x_access_token": "",         #  publicar os vídeos dele lá)
    #     "x_access_token_secret": "",
    #     # "x_text_template": "Do canal Visão Libertária: {title}",
    #     # "cut_end": 10,  # segundos cortados do final (0 = não cortar)
    #     # Substack PRÓPRIO do canal (artigo por vídeo, COM e-mail;
    #     # sem resumo diário). Mesmo formato do SUBSTACK principal:
    #     # "substack": {
    #     #     "sid": "cookie-substack.sid-da-conta-desse-canal",
    #     #     "publication_url": "https://mundoemrevolucao.substack.com",
    #     #     "voice": "",            # estilo do autor desse canal
    #     #     # "send_email": True,   # padrão True nos convidados
    #     # },
    # },
    # {
    #     "name": "Safesrc",
    #     "url": "https://www.youtube.com/@canal2/videos",
    #     "position": 16,
    #     "intro": "safesrc_intro.mp4",
    #     "outro": "safesrc_outro.mp4",
    #     "x_api_key": "", "x_api_secret": "",
    #     "x_access_token": "", "x_access_token_secret": "",
    # },
]

# --- "Classic do dia": vídeo sorteado diariamente de um canal atemporal ---
CLASSIC = {
    # "name": "ANCAPSU Classic",
    # "url": "https://www.youtube.com/@ancapsuclassic/videos",
    # "position": 5,          # posição no ciclo
    # "hour": 8,              # hora local (fuso do relógio da live) do sorteio
    # "no_repeat_days": 7,    # não repete os sorteados nos últimos N dias
    # "intro": "classic_intro.mp4",
    # "outro": "classic_outro.mp4",
    # "x_api_key": "", "x_api_secret": "",        # chaves da conta X principal
    # "x_access_token": "", "x_access_token_secret": "",
    # "x_text_template": "Clássico do dia: {title}",
    # # "cut_end": 0,  # vídeos teóricos sem encerramento fixo? use 0
}

# --- Artigos no Substack (por vídeo web-only + resumo diário com e-mail) ---
# Autenticação por COOKIE de sessão (login por senha cai em captcha no VPS):
# no navegador logado no Substack -> F12 -> Application/Armazenamento ->
# Cookies -> https://substack.com -> copie o VALOR de "substack.sid".
ANTHROPIC_API_KEY = ""   # console.anthropic.com (gera os textos dos artigos)
# ANTHROPIC_MODEL = "claude-haiku-4-5-20251001"
SUBSTACK = {
    # "sid": "valor-do-cookie-substack.sid",
    # "publication_url": "https://ancapsu.substack.com",
    # "email": "voce@exemplo.com",  # opcional (só para escolher o autor)
    # "digest_hour": 22,   # hora local (fuso do relógio) do resumo do dia
    # "voice": "",         # instruções extras de estilo para a IA (opcional)
    # --- arte do resumo do dia (data carimbada sobre resumo_base.png) ---
    # "digest_image": "resumo_base.png",  # imagem base (1280x720)
    # "digest_date_x": 990,   # centro horizontal do texto da data, em pixels
    #                         # (maior = mais à direita)
    # "digest_date_y": 290,   # topo do texto da data, em pixels a partir do
    #                         # alto da imagem (maior = mais para baixo)
    # "digest_date_size": 72, # tamanho da fonte da data
}

# --- Tamanho do artigo gerado pela IA (Substack) ---
# Antes: 3.500 tokens de saída (~2.000 palavras) e 24.000 chars de transcrição
# — artigos de vídeos longos saíam truncados. Haiku 4.5 aceita bem mais.
ARTICLE_MAX_TOKENS = 16000   # saída (≈ 9.000 palavras)
ARTICLE_MAX_CHARS = 150000   # transcrição enviada (≈ 25.000 palavras)

# --- Acervo de transcrições (pasta acervo/, só texto) ---
# Guarda título, transcrição e links de referência de cada vídeo processado,
# como exemplos de estilo para o gerador de roteiros. Ao atingir o teto,
# apaga os registros mais antigos.
ACERVO_ENABLED = True
ACERVO_MAX_MB = 500

# --- Gerador diário de roteiros (roteiros.py) ---
# Em cada horário, escolhe uma notícia do Visão Libertária, checa os fatos na
# internet e escreve o roteiro. Grava em roteiros/AAAA-MM-DD/ e envia pelos canais de
# ALERTS. Não publica nada. Usa ANTHROPIC_API_KEY e "pip install anthropic".
# Fazer um agora, além dos horários: python ancapsi.py roteiros
ROTEIROS = {
    "enabled": True,
    # um vídeo por horário, na hora de Brasília (CLOCK_UTC_OFFSET)
    "horarios": ["06:00", "10:00", "12:00", "13:00", "15:00",
                 "17:00", "18:00", "19:00", "20:00", "21:00"],
    "antecedencia": 30,     # começa tantos minutos antes, para estar pronto
    "max_palavras": 440,    # LIMITE de tamanho, já com a chamada fixa (~30):
                            # 440 = ~2min40s. É o teto, para caber em um
                            # Short (3 min); aqui só dá para diminuir
    # "esforco": "medium",  # low / medium / high: mais alto = mais caro
    # "max_buscas": 6,      # buscas na internet por roteiro
    # "max_idade_dias": 2,  # ignora notícias mais antigas
    # "modelo": "claude-opus-5-6",
    # Chamada fixa (data, quem sugeriu): veja "chamada" em
    # roteiros.PADROES; pode copiar para cá e mudar o texto.
    # "apresentacao": "Eu sou o Peter Turguniev, esse é o canal ANCAPSI",
}

# --- Narração dos roteiros com o ElevenLabs (narracao.py) ---
# Cada roteiro novo é narrado nas vozes de "usar". Sem api_key, fica desligada.
# Chave: elevenlabs.io > Developers > API Keys.
# Achar vozes:   python narracao.py vozes feminina
# Testar vozes:  python narracao.py amostra      (uma frase, ~1 centavo cada)
NARRACAO = {
    "enabled": True,
    "api_key": "",
    "usar": ["feminina"],       # ["masculina"], ou as duas para comparar
    "vozes": {
        # "genero": "f" adapta o texto antes: "obrigado" vira "obrigada" etc.
        "masculina": {"voice_id": "", "genero": "m"},
        "feminina": {"voice_id": "IWjNPa0ORoXjItd6yur0", "genero": "f",
                     # começo da chamada, no lugar do Peter
                     "apresentacao": "Eu sou a Sibila Delfos, esse é o "
                                     "canal ANCAPSI"},
        # Voz masculina que não é a sua: dê a ela uma "apresentacao" também.
        # Ajuste fino, em qualquer voz:
        # "ajustes": {"stability": 0.5, "similarity_boost": 0.75},
    },
    # "modelo": "eleven_multilingual_v2",   # "eleven_v4" é mais expressivo
    # palavras que a voz lê errado: como está escrito -> como deve soar.
    # ANCAPSI, ancap.si e visaolibertaria.com já estão no programa.
    "pronuncia": {},
}

# --- Vídeo com o avatar do HeyGen (video.py) ---
# Usa o áudio da narração. A API tem saldo próprio, separado do plano do site.
# Chave e saldo: app.heygen.com/developers/api
# Conferir sem gastar:  python video.py conferir
# Comparar modelos:     python video.py teste       (10 s em cada um)
# Trocar o cenário:     python video.py visuais     (mostra os IDs, não gasta)
# Fazer o vídeo:        python video.py gerar 1     (1 = roteiro 1 do dia)
VIDEO = {
    "api_key": "",
    "avatar_id": "0feed47738ee46bca0b14d70f5ccd63d",
    "nome": "Sibila Delfos",    # letreiro que aparece na chamada
    "voz": "feminina",          # qual narração usar
    # US$ por minuto de avatar: avatar_iii 0,99 | avatar_iv 4,83 (foto 2,31) |
    # heygen-avatar-6-turbo 3 | heygen-avatar-6 6 | avatar_v 7,20
    "motor": "avatar_iii",
    "fracao": 0.35,             # parte do vídeo com ela na tela; 1 = tudo
    "automatico": False,        # True: gera E PAGA sozinho após a narração
}

# --- Frida Luxemburgo, a segunda apresentadora (apresentadoras.py) ---
# Sátira: elogia o governo para criticá-lo. Desligada, a Sibila faz tudo.
# Fazer um vídeo dela agora, mesmo desligada: python ancapsi.py roteiros frida
# (sem voice_id, sai só o texto)
FRIDA = {
    "enabled": False,           # True: assume os horários abaixo
    "horarios": [],             # ex.: ["12:00", "18:00"]. Horário que também
                                # é da Sibila passa a ser da Frida
    "voice_id": "",             # voz no ElevenLabs
    "avatar_id": "",            # visual no HeyGen
    # "ajustes": {"stability": 0.3, "style": 0.6},  # voz mais exagerada
    # "motor": "avatar_iii",    # vazio = o mesmo de VIDEO
    # "fracao": 0.35,           # parte do vídeo com ela na tela
    # aviso na descrição do YouTube e na legenda do Instagram e do TikTok:
    # "aviso_satira": "Este vídeo é uma sátira, com objetivo humorístico. ...",
}

# --- Peter Turguniev, o seu próprio avatar (apresentadoras.py) ---
# Assume os horários abaixo assim que tiver voice_id e avatar_id; até lá, a
# Sibila faz esses vídeos. O texto segue as mesmas regras do dela.
# Achar os IDs:  python video.py avatares   e   python narracao.py vozes
# Fazer um vídeo dele agora:  python ancapsi.py roteiros peter
PETER = {
    "enabled": True,            # False: os horários voltam para a Sibila
    "horarios": ["15:00", "19:00"],
    "voice_id": "",             # clone da sua voz no ElevenLabs
    "avatar_id": "",            # visual no HeyGen
    # "ajustes": {"stability": 0.5, "similarity_boost": 0.75},
    # "motor": "avatar_iii",    # vazio = o mesmo de VIDEO
    # "cabeca": 360,            # na capa: maior = rosto maior
    # fotos da capa: fotos/peter/, PNG transparente, nome = expressão
}

# --- Imagens nos trechos sem a Sibila (imagens.py) ---
# Sem chave nenhuma já usa a página da notícia e fotos do Wikimedia Commons.
# Só as imagens:  python video.py imagens 1     (--refazer escolhe outras)
IMAGENS = {
    "enabled": True,
    # banco de fotos, grátis: python imagens.py registrar seu@email.com
    "openverse_id": "",
    "openverse_secret": "",
    "pexels_key": "",           # só para quem já tem; não dão chaves novas
    "gemini_key": "",           # ilustrações, paga: aistudio.google.com/apikey
    "max_ia": 4,                # ilustrações por vídeo, US$ 0,034 cada
    # fundo realista da thumbnail, US$ 0,067 cada, até 3 (gemini_key)
    "modelo_capa": "gemini-3.1-flash-image",
    "segundos": 7,              # duração média de cada imagem
    "navegador": "",            # vazio = Brave, se instalado; senão Edge ou Chrome
    "contato": "",              # opcional: site ou e-mail enviado ao Wikimedia
}

# --- Envio ao canal de teste no YouTube (envio.py) ---
# Os vídeos entram como NÃO LISTADOS; deixar público é com você, no Studio.
# Como criar client_id e client_secret: README.md, "Envio ao YouTube".
# Ligar ao canal (uma vez):  python envio.py autorizar
# Enviar:                    python envio.py enviar 1   (1 = roteiro 1 do dia)
# Com VIDEO["automatico"] = True, roteiro, narração, vídeo e envio rodam em
# sequência todo dia, sem você mandar.
YOUTUBE = {
    "client_id": "",
    "client_secret": "",
    "canal": "@ancap_si",       # com outro canal autorizado, nada é enviado
    "automatico": True,         # False: vídeo automático, mas envio manual
    # "privacidade": "unlisted",  # ou "private"
    # "tags": ["notícias", "libertarianismo"],
}

# --- Vídeos da Sibila no Instagram, TikTok (Ayrshare) e X (direto): redes.py ---
# Use um perfil da Ayrshare só do ANCAPSI, separado do canal principal. Sem a
# chave dele, ou com a conta errada ligada, nada sai por ela.
# Ligar ao X (uma vez):  python redes.py autorizar
# Conferir as contas:  python redes.py conferir
# Publicar:            python redes.py publicar 1   (1 = roteiro 1 do dia)
REDES = {
    "profile_key": "",          # Profile Key do perfil do ANCAPSI
    # @ do ANCAPSI em cada rede; deixe vazia a que não for usar
    "contas": {"instagram": "", "tiktok": "", "x": ""},
    # True: quando VOCÊ deixar o vídeo público no YouTube, ele sai nas redes
    # False: só com o comando publicar
    "automatico": True,
    # X: Client ID e Client Secret (OAuth 2.0) do seu app em console.x.com,
    # com créditos. Passo a passo no README.md
    "x_client_id": "",
    "x_client_secret": "",
    # "hashtags": ["#noticias", "#politica"],   # Instagram e TikTok, até 5
}

# --- Posts de texto no X, com a sua revisão (posts.py) ---
# Contas, horários e linha editorial: pasta contas/. Nada sai sem você aprovar.
# Passo a passo: README.md, "Posts no X e página de revisão".
# Ver o que falta:       python posts.py conferir
# Ligar cada conta:      python posts.py autorizar ancapsu   (uma vez por conta)
# Escrever sem publicar: python posts.py simular ancapsu
POSTS = {
    "enabled": False,
    "openai_key": "",           # charges do Palácio Assombrado
    "x_bearer_token": "",       # opcional: assuntos em alta no X
    # "x_client_id": "", "x_client_secret": "",   # vazio = o app de REDES
    # "validade_horas": 72,     # sem aprovação até lá, é descartado
    # "avisar": True,           # e-mail/Telegram a cada post novo
}

# --- Página de revisão (revisao.py) ---
# Só abre com os quatro campos preenchidos. equipe e aud vêm do Cloudflare
# Zero Trust; o e-mail é o único que pode aprovar.
REVISAO = {
    "endereco": "",             # "https://ancapsuper.com", sem www
    "email": "",
    "equipe": "",               # nome da equipe (seunome.cloudflareaccess.com)
    "aud": "",                  # Application Audience (AUD) Tag
    # "porta": 8770,
}

# --- Avisos de erro (e-mail e/ou Telegram) ---
# Toda linha "ERRO ..." do log vira um aviso (mesmo erro: 1 aviso a cada
# cooldown_min). Também avisa se o Substack ficar >36 h sem artigo enquanto
# vídeos continuam saindo (cookie expirado). Teste: python ancapsi.py alerta
ALERTS = {
    # E-mail via SMTP. Gmail: ative a verificação em 2 etapas e crie uma
    # "senha de app" (myaccount.google.com/apppasswords) — não é a senha normal.
    "email_to": "",
    "smtp_host": "smtp.gmail.com", "smtp_port": 587,
    "smtp_user": "", "smtp_password": "",
    # Telegram (chega no celular na hora, grátis): crie um bot no @BotFather,
    # mande "oi" para ele e pegue seu chat_id em
    # https://api.telegram.org/bot<TOKEN>/getUpdates
    "telegram_bot_token": "", "telegram_chat_id": "",
    "cooldown_min": 360,
    # Heartbeat: detecta o SCRIPT PARADO / VPS fora do ar (o que nenhum
    # alerta interno consegue). Crie um check gratuito em healthchecks.io
    # com período 10 min e carência 15 min, e cole a URL de ping aqui;
    # o monitor a chama a cada ciclo (CHECK_INTERVAL). Sem ping → e-mail/
    # Telegram do próprio healthchecks.
    "heartbeat_url": "",
}

# --- Publicação automática no X (ex-Twitter) ---
# Credenciais em developer.x.com (app com permissão Read and Write, OAuth 1.0a)
X_ENABLED = False
X_API_KEY = ""              # API Key (Consumer Key)
X_API_SECRET = ""           # API Key Secret
X_ACCESS_TOKEN = ""         # Access Token
X_ACCESS_TOKEN_SECRET = ""  # Access Token Secret

# Texto do post. Placeholders: {title} e {url} (link do vídeo no YouTube).
# ATENÇÃO: no plano pay-per-use do X, post com link custa ~US$0,20;
# sem link, ~US$0,015. O padrão é só o título.
X_TEXT_TEMPLATE = "{title}"

X_MAX_VIDEO_SECONDS = 140   # limite de contas comuns; Premium: use p.ex. 3600
X_IF_TOO_LONG = "trim"      # "trim" = posta cortado / "skip" = não posta
X_TARGET_SIZE_MB = 500      # acima disso, a cópia do X é recomprimida em 720p
X_ENDCARD = True            # em posts cortados, os 10s finais viram a tela
                            # "Veja o vídeo completo no YouTube" com thumb+link

# Reply automático ao post com o link do YouTube (em TODO post, cortado ou não).
# Custo: reply com link ≈ US$0,20 cada no pay-per-use (~US$60/mês com 10/dia).
# Deixe "" para desativar.
X_REPLY_TEMPLATE = "Veja o vídeo completo em {url}"
