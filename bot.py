import os
import re
import json
import time
import logging
import threading
from datetime import datetime, timezone
from urllib.parse import unquote

import requests
from bs4 import BeautifulSoup
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import ApplicationBuilder, ContextTypes, CommandHandler, MessageHandler, filters, CallbackQueryHandler, ConversationHandler

# Configuración de logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Constantes
BOT_TOKEN = os.getenv('BOT_TOKEN', '8768900516:AAFILD7f2aS4JVM7OapMDdL8BPH_0Tb1GVY')
PORT = int(os.getenv('PORT', 8080))

# URL base para la API de tokens NFT
NFTOKEN_API_URL = "https://www.netflix.com/api/shield/auth/v2/generate-token"
HEADERS_BASE = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': '*/*',
    'Accept-Language': 'en-US,en;q=0.9',
    'Connection': 'keep-alive',
    'Sec-Fetch-Dest': 'empty',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Site': 'same-origin'
}

# Estado de los usuarios para evitar spam
user_requests = {}
SPAM_THRESHOLD = 5
SPAM_WINDOW = 60  # segundos

# Estados para el flujo de conversación
FORMAT_CHOSEN, COOKIE_INPUT, PROCESSING = range(3)


def load_proxies():
    """Carga proxies desde el archivo proxies.txt"""
    proxies_list = []
    try:
        with open('proxies.txt', 'r') as f:
            for line in f:
                proxy = line.strip()
                if proxy and ':' in proxy:
                    proxies_list.append(proxy)
    except FileNotFoundError:
        logger.warning("Archivo proxies.txt no encontrado")
    return proxies_list


def get_random_proxy(proxies):
    """Obtiene un proxy aleatorio de la lista"""
    if not proxies:
        return None
    proxy = proxies[0]  # Usar siempre el primero o rotar si se desea
    return {
        'http': f'http://{proxy}',
        'https': f'http://{proxy}'
    }


def parse_cookies(cookie_text):
    """
    Parsea cookies en varios formatos y devuelve un diccionario con los valores clave.
    """
    cookies = {}
    
    # Intentar detectar el formato
    cookie_text = cookie_text.strip()
    
    # Formato JSON Array
    if cookie_text.startswith('[') and cookie_text.endswith(']'):
        try:
            data = json.loads(cookie_text)
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and 'name' in item and 'value' in item:
                        cookies[item['name']] = item['value']
            elif isinstance(data, dict):
                cookies.update(data)
            return cookies
        except json.JSONDecodeError:
            pass
    
    # Formato Netscape (tabulado o espaciado)
    if '\t' in cookie_text or (cookie_text.count('\n') > 0 and any(line.startswith('.netflix.com') for line in cookie_text.split('\n'))):
        lines = cookie_text.strip().split('\n')
        for line in lines:
            parts = line.split()
            if len(parts) >= 7 and parts[0].startswith('.netflix.com'):
                name = parts[5]
                value = parts[6]
                cookies[name] = value
        return cookies
    
    # Formato Raw Cookie Header
    if cookie_text.startswith('Cookie:') or 'Cookie:' in cookie_text:
        match = re.search(r'Cookie:\s*(.*)', cookie_text)
        if match:
            cookie_header = match.group(1).strip()
            pairs = cookie_header.split(';')
            for pair in pairs:
                if '=' in pair:
                    name, value = pair.strip().split('=', 1)
                    cookies[name] = value
            return cookies
    
    # Formato Key=Value simple
    if '=' in cookie_text and ';' in cookie_text:
        pairs = cookie_text.split(';')
        for pair in pairs:
            if '=' in pair:
                name, value = pair.strip().split('=', 1)
                cookies[name] = value
        return cookies
    
    # Si nada funciona, intentar parsear como key=value sin punto y coma
    if '=' in cookie_text:
        pairs = cookie_text.replace(',', ';').split(';')
        for pair in pairs:
            if '=' in pair:
                name, value = pair.strip().split('=', 1)
                if name and value:
                    cookies[name] = value
        return cookies
    
    return cookies


def extract_nftoken(cookies):
    """Extrae el valor de NetflixId para generar el nftoken"""
    netflix_id = cookies.get('NetflixId') or cookies.get('dsca')
    if not netflix_id:
        return None
    return netflix_id


async def generate_nftoken(netflix_id, device_type="desktop"):
    """Genera un nftoken usando la API de Netflix"""
    try:
        # Preparar la solicitud
        url = f"https://www.netflix.com/api/shield/auth/v2/generate-token"
        
        headers = HEADERS_BASE.copy()
        headers['Content-Type'] = 'application/json; charset=utf-8'
        
        # Cuerpo de la solicitud
        body = {
            "propertySet": "com.netflix.npnts property",
            "properties": {
                "type": "device_granted",
                "device": {
                    "id": "nfvdid",
                    "value": "generated"
                },
                "account": {
                    "id": netflix_id
                }
            },
            "expiresIn": 3600
        }
        
        # Enviar la solicitud
        response = requests.post(
            url,
            headers=headers,
            json=body,
            timeout=15
        )
        
        if response.status_code == 200:
            data = response.json()
            token = data.get('token')
            if token:
                return token
        
        return None
    except Exception as e:
        logger.error(f"Error generating nftoken: {str(e)}")
        return None


async def fetch_account_details(cookies, nftoken):
    """Obtiene los detalles de la cuenta accediendo a la página de perfil"""
    try:
        # URL de la página de perfil
        url = "https://www.netflix.com/profiles/1"
        
        headers = HEADERS_BASE.copy()
        headers['Cookie'] = "; ".join([f"{k}={v}" for k, v in cookies.items()])
        headers['Authorization'] = f"Bearer {nftoken}"
        
        # Hacer la solicitud
        response = requests.get(url, headers=headers, timeout=15)
        
        if response.status_code != 200:
            return None
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Extraer información del perfil
        info = {}
        
        # Nombre del perfil
        profile_name_elem = soup.find('h1', class_=re.compile(r'ProfilePageHeader|ProfileName'))
        if profile_name_elem:
            info['profile_name'] = profile_name_elem.get_text(strip=True)
        
        # Buscar elementos que contengan información de la cuenta
        # Esta es una aproximación ya que la estructura HTML puede cambiar
        
        # Intentar encontrar metadatos o datos incrustados
        script_tags = soup.find_all('script', type="application/ld+json")
        for script in script_tags:
            try:
                data = json.loads(script.string)
                if 'Person' in str(data):
                    info['account_name'] = data.get('name', '')
                    info['email'] = data.get('email', '')
            except:
                pass
        
        # Si no se encuentra por JSON-LD, buscar en el DOM
        if not info.get('account_name'):
            # Buscar elementos comunes de perfil
            meta_tags = soup.find_all('meta')
            for meta in meta_tags:
                if meta.get('name') == 'description':
                    desc = meta.get('content', '')
                    # Intentar extraer nombre del email
                    email_match = re.search(r'[\w\.-]+@[\w\.-]+', desc)
                    if email_match:
                        info['email'] = email_match.group(0)
        
        # Información de suscripción (generalmente en otra página o API)
        # Acceder a la página de membresía
        membership_url = "https://www.netflix.com/membership"
        mem_response = requests.get(membership_url, headers=headers, timeout=15)
        
        if mem_response.status_code == 200:
            mem_soup = BeautifulSoup(mem_response.text, 'html.parser')
            
            # Buscar información de plan
            plan_elements = mem_soup.find_all(class_=re.compile(r'PlanType|SubscriptionPlan|MembershipPlan'))
            for elem in plan_elements:
                text = elem.get_text(strip=True)
                if any(plan in text.upper() for plan in ['BASIC', 'STANDARD', 'PREMIUM']):
                    info['plan_type'] = text
                    break
            
            # Buscar precio
            price_elements = mem_soup.find_all(class_=re.compile(r'Price|Amount|Cost'))
            for elem in price_elements:
                text = elem.get_text(strip=True)
                if '$' in text or '€' in text:
                    info['plan_price'] = text
                    break
        
        # Calidad de video máxima
        quality_elem = soup.find(class_=re.compile(r'VideoQuality|StreamingQuality'))
        if quality_elem:
            info['video_quality'] = quality_elem.get_text(strip=True)
        
        # Número de dispositivos simultáneos
        streams_elem = soup.find(class_=re.compile(r'Streams|ConcurrentStreams'))
        if streams_elem:
            streams_text = streams_elem.get_text(strip=True)
            streams_match = re.search(r'(\d+)', streams_text)
            if streams_match:
                info['max_streams'] = streams_match.group(1)
        
        # Método de pago
        payment_elem = soup.find(class_=re.compile(r'PaymentMethod|CardNumber'))
        if payment_elem:
            info['payment_method'] = payment_elem.get_text(strip=True)
        
        # Número de teléfono
        phone_elem = soup.find(class_=re.compile(r'PhoneNumber|Phone'))
        if phone_elem:
            info['phone'] = phone_elem.get_text(strip=True)
        
        # País
        country_elem = soup.find(class_=re.compile(r'Country|Region'))
        if country_elem:
            info['country'] = country_elem.get_text(strip=True)
        
        # Fecha de creación
        created_elem = soup.find(class_=re.compile(r'MemberSince|CreatedDate'))
        if created_elem:
            info['member_since'] = created_elem.get_text(strip=True)
        
        # Próximo cobro
        billing_elem = soup.find(class_=re.compile(r'NextBilling|NextCharge'))
        if billing_elem:
            info['next_billing'] = billing_elem.get_text(strip=True)
        
        # Estado de verificación
        verified_email = soup.find(class_=re.compile(r'EmailVerified|IsEmailVerified'))
        if verified_email:
            info['email_verified'] = verified_email.get_text(strip=True).lower() in ['true', 'yes', 'verified']
        
        verified_phone = soup.find(class_=re.compile(r'PhoneVerified|IsPhoneVerified'))
        if verified_phone:
            info['phone_verified'] = verified_phone.get_text(strip=True).lower() in ['true', 'yes', 'verified']
        
        # Estado de retención de pago
        hold_elem = soup.find(class_=re.compile(r'PaymentHold|HoldStatus'))
        if hold_elem:
            info['payment_hold'] = hold_elem.get_text(strip=True).lower() in ['true', 'yes', 'active']
        
        return info if info else None
        
    except Exception as e:
        logger.error(f"Error fetching account details: {str(e)}")
        return None


async def get_profiles(cookies, nftoken):
    """Obtiene la lista de perfiles de la cuenta"""
    try:
        url = "https://www.netflix.com/profiles/1"
        headers = HEADERS_BASE.copy()
        headers['Cookie'] = "; ".join([f"{k}={v}" for k, v in cookies.items()])
        headers['Authorization'] = f"Bearer {nftoken}"
        
        response = requests.get(url, headers=headers, timeout=15)
        
        if response.status_code != 200:
            return []
        
        soup = BeautifulSoup(response.text, 'html.parser')
        profiles = []
        
        # Buscar enlaces de perfiles
        profile_links = soup.find_all('a', href=re.compile(r'/profiles/\d+'))
        for link in profile_links:
            profile_name = link.get_text(strip=True)
            profile_id = re.search(r'/profiles/(\d+)', link.get('href', ''))
            if profile_id:
                profiles.append({
                    'id': profile_id.group(1),
                    'name': profile_name
                })
        
        return profiles if profiles else []
        
    except Exception as e:
        logger.error(f"Error getting profiles: {str(e)}")
        return []


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando /start"""
    keyboard = [
        [InlineKeyboardButton("🔍 Verificar Cookie", callback_data='check_cookie')],
        [InlineKeyboardButton("❓ Ayuda", callback_data='help')],
        [InlineKeyboardButton("ℹ️ Sobre Nosotros", callback_data='about')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    welcome_message = (
        "🎬 *Bienvenido al Bot Verificador de Cookies de Netflix*\n\n"
        "Envía tus cookies en cualquier formato soportado y obtén:\n"
        "• Validación instantánea\n"
        "• Enlaces de sesión para móvil, escritorio y TV\n"
        "• Detalles completos de la cuenta\n\n"
        "**Formatos soportados:**\n"
        "• Raw Cookie Header\n"
        "• Netscape Export\n"
        "• JSON Array\n"
        "• Key=Value Pairs\n\n"
        "¡Pulsa 'Verificar Cookie' para empezar!"
    )
    await update.message.reply_text(welcome_message, parse_mode='Markdown', reply_markup=reply_markup)


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Maneja los clics en los botones"""
    query = update.callback_query
    await query.answer()
    
    if query.data == 'check_cookie':
        keyboard = [
            [InlineKeyboardButton("📝 Raw Cookie Header", callback_data='format_raw')],
            [InlineKeyboardButton("📄 Netscape Export", callback_data='format_netscape')],
            [InlineKeyboardButton("📦 JSON Array", callback_data='format_json')],
            [InlineKeyboardButton("🔑 Key=Value Pairs", callback_data='format_keyvalue')]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await query.edit_message_text(
            "📋 *Selecciona el formato de tus cookies:*\n\n"
            "El bot detectará automáticamente el formato si no estás seguro.",
            parse_mode='Markdown',
            reply_markup=reply_markup
        )
        
    elif query.data == 'help':
        help_message = (
            "📖 *Ayuda del Bot*\n\n"
            "**Cómo usar:**\n"
            "1. Elige el formato de tus cookies\n"
            "2. Pega tus cookies en el chat\n"
            "3. Recibirás los resultados con enlaces y detalles\n\n"
            "**Formatos aceptados:**\n"
            "• `Cookie: NetflixId=xxx; SecureNetflixId=yyy`\n"
            "• Formato Netscape (.netflix.com TRUE / ...)\n"
            "• JSON: [{\"name\": \"NetflixId\", \"value\": \"xxx\"}]\n"
            "• Clave=Valor: NetflixId=xxx; SecureNetflixId=yyy\n\n"
            "**Información obtenida:**\n"
            "• Estado de la cookie\n"
            "• Enlaces de sesión (móvil, escritorio, TV)\n"
            "• Nombre del perfil\n"
            "• Plan de suscripción\n"
            "• Calidad de video máxima\n"
            "• Número de streams simultáneos\n"
            "• Métodos de pago\n"
            "• Y más...\n\n"
            "¡Diviértete viendo Netflix!"
        )
        await query.edit_message_text(help_message, parse_mode='Markdown')
        
    elif query.data == 'about':
        about_message = (
            "ℹ️ *Sobre Nosotros*\n\n"
            "Este bot fue creado para facilitar la verificación de cookies de Netflix.\n"
            "Desarrollado por @ansibot8-prog\n\n"
            "© 2026 Todos los derechos reservados."
        )
        await query.edit_message_text(about_message, parse_mode='Markdown')
        
    elif query.data.startswith('format_'):
        format_type = query.data.split('_')[1]
        keyboard = [
            [InlineKeyboardButton("🔙 Volver", callback_data='back_to_format')]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        format_instructions = {
            'raw': "📝 *Formato Raw Cookie Header*\n\n"
                   "Pega tu cookie en este formato:\n"
                   "`Cookie: NetflixId=xxx; SecureNetflixId=yyy; nfvdid=zzz`",
            'netscape': "📄 *Formato Netscape Export*\n\n"
                       "Pega tus cookies en formato Netscape:\n"
                       ".netflix.com\tTRUE\t/\tTRUE\t1735689600\tNetflixId\tabc123\n"
                       ".netflix.com\tTRUE\t/\tTRUE\t1735689600\tSecureNetflixId\tdef456",
            'json': "📦 *Formato JSON Array*\n\n"
                   "Pega tus cookies en formato JSON:\n"
                   '[{"name": "NetflixId", "value": "abc123"}, {"name": "SecureNetflixId", "value": "def456"}]',
            'keyvalue': "🔑 *Formato Key=Value Pairs*\n\n"
                       "Pega tus cookies en formato clave=valor:\n"
                       "`NetflixId=abc123; SecureNetflixId=def456; nfvdid=ghi789`"
        }
        
        await query.edit_message_text(
            f"{format_instructions.get(format_type, 'Selecciona un formato válido.')}\n\n"
            "*Ahora pega tus cookies en el chat.*",
            parse_mode='Markdown',
            reply_markup=reply_markup
        )
        
        # Guardar el formato elegido en el contexto del usuario
        context.user_data['selected_format'] = format_type
        
    elif query.data == 'back_to_format':
        keyboard = [
            [InlineKeyboardButton("📝 Raw Cookie Header", callback_data='format_raw')],
            [InlineKeyboardButton("📄 Netscape Export", callback_data='format_netscape')],
            [InlineKeyboardButton("📦 JSON Array", callback_data='format_json')],
            [InlineKeyboardButton("🔑 Key=Value Pairs", callback_data='format_keyvalue')]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await query.edit_message_text(
            "📋 *Selecciona el formato de tus cookies:*\n\n"
            "El bot detectará automáticamente el formato si no estás seguro.",
            parse_mode='Markdown',
            reply_markup=reply_markup
        )


async def cookie_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Maneja la entrada de texto después de elegir un formato"""
    user_id = update.effective_user.id
    now = time.time()
    
    # Control de spam
    if user_id in user_requests:
        user_requests[user_id] = [t for t in user_requests[user_id] if now - t < SPAM_WINDOW]
        if len(user_requests[user_id]) >= SPAM_THRESHOLD:
            await update.message.reply_text("⚠️ Demasiadas peticiones. Espera un momento.")
            return
        user_requests[user_id].append(now)
    else:
        user_requests[user_id] = [now]
    
    # Obtener el texto del mensaje
    cookie_text = update.message.text.strip()
    
    if not cookie_text:
        await update.message.reply_text("📝 Por favor, envía tus cookies.")
        return
    
    # Mostrar mensaje de procesamiento
    processing_msg = await update.message.reply_text("🔍 Verificando cookie...")
    
    try:
        # Parsear las cookies
        cookies = parse_cookies(cookie_text)
        
        if not cookies:
            await processing_msg.edit_text("❌ No se pudieron parsear las cookies. Formato inválido.")
            return
        
        # Extraer NetflixId
        netflix_id = extract_nftoken(cookies)
        if not netflix_id:
            await processing_msg.edit_text("❌ No se encontró NetflixId en las cookies.")
            return
        
        # Generar nftokens para diferentes dispositivos
        mobile_token = await generate_nftoken(netflix_id, "mobile")
        desktop_token = await generate_nftoken(netflix_id, "desktop")
        tv_token = await generate_nftoken(netflix_id, "tv")
        
        # Construir URLs de sesión
        mobile_url = f"https://www.netflix.com/browse?token={mobile_token}" if mobile_token else "No disponible"
        desktop_url = f"https://www.netflix.com/browse?token={desktop_token}" if desktop_token else "No disponible"
        tv_url = f"https://www.netflix.com/tv?token={tv_token}" if tv_token else "No disponible"
        
        # Obtener detalles de la cuenta
        account_info = await fetch_account_details(cookies, desktop_token or mobile_token)
        
        # Obtener lista de perfiles
        profiles = await get_profiles(cookies, desktop_token or mobile_token)
        
        # Construir mensaje de respuesta
        response = "✅ *Cookie Válida*\n\n"
        response += f"📱 *Móvil:* {mobile_url}\n"
        response += f"🖥️ *Escritorio:* {desktop_url}\n"
        response += f"📺 *TV:* {tv_url}\n\n"
        
        if account_info:
            response += "*Detalles de la Cuenta:*\n"
            response += f"👤 *Nombre:* {account_info.get('profile_name', 'N/A')}\n"
            response += f"📧 *Email:* {account_info.get('email', 'N/A')}\n"
            response += f"🌍 *País:* {account_info.get('country', 'N/A')}\n"
            response += f"💳 *Plan:* {account_info.get('plan_type', 'N/A')}\n"
            response += f"💰 *Precio:* {account_info.get('plan_price', 'N/A')}\n"
            response += f"🎬 *Calidad:* {account_info.get('video_quality', 'N/A')}\n"
            response += f"📺 *Streams:* {account_info.get('max_streams', 'N/A')}\n"
            response += f"💳 *Pago:* {account_info.get('payment_method', 'N/A')}\n"
            response += f"📞 *Teléfono:* {account_info.get('phone', 'N/A')}\n"
            response += f"📅 *Miembro desde:* {account_info.get('member_since', 'N/A')}\n"
            response += f"📆 *Próximo cobro:* {account_info.get('next_billing', 'N/A')}\n"
            response += f"✉️ *Email verificado:* {'Sí' if account_info.get('email_verified') else 'No'}\n"
            response += f"📱 *Teléfono verificado:* {'Sí' if account_info.get('phone_verified') else 'No'}\n"
            response += f"⏸️ *Retención de pago:* {'Sí' if account_info.get('payment_hold') else 'No'}\n"
        else:
            response += "\n⚠️ No se pudieron obtener todos los detalles de la cuenta.\n"
        
        if profiles:
            response += "\n*Perfiles:*\n"
            for i, profile in enumerate(profiles[:5], 1):  # Limitar a 5 perfiles
                response += f"{i}. {profile['name']}\n"
            if len(profiles) > 5:
                response += f"... y {len(profiles) - 5} más\n"
        
        # Crear botones para copiar enlaces
        keyboard = [
            [InlineKeyboardButton("📋 Copiar Móvil", switch_inline_query_current_chat=mobile_url)],
            [InlineKeyboardButton("🖥️ Copiar Escritorio", switch_inline_query_current_chat=desktop_url)],
            [InlineKeyboardButton("📺 Copiar TV", switch_inline_query_current_chat=tv_url)]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await processing_msg.edit_text(response, parse_mode='Markdown', reply_markup=reply_markup)
        
    except Exception as e:
        logger.error(f"Error checking cookie: {str(e)}", exc_info=True)
        await processing_msg.edit_text(f"❌ Error inesperado: {str(e)}")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando /help"""
    help_message = (
        "📖 *Ayuda del Bot*\n\n"
        "**Cómo usar:**\n"
        "1. Envía tus cookies de Netflix\n"
        "2. El bot las verificará automáticamente\n"
        "3. Recibirás los resultados con enlaces y detalles\n\n"
        "**Formatos aceptados:**\n"
        "• `Cookie: NetflixId=xxx; SecureNetflixId=yyy`\n"
        "• Formato Netscape (.netflix.com TRUE / ...)\n"
        "• JSON: [{\"name\": \"NetflixId\", \"value\": \"xxx\"}]\n"
        "• Clave=Valor: NetflixId=xxx; SecureNetflixId=yyy\n\n"
        "**Información obtenida:**\n"
        "• Estado de la cookie\n"
        "• Enlaces de sesión (móvil, escritorio, TV)\n"
        "• Nombre del perfil\n"
        "• Plan de suscripción\n"
        "• Calidad de video máxima\n"
        "• Número de streams simultáneos\n"
        "• Métodos de pago\n"
        "• Y más...\n\n"
        "¡Diviértete viendo Netflix!"
    )
    await update.message.reply_text(help_message, parse_mode='Markdown')


async def health_check(request):
    """Endpoint de salud para Flask"""
    return {
        'status': 'healthy',
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'bot_active': True
    }


def run_flask_server():
    """Ejecuta el servidor Flask en un hilo separado"""
    from flask import Flask, jsonify
    
    app = Flask(__name__)
    
    @app.route('/')
    def index():
        return jsonify({
            'message': 'Netflix Cookie Checker Bot',
            'version': '1.0',
            'endpoints': ['/health']
        })
    
    @app.route('/health')
    def health():
        return jsonify({
            'status': 'ok',
            'uptime': 'running'
        })
    
    app.run(host='0.0.0.0', port=PORT, threaded=True)


def main():
    """Función principal para iniciar el bot"""
    # Cargar proxies
    proxies = load_proxies()
    logger.info(f"Cargados {len(proxies)} proxies")
    
    # Iniciar servidor Flask en un hilo separado
    flask_thread = threading.Thread(target=run_flask_server, daemon=True)
    flask_thread.start()
    logger.info("Servidor Flask iniciado")
    
    # Configurar el bot de Telegram
    application = ApplicationBuilder().token(BOT_TOKEN).build()
    
    # Handlers
    application.add_handler(CommandHandler('start', start))
    application.add_handler(CommandHandler('help', help_command))
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, cookie_input))
    
    # Iniciar el polling
    logger.info("Bot iniciado en modo polling")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
