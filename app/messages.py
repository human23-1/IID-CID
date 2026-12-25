"""Customer-facing texts (Português do Brasil). Parse mode: HTML."""

from __future__ import annotations

from html import escape

DEMO_BANNER = "🧪 <b>Modo demonstração</b> — os resultados são simulados e não servem para ativação."
STAGING_BANNER = ("🧪 <b>Ambiente de teste</b> — conectado a uma API de testes. "
                  "Os resultados não servem para ativação.")


def welcome(first_name: str | None, env: str) -> str:
    name = escape(first_name) if first_name else "tudo bem"
    text = (
        f"Olá, {name}! 👋\n\n"
        "Eu recebo o seu <b>ID de instalação (IID)</b> e consulto o serviço de ativação autorizado "
        "para obter o <b>ID de confirmação (CID)</b>.\n\n"
        "Você pode:\n"
        "• <b>digitar ou colar</b> o IID aqui na conversa;\n"
        "• <b>enviar uma foto ou print</b> da tela onde o IID aparece.\n\n"
        "Escolha uma opção abaixo para começar."
    )
    banner = {"demo": DEMO_BANNER, "staging": STAGING_BANNER}.get(env)
    return f"{banner}\n\n{text}" if banner else text


HELP = (
    "<b>Como usar</b>\n\n"
    "1️⃣ Abra a tela de ativação por telefone e localize o <b>ID de instalação</b> "
    "(9 blocos de números).\n"
    "2️⃣ Envie o código aqui — pode ser com espaços, hífens ou tudo junto. Exemplo:\n"
    "<code>1234567 1234567 1234567 1234567 1234567 1234567 1234567 1234567 1234567</code>\n"
    "3️⃣ Ou mande uma <b>foto nítida</b> ou um <b>print</b> da tela. Eu leio o número e peço sua confirmação.\n"
    "4️⃣ Aguarde a resposta com o resultado.\n\n"
    "<b>Comandos</b>\n"
    "/start — menu principal\n"
    "/help — esta ajuda\n"
    "/status — seus últimos pedidos e situação do serviço\n"
    "/cancel — cancela a operação em andamento\n\n"
    "🔒 Por segurança, guardamos apenas uma versão mascarada do seu código."
)

ASK_IID = (
    "✍️ Envie agora o seu <b>ID de instalação</b>.\n"
    "Ele tem 63 dígitos (9 blocos de 7) ou 54 dígitos (9 blocos de 6). "
    "Pode colar com espaços ou hífens, eu organizo para você."
)
ASK_IMAGE = (
    "📸 Envie uma <b>foto</b> ou <b>print</b> da tela onde aparece o ID de instalação.\n\n"
    "Dicas para uma boa leitura:\n"
    "• enquadre apenas os números;\n"
    "• evite reflexos e sombras;\n"
    "• mantenha a câmera firme e o texto em foco."
)

PROCESSING = "⏳ Recebi seu código <code>{masked}</code>. Consultando o serviço, aguarde um instante..."
READING_IMAGE = "🔎 Lendo a imagem, só um momento..."

RESULT_SUCCESS = "✅ <b>Pronto!</b> Seu ID de confirmação:\n\n<code>{cid}</code>\n\nIID: <code>{masked}</code>"
RESULT_SUCCESS_DEMO = (
    "🧪 <b>Resultado simulado (teste)</b>\n\n"
    "<code>{cid}</code>\n\n"
    "⚠️ Este <b>não é</b> um ID de confirmação válido. Ele serve apenas para testar o funcionamento do bot.\n"
    "IID: <code>{masked}</code>"
)
RESULT_REJECTED = (
    "❌ O serviço de ativação <b>não aceitou</b> este ID de instalação.\n"
    "Confira se o código foi digitado corretamente e se a licença é válida para ativação por telefone."
)
RESULT_REJECTED_DEMO = "🧪 <b>Rejeição simulada (teste).</b>\n\n" + RESULT_REJECTED
RESULT_FAILED = (
    "⚠️ Não consegui concluir a consulta agora por uma instabilidade no serviço.\n"
    "Tente novamente em alguns minutos."
)
RESULT_TIMEOUT = "⌛ O serviço demorou demais para responder. Tente novamente em alguns minutos."
RESULT_UNAVAILABLE = (
    "🚧 O serviço de consulta está <b>temporariamente indisponível</b>.\n"
    "Estamos finalizando a integração com o provedor autorizado. Tente novamente mais tarde."
)

INVALID = {
    "empty": "Não encontrei nenhum número na sua mensagem. Envie o ID de instalação ou use /help.",
    "invalid_chars": (
        "😕 O ID de instalação deve conter <b>apenas números</b> (espaços e hífens são permitidos).\n"
        "Confira o código e envie novamente."
    ),
    "invalid_length": (
        "😕 O código enviado tem <b>{digits} dígitos</b>, mas o ID de instalação deve ter "
        "<b>63</b> (9 blocos de 7) ou <b>54</b> (9 blocos de 6).\n"
        "Verifique se nenhum bloco ficou faltando ou repetido."
    ),
    "repetitive": "😕 Esse código não parece um ID de instalação real. Confira e envie novamente.",
}
TEXT_TOO_LONG = "😕 Mensagem longa demais. Envie apenas o ID de instalação."

RATE_LIMITED = "🐢 Você fez muitos pedidos em pouco tempo. Aguarde cerca de <b>{seconds} segundos</b> e tente novamente."
USER_BUSY = "⏳ Ainda estou processando seu pedido anterior. Aguarde a resposta antes de enviar outro."
DUPLICATE = "⏳ Este mesmo código já está sendo processado. Aguarde a resposta."
SHUTTING_DOWN = "🔄 O bot está reiniciando. Tente novamente em alguns instantes."
MAINTENANCE = "🛠️ Estamos em <b>manutenção</b> no momento. Volte em breve, por favor."
BLOCKED = "🚫 Seu acesso a este bot foi suspenso. Se acha que é um engano, entre em contato com o suporte."
GENERIC_ERROR = "😓 Ocorreu um erro inesperado. Já registramos o problema. Tente novamente em instantes."
UNSUPPORTED_MESSAGE = "Envie o ID de instalação em texto ou uma imagem com ele. Use /help se precisar."
UNKNOWN_COMMAND = "Não conheço esse comando. Use /help para ver as opções."

CANCELLED = "👍 Operação cancelada. Quando quiser, é só enviar um novo código."
NOTHING_TO_CANCEL = "Não há nenhuma operação pendente para cancelar."
CANCEL_WHILE_PROCESSING = (
    "⏳ Seu pedido já foi enviado ao serviço e não pode ser interrompido. A resposta chega em instantes."
)

# OCR
OCR_FOUND = (
    "🔎 Encontrei este ID de instalação na imagem:\n\n<code>{formatted}</code>\n\n"
    "Confira com atenção. <b>Os números estão corretos?</b>"
)
OCR_FOUND_BLURRY_NOTE = "\n\n⚠️ A imagem parece um pouco desfocada, então revise cada bloco."
OCR_MULTIPLE = "🔎 Encontrei mais de um número possível na imagem. Toque no correto:"
OCR_MULTIPLE_ITEM = "{i}. <code>{formatted}</code>"
OCR_NOT_FOUND = (
    "😕 Não consegui identificar um ID de instalação nesta imagem.\n"
    "Tente uma foto mais nítida, mais próxima e sem reflexos, ou digite o código."
)
OCR_NOT_FOUND_BLURRY = (
    "😕 A imagem parece <b>desfocada ou tremida</b> e não consegui ler o código.\n"
    "Tire outra foto com a câmera firme e o texto em foco, ou digite o código."
)
OCR_INVALID_IMAGE = "😕 Não consegui abrir esse arquivo. Envie uma imagem em JPG ou PNG."
OCR_TOO_SMALL = "😕 A imagem é pequena demais para leitura. Envie uma foto ou print com maior resolução."
OCR_TOO_LARGE = "😕 A imagem é grande demais (máximo de {mb} MB). Envie uma versão menor."
OCR_ENGINE_UNAVAILABLE = (
    "🚧 A leitura de imagens está indisponível no momento. Por favor, digite o código manualmente."
)
OCR_ERROR = "😓 Tive um problema ao ler a imagem. Tente novamente ou digite o código."
OCR_EXPIRED = "⌛ Essa confirmação expirou. Envie a imagem ou o código novamente."
OCR_REJECTED_BY_USER = "Tudo bem! Envie outra imagem ou digite o código manualmente."
OCR_RATE_LIMITED = "🐢 Muitas imagens em pouco tempo. Aguarde cerca de <b>{seconds} segundos</b>."

STATUS_HEADER = "📊 <b>Seu status</b>\n"
STATUS_SERVICE = {
    "demo": "Serviço: 🧪 modo demonstração (resultados simulados)",
    "staging": "Serviço: 🧪 ambiente de teste (API de testes)",
    "online": "Serviço: 🟢 disponível",
    "unavailable": "Serviço: 🔴 temporariamente indisponível",
    "maintenance": "Serviço: 🛠️ em manutenção",
}
STATUS_EMPTY = "Você ainda não fez nenhum pedido."
STATUS_PROCESSING = "⏳ Você tem um pedido sendo processado agora."

STATUS_LABELS = {
    "processing": "⏳ processando",
    "success": "✅ concluído",
    "rejected": "❌ recusado",
    "failed": "⚠️ falhou",
    "unavailable": "🚧 indisponível",
}

MENU_HINT = "O que deseja fazer?"
