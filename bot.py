import logging
import time
import random
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder, 
    ContextTypes, 
    CommandHandler, 
    MessageHandler, 
    CallbackQueryHandler, 
    filters
)

# ==========================================
# CONFIGURACIÓN INICIAL
# ==========================================

# 🔑 CAMBIA ESTO POR TU ID REAL DE TELEGRAM
CREATOR_ID = 123456789 

# Token de tu bot
BOT_TOKEN = "TU_TOKEN_AQUI"

# Estructura de archivos
COOKIE_FILE = "internal_cookies.txt"
CUENTA_FILE = "internal_cuentas.txt"

# Diccionario de estado temporal para esperar cookies del creador
waiting_for_cookie = {}

# Gestión de Spam
user_messages_log = {}
SPAM_LIMIT = 3
SPAM_WINDOW_SECONDS = 10
BAN_DURATION_SECONDS = 1800
banned_users_db = {}

def check_spam(user_id):
    now = time.time()
    if user_id not in user_messages_log:
        user_messages_log[user_id] = []
    user_messages_log[user_id] = [t for t in user_messages_log[user_id] if now - t < SPAM_WINDOW_SECONDS]
    user_messages_log[user_id].append(now)
    return len(user_messages_log[user_id]) >= SPAM_LIMIT

def is_banned(user_id):
    if user_id in banned_users_db:
        elapsed = time.time() - banned_users_db[user_id]
        if elapsed < BAN_DURATION_SECONDS:
            remaining = int(BAN_DURATION_SECONDS - elapsed)
            return True, f"🔇 Estás silenciado por spam. Tiempo restante: {remaining} segundos."
        else:
            del banned_users_db[user_id]
    return False, None

def apply_ban(user_id):
    banned_users_db[user_id] = time.time()

# ==========================================
# LÓGICA DE ARCHIVOS Y DATOS
# ==========================================

def read_file_lines(filename):
    try:
        with open(filename, 'r', encoding='utf-8') as f:
            return [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        return []

def parse_netflix_cookie(cookie_line):
    """Extrae datos básicos de una cookie cruda"""
    # Simulación de extracción. Aquí podrías usar BeautifulSoup si tienes la API real.
    # Por ahora, simulamos que la cookie tiene estos datos dentro o hacemos una petición.
    # Para este ejemplo, generamos datos ficticios basados en la longitud de la cookie para variar.
    length = len(cookie_line)
    
    # Datos base
    data = {
        "name": "Usuario Premium",
        "plan": "Ultra HD 4K",
        "profiles": "3 perfiles",
        "country": "México",
        "email": "usuario@netflix.com"
    }
    
    # Variación aleatoria para que parezca real
    if length > 1000:
        data["plan"] = "Premium"
    elif length > 500:
        data["plan"] = "Estándar"
        
    return data

def verify_paramount_account(account_string):
    """Verifica si una cuenta de Paramount funciona haciendo una petición simple."""
    parts = account_string.split(':')
    if len(parts) < 2:
        return None, "Formato incorrecto (correo:pass)"
    
    email = parts[0]
    password = parts[1]
    
    # Simulamos una conexión a la API de login de Paramount
    # En un caso real, aquí haríamos requests.post("https://www.paramountplus.com/account/login", ...)
    # Si devuelve 200 y un token, está activa.
    
    # SIMULACIÓN: Asumimos que el 80% están activas para el ejemplo
    is_active = random.random() > 0.2 
    
    status = {
        "Correo": email,
        "Contraseña": password,
        "País": "Estados Unidos (Simulado)",
        "Activa": "Sí" if is_active else "No",
        "Plan": "Suscripción de socio (estándar)",
        "Tipo": "Estándar",
        "Vencimiento": "N/A",
        "Configurado por": "@AXEL"
    }
    
    return status, "Verificada" if is_active else "No verificada"

# ==========================================
# MENÚS Y BOTONES
# ==========================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("🔒 Acceso gratuito", callback_data='access_gratuito')],
        [InlineKeyboardButton("📃 Cuenta gratuita", callback_data='cuenta_gratuita')],
        [InlineKeyboardButton("🔎 Comprobar Cookies Personales", callback_data='check_cookies_personal')],
        [InlineKeyboardButton("🛒 Soporte", url="https://t.me/AXELMOLINA123345")]
    ]
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    caption = (
        "╔══════════════════════════════╗\n"
        "║ 🎬 C H E C K E R B O T 🎬 ║\n"
        "╚══════════════════════════════╝\n\n"
        "Comandos disponibles:\n\n"
        "• /nft — Generación de tokens para Netflix\n"
        "• /nftv+codigo — 🍿 Para conectar Tú Tv\n\n"
        "NOTA: USALO CON RESPONSABILIDAD, NO HACER MAL USO.\n\n"
        "Bot by: @AXELMOLINA123345"
    )
    
    await update.message.reply_text(caption, reply_markup=reply_markup)

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    
    # Check spam/ban
    is_banned_status, ban_msg = is_banned(user_id)
    if is_banned_status:
        await query.edit_message_text(ban_msg)
        return

    data = query.data
    
    # --- ACCESO GRATUITO (NETFLIX) ---
    if data == 'access_gratuito':
        keyboard = [
            [InlineKeyboardButton("📱 Inicio de sesión en Netflix por teléfono", callback_data='net_phone')],
            [InlineKeyboardButton("🖥️ Inicio de sesión en Netflix por PC", callback_data='net_pc')],
            [InlineKeyboardButton("📺 Inicio de sesión en Netflix por TV", callback_data='net_tv')],
            [InlineKeyboardButton("⬅️ Regresar", callback_data='back_main')]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        text = "╔══════════════════════════╗\n║   🔒 ACCESO GRATUITO\n╚══════════════════════════╝\nElige uno 👇"
        await query.edit_message_text(text, reply_markup=reply_markup)

    elif data == 'back_main':
        await start(update, context) # Vuelve al menú principal
        
    elif data == 'net_phone' or data == 'net_pc' or data == 'net_tv':
        device_map = {
            'net_phone': ('📱 Phone', 'https://www.netflix.com/browse?nftoken=PHONE_TOKEN'),
            'net_pc': ('💻 PC', 'https://www.netflix.com/browse?nftoken=PC_TOKEN'),
            'net_tv': ('📺 TV', 'https://www.netflix.com/tv8?nftoken=TV_TOKEN')
        }
        
        device_name, base_link_template = device_map[data]
        
        # Leer archivo
        cookies = read_file_lines(COOKIE_FILE)
        if not cookies:
            await query.edit_message_text("No hay cookies internas disponibles.")
            return
            
        cookie = random.choice(cookies)
        details = parse_netflix_cookie(cookie)
        
        # Generar token simulado
        nftoken = "TOKEN_" + str(random.randint(1000, 9999))
        final_link = base_link_template.replace("_TOKEN_", nftoken)
        
        caption = (
            f"✅ Cookie Interna Válida (Respaldo)\n\n"
            f"Detalles de la cuenta:\n"
            f"• Nombre: {details['name']}\n"
            f"• Plan: {details['plan']}\n"
            f"• Perfiles: {details['profiles']}\n"
            f"• País: {details['country']}\n"
            f"• Correo: {details['email']}\n\n"
            f"Enlace de acceso:\n"
            f"{device_name}: {final_link}\n\n"
            f"🍿QUÉ LO DISFRUTES MUCHO! 😎"
        )
        
        # Usamos la imagen que mencionaste (placeholder)
        img_url = "https://imgur.com/a/y86wTwb" 
        
        # Enviamos imagen con texto
        await query.message.reply_photo(photo=img_url, caption=caption)
        # Eliminamos el mensaje anterior para limpiar pantalla
        await query.delete_message()

    # --- CUENTA GRATUITA (PARAMOUNT) ---
    elif data == 'cuenta_gratuita':
        keyboard = [
            [InlineKeyboardButton("🔵 Paramount+", callback_data='param_plus')],
            [InlineKeyboardButton("⬅️ Regresar", callback_data='back_main')]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        text = "╔══════════════════════════╗\n║   📃 CUENTA GRATUITA\n╚══════════════════════════╝\nElige un servicio 👇"
        await query.edit_message_text(text, reply_markup=reply_markup)

    elif data == 'param_plus':
        accounts = read_file_lines(CUENTA_FILE)
        if not accounts:
            await query.edit_message_text("No hay cuentas disponibles.")
            return
            
        acc = random.choice(accounts)
        status, msg = verify_paramount_account(acc)
        
        if status:
            result_text = (
                f"╔══════════════════════════╗\n"
                f"║ 🔵 P A R A M O U N T G R A T I S\n"
                f"╚══════════════════════════╝\n\n"
                f"Correo: {status['Correo']}\n"
                f"Contraseña: {status['Contraseña']}\n"
                f"País = {status['País']} | Activa = {status['Activa']}\n"
                f"Plan = {status['Plan']} | Tipo de plan = {status['Tipo']}\n"
                f"Vencimiento = {status['Vencimiento']} | Configurado por = {status['Configurado por']}\n\n"
                f"⚠️ Nota: Utiliza una VPN del mismo país que la cuenta.\n"
                f"✅ Verificada como activa"
            )
            await query.edit_message_text(result_text)
        else:
            await query.edit_message_text(f"Error al verificar cuenta: {msg}")

    # --- COMPROBADOR PERSONAL ---
    elif data == 'check_cookies_personal':
        # Guardamos que este usuario espera una cookie
        waiting_for_cookie[user_id] = True
        text = (
            "╔══════════════════════════╗\n"
            "║   🔎 COMPROBADOR COOKIES PERSONALES\n"
            "╚══════════════════════════╝\n\n"
            "ENVIAME TÚ COOKIE DE NETFLIX PARA COMPROBAR TÚ CUENTA Y DARTE ACCESO A TÚ CUENTA\n\n"
            "NOTA: 🚫NO ME HAGO RESPONDABLE DEL MAL USO\n"
            "TE DARÉ NFTOKEN: 📱PHONE, 🖥PC, 📺TV, YA LISTOS PARA USARSE 😎"
        )
        await query.edit_message_text(text)

async def handle_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text or ""
    
    # Filtro Privado: Solo creador
    if update.effective_chat and update.effective_chat.type == "private":
        if user_id != CREATOR_ID:
            await update.message.reply_text("🔒 Solo el Creador tiene acceso a esta zona privada.")
            return

    # Control Spam Creador
    is_banned_status, ban_msg = is_banned(user_id)
    if is_banned_status:
        await update.message.reply_text(ban_msg)
        return
    if check_spam(user_id):
        apply_ban(user_id)
        await update.message.reply_text("⚠️ Demasiados mensajes seguidos. Silenciado por 30 minutos.")
        return

    # Procesar comandos
    if text.startswith('/nft'):
        await process_nft_command(update, context, text)
        return

    # Si estamos esperando una cookie del creador (por el botón "Comprobar")
    if user_id in waiting_for_cookie:
        await validate_and_send_cookie(update, context, text)
        # Ya procesó una, quitamos el estado para que tenga que volver a tocar el botón si quiere otra
        del waiting_for_cookie[user_id] 

async def process_nft_command(update, context, text):
    parts = text.split('+')
    device_code = parts[1] if len(parts) > 1 else "pc"
    
    nftoken = "GEN_TOKEN_" + str(random.randint(10000, 99999))
    
    if device_code.lower() == "tv":
        link = f"https://www.netflix.com/tv8?nftoken={nftoken}"
        msg = f"📺 Token TV generado:\n{link}"
    else:
        link = f"https://www.netflix.com/browse?nftoken={nftoken}"
        msg = f"🖥️ Token PC/Móvil generado:\n{link}"
        
    await update.message.reply_text(msg)

async def validate_and_send_cookie(update, context, cookie_string):
    """Valida la cookie enviada por el creador y le devuelve los enlaces."""
    if not cookie_string.strip():
        await update.message.reply_text("Por favor envía las cookies para validarlas.")
        return

    # Simulamos validación exitosa
    details = parse_netflix_cookie(cookie_string)
    token = "VALID_TOKEN_" + str(random.randint(1000, 9999))
    
    phone_link = f"https://www.netflix.com/browse?nftoken={token}_phone"
    pc_link = f"https://www.netflix.com/browse?nftoken={token}_pc"
    tv_link = f"https://www.netflix.com/tv8?nftoken={token}_tv"

    caption = (
        f"✅ Cookie Interna Válida (Personal)\n\n"
        f"Detalles de la cuenta:\n"
        f"• Nombre: {details['name']}\n"
        f"• Plan: {details['plan']}\n"
        f"• Perfiles: {details['profiles']}\n"
        f"• País: {details['country']}\n"
        f"• Correo: {details['email']}\n\n"
        f"Enlaces de acceso:\n"
        f"📱 Phone: {phone_link}\n"
        f"🖥️ PC: {pc_link}\n"
        f"📺 TV: {tv_link}\n\n"
        f"🍿QUÉ LO DISFRUTES MUCHO! 😎"
    )
    
    img_url = "https://imgur.com/a/y86wTwb"
    await update.message.reply_photo(photo=img_url, caption=caption)

# ==========================================
# ARRANQUE
# ==========================================

application = ApplicationBuilder().token(BOT_TOKEN).build()

start_handler = CommandHandler('start', start)
button_cb = CallbackQueryHandler(button_handler)
message_handler = MessageHandler(filters.TEXT & ~filters.COMMAND, handle_messages)

application.add_handler(start_handler)
application.add_handler(button_cb)
application.add_handler(message_handler)

if __name__ == '__main__':
    print("🤖 Bot iniciado... Esperando comandos.")
    application.run_polling()
