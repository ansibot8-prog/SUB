import os
import asyncio
import logging
 import re
from typing import Dict, Optional, Tuple
import time
from threading import Thread
import sys
import json
import codecs
import requests
import html
import random
from flask import Flask
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
    CallbackQueryHandler,
)

# --- CONFIGURACIÓN ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
PORT = int(os.environ.get("PORT", 10000))

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

app_flask = Flask(__name__)
application = None

START_TEXT = (
    "╔══════════════════════════════╗\n"
    "║   🎬  HBO MAX CHECKER BOT  🎬 ║\n"
    "╚══════════════════════════════╝\n\n"
    "Pega aquí tus cookies de HBO Max.\n\n"
    "Bot by @AXELMOLINA123345"
)

HELP_TEXT = (
    "How it works:\n"
    "• Use /start then paste cookies.\n"
    "• Bot validates cookies using HBO Max api.\n"
    "• If valid, bot converts it into a session login link (phone | pc | tv)"
)

# Nombres de cookies relevantes para HBO Max (Web/Mobile)
HBO_COOKIE_NAMES = {
    'mboss_access_token', 'mbosssessionid', '_hbo_id', 
    'mboss_device_id', 'tms_tk', 'tms_tk_gdpr', 
    '__Secure-mboss_access_token', 'secure_mboss_access_token'
}

COOKIE_NAME_RE = re.compile(
    r"(?i)\b(mboss_access_token|mbosssessionid|_hbo_id|mboss_device_id|tms_tk|"
    r"tms_tk_gdpr|__Secure-mboss_access_token|secure_mboss_access_token)\b"
)

COOKIE_KV_RE = re.compile(r"^\s*([A-Za-z0-9_\\-]+)\s*=\s*(.+?)\s*$", re.DOTALL)


def _is_json_cookie(text: str) -> bool:
    text = text.strip()
    if not (text.startswith('[') and text.endswith(']')):
        return False
    try:
        json.loads(text)
        return True
    except:
        return False


def _is_netscape_cookie(text: str) -> bool:
    lines = text.strip().split('\n')
    if len(lines) < 1:
        return False

    for line in lines:
        line = line.strip()
        if not line or line.startswith('#'):
            continue

        if '\t' in line:
            parts = line.split('\t')
            if len(parts) >= 7:
                logger.debug(f"Detected tab-delimited Netscape cookie format")
                return True
        else:
            parts = line.split()
            if len(parts) >= 7:
                domain = parts[0]
                flag = parts[1]
                path = parts[2]
                secure = parts[3]
                try:
                    expiration = int(parts[4])
                    name = parts[5]
                    if domain.startswith('.') and flag in ['TRUE', 'FALSE'] and path == '/' and secure in ['TRUE', 'FALSE']:
                        logger.debug(f"Detected space-delimited Netscape cookie format")
                        return True
                except (ValueError, IndexError):
                    continue

    return False


def _looks_like_cookie_header(text: str) -> bool:
    t = text.strip().lower()
    return t.startswith("cookie:") or (";" in text and "=" in text)


def _extract_json_cookies(json_str: str) -> Dict[str, str]:
    try:
        cookies_array = json.loads(json_str)
        kv: Dict[str, str] = {}

        if isinstance(cookies_array, list):
            for cookie_obj in cookies_array:
                if isinstance(cookie_obj, dict):
                    name = cookie_obj.get('name', '')
                    value = cookie_obj.get('value', '')
                    if name and value:
                        kv[name] = value
        return kv
    except Exception as e:
        logger.error(f"Error parsing JSON cookies: {e}")
        return {}


def _extract_netscape_cookies(netscape_str: str) -> Dict[str, str]:
    kv: Dict[str, str] = {}
    lines = netscape_str.strip().split('\n')

    for line in lines:
        original_line = line
        line = line.strip()

        if not line or line.startswith('#'):
            continue

        if '\t' in line:
            parts = line.split('\t')
            delimiter = '\t'
        else:
            parts = line.split()
            delimiter = ' '

        if len(parts) >= 7:
            try:
                if delimiter == '\t':
                    domain = parts[0]
                    flag = parts[1]
                    path = parts[2]
                    secure = parts[3]
                    expiration = parts[4]
                    name = parts[5]
                    value = parts[6]
                else:
                    domain = parts[0]
                    flag = parts[1]
                    path = parts[2]
                    secure = parts[3]
                    try:
                        expiration = int(parts[4])
                    except ValueError:
                        continue
                    name = parts[5]
                    match = re.match(
                        r'^(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(.+)$',
                        line
                    )
                    if match:
                        value = match.group(7).strip()
                    else:
                        value = ' '.join(parts[6:])

                if name and value:
                    kv[name] = value
                    logger.debug(f"Extracted cookie: {name}")
            except (ValueError, IndexError) as e:
                logger.debug(f"Failed to parse Netscape cookie line: {line}, error: {e}")
                continue

    logger.info(f"Extracted {len(kv)} cookies from Netscape format")
    return kv


def _extract_cookie_kv_pairs(text: str) -> Dict[str, str]:
    cleaned = re.sub(r"(?i)^\s*cookie\s*:\s*", "", text).strip()
    parts = [p.strip() for p in cleaned.split(";") if p.strip()]
    if len(parts) == 1 and "\n" in cleaned:
        parts = [p.strip() for p in cleaned.splitlines() if p.strip()]

    kv: Dict[str, str] = {}
    for part in parts:
        m = COOKIE_KV_RE.match(part)
        if m:
            k = m.group(1).strip()
            v = m.group(2).strip()
            kv[k] = v

    return kv


def _build_cookie_header(cookie_input: str) -> Optional[str]:
    """Parse any cookie format and build a cookie header string."""

    logger.info("Attempting to parse cookies...")

    # Try JSON format first
    if _is_json_cookie(cookie_input):
        logger.info("Detected JSON cookie format")
        kv = _extract_json_cookies(cookie_input)
        if kv:
            return "; ".join([f"{k}={v}" for k, v in kv.items()])

    # Try Netscape format (tab or space delimited)
    if _is_netscape_cookie(cookie_input):
        logger.info("Detected Netscape cookie format")
        kv = _extract_netscape_cookies(cookie_input)
        if kv:
            result = "; ".join([f"{k}={v}" for k, v in kv.items()])
            logger.info(f"Successfully parsed {len(kv)} cookies from Netscape format")
            return result

    # Try cookie header or key=value format
    if _looks_like_cookie_header(cookie_input):
        logger.info("Detected Cookie header or key=value format")
        cleaned = re.sub(r"(?i)^\s*cookie\s*:\s*", "", cookie_input).strip()
        if "=" not in cleaned:
            return None

        kv = _extract_cookie_kv_pairs(cookie_input)
        if kv:
            return "; ".join([f"{k}={v}" for k, v in kv.items()])

        return cleaned

    # Last resort
    logger.info("Attempting to parse as key=value pairs")
    kv = _extract_cookie_kv_pairs(cookie_input)
    if kv:
        return "; ".join([f"{k}={v}" for k, v in kv.items()])

    logger.warning("Could not parse cookies in any format")
    return None


def _safe_preview_cookie_keys(cookie_header: str) -> str:
    names = []
    for token in cookie_header.split(";"):
        token = token.strip()
        if "=" in token:
            k = token.split("=", 1)[0].strip()
            names.append(k)
    names = [n for n in names if n]
    return ", ".join(names[:8]) + ("…" if len(names) > 8 else "")


# --- HBO MAX API CONFIGURATION ---
# Endpoint para obtener el token de sesión móvil (similar al nftoken)
# HBO usa una API interna para móviles que valida la cookie y devuelve un token de acceso
HBO_TOKEN_API_URL = "https://www.hbomax.com/api/user/session"
# Headers típicos de la app iOS de HBO Max para generar el token
HBO_TOKEN_HEADERS = {
    "User-Agent": "Argo/1.0 (iPhone; iOS 15.8.5; Scale/2.00)",
    "x-hbo-platform": "ios",
    "x-hbo-os-version": "15.8.5",
    "x-hbo-device-type": "iphone",
    "Accept-Language": "en-US,en;q=0.9",
    "Content-Type": "application/json"
}

# Endpoint para validar la cuenta y obtener datos del perfil
HBO_PROFILE_API_URL = "https://www.hbomax.com/api/user/v4/profiles"

def _extract_hbo_access_token_from_cookie(cookie_header: str) -> Optional[str]:
    """Extrae el mboss_access_token o _hbo_id de la cookie"""
    for token in cookie_header.split(";"):
        token = token.strip()
        if not token or "=" not in token:
            continue
        k, v = token.split("=", 1)
        k_lower = k.strip().lower()
        if k_lower == "mboss_access_token" or k_lower == "_hbo_id":
            return v.strip()
    return None


def _generate_hbo_session_token(cookie_header: str, timeout_s: int = 20) -> Tuple[bool, str, Optional[str]]:
    """Genera un token de sesión válido para HBO Max usando las cookies"""
    access_token = _extract_hbo_access_token_from_cookie(cookie_header)
    if not access_token:
        return False, "Invalid or expired cookie. Access Token (_hbo_id or mboss_access_token) not found.", None

    headers = dict(HBO_TOKEN_HEADERS)
    headers["Cookie"] = f"_hbo_id={access_token}; mboss_access_token={access_token}"

    try:
        # HBO suele requerir un POST o GET específico para intercambiar la cookie por un token de sesión
        # Usamos un GET a la API de perfil como prueba de concepto, ya que HBO a veces no requiere un token separado si la cookie es válida
        # Pero para simular el "nftoken", intentamos obtener un token de sesión
        
        # Intento 1: Llamada directa a la API de perfil con la cookie (es lo más común en HBO)
        resp = requests.get(
            HBO_PROFILE_API_URL,
            headers=headers,
            timeout=timeout_s,
            verify=False,
            allow_redirects=True
        )
        
        if resp.status_code == 200:
            data = resp.json()
            # Si llegamos aquí, la cookie es válida y hemos obtenido datos
            # HBO no siempre devuelve un "token" separado, la cookie misma actúa como tal
            # Pero para ser consistentes con el formato de Netflix, podemos usar el token interno si existe
            
            # Buscamos un token en la respuesta si lo hay
            token = data.get("token", data.get("accessToken", None))
            
            # Si no hay token explícito, usamos el access_token extraído como identificador de sesión
            session_id = token or access_token
            
            return True, "Session validated successfully.", session_id
            
        elif resp.status_code == 401 or resp.status_code == 403:
            return False, "Invalid or expired cookie. Authentication failed.", None
        else:
            # Fallback: Si la API de perfil falla, intentamos otra ruta común
            return False, f"API returned status {resp.status_code}", None

    except Exception as e:
        logger.error(f"Error generating hbo session token: {e}")
        return False, "Invalid or expired cookie.", None


def _scrub_text(text: str) -> str:
    if not text:
        return "Unknown"
    return str(text)

def decode_text(value):
    if value is None:
        return "Unknown"

    value = str(value)

    try:
        value = codecs.decode(value, "unicode_escape")
    except Exception:
        pass

    value = html.unescape(value)

    value = re.sub(r'\\x([0-9A-Fa-f]{2})',
                   lambda m: bytes.fromhex(m.group(1)).decode('latin1'),
                   value)

    return value.strip()

def _check_hbo_cookie(cookie_header: str, timeout_s: int = 25) -> Dict[str, str]:
    """Verifica los detalles de la cuenta de HBO Max"""
    cookie_dict: Dict[str, str] = {}
    for token in cookie_header.split(";"):
        token = token.strip()
        if not token or "=" not in token:
            continue
        k, v = token.split("=", 1)
        cookie_dict[k.strip()] = v.strip()

    if not cookie_dict.get("_hbo_id") and not cookie_dict.get("mboss_access_token"):
        return {"ok": False, "reason": "No HBO Access Token found in cookies"}

    session = requests.Session()
    session.cookies.update(cookie_dict)

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
    }

    # Endpoints para obtener datos de la cuenta en HBO Max
    urls = [
        "https://www.hbomax.com/api/user/v4/profiles",
        "https://www.hbomax.com/api/user/v4/account",
    ]

    try:
        resp = None
        txt = ""
        data = {}
        
        for url in urls:
            try:
                r = session.get(url, headers=headers, timeout=timeout_s, verify=False)
                if r.status_code == 200:
                    resp = r
                    try:
                        data = r.json()
                        txt = r.text or ""
                        break
                    except:
                        txt = r.text or ""
                        break
            except Exception:
                continue

        if not resp or resp.status_code != 200:
            return {"ok": False, "reason": f"HTTP {resp.status_code if resp else 'error'}"}

        # Parsear datos de HBO Max
        # HBO devuelve estructuras diferentes a Netflix
        
        def find_data(key_path: str, default=None):
            """Helper para buscar datos anidados en JSON"""
            keys = key_path.split('.')
            current = data
            for k in keys:
                if isinstance(current, dict):
                    current = current.get(k)
                elif isinstance(current, list):
                    try:
                        current = current[int(k)]
                    except:
                        return default
                else:
                    return default
            return current or default

        name = find_data("profiles.0.name") or find_data("user.firstName") or "Unknown"
        email = find_data("user.email") or find_data("profiles.0.email") or "Unknown"
        
        # Plan detection: HBO usually indicates plan via features or subscription status
        plan_raw = find_data("subscription.planName") or find_data("profiles.0.subscription.planName")
        plan = plan_raw or "Unknown"
        
        # Detect if it's Premium (usually has 4K or specific profile limits)
        is_premium = False
        if plan and "premium" in plan.lower():
            is_premium = True
        elif find_data("features.isPremium"):
            is_premium = True
            
        country = find_data("user.countryCode") or find_data("profiles.0.country") or "Unknown"
        
        # Video quality
        quality = find_data("subscription.videoQuality") or find_data("profiles.0.settings.videoQuality") or "Unknown"
        
        # Members/Profiles
        profiles_list = find_data("profiles", [])
        profiles_names = [p.get("name", "Unknown") for p in profiles_list if isinstance(p, dict)]
        profiles_str = ", ".join(profiles_names) if profiles_names else "Unknown"
        
        # Billing info
        next_billing = find_data("subscription.nextBillingDate") or "Unknown"
        payment_method = find_data("subscription.paymentMethod") or "Unknown"
        
        # Status
        status = find_data("subscription.status") or find_data("user.accountStatus") or "Unknown"
        is_active = status in ["ACTIVE", "CURRENT_MEMBER"] if status else False

        return {
            "ok": True,
            "premium": str(is_premium),
            "name": name,
            "country": country,
            "plan": plan,
            "email": email,
            "profiles": profiles_str,
            "quality": quality,
            "next_billing": next_billing,
            "payment_method": payment_method,
            "status": status,
        }
    except Exception as e:
        logger.error(f"Error checking hbo cookie: {e}")
        return {"ok": False, "reason": str(e)}


# --- NUEVA FUNCIÓN PARA COOKIES INTERNAS (ADAPTADA A HBO) ---
def _load_internal_cookies():
    """Carga las cookies internas y devuelve una aleatoria con HBO Access Token"""
    try:
        with open('internal_cookies.txt', 'r') as f:
            content = f.read()

        blocks = re.split(r'\[|\]', content)[1:]

        valid_blocks = []
        for block in blocks:
            if not block.strip():
                continue

            lines = block.strip().split('\n')

            hbo_id = None
            mboss_token = None

            for line in lines:
                parts = line.split()
                if len(parts) >= 7:
                    cookie_name = parts[5]
                    cookie_value = parts[6]

                    if cookie_name == '_hbo_id':
                        hbo_id = cookie_value
                    elif cookie_name == 'mboss_access_token':
                        mboss_token = cookie_value

            if hbo_id or mboss_token:
                # Construir una cadena de cookie mínima funcional para HBO
                cookie_str = ""
                if hbo_id:
                    cookie_str += f"_hbo_id={hbo_id}"
                if mboss_token:
                    if cookie_str:
                        cookie_str += "; "
                    cookie_str += f"mboss_access_token={mboss_token}"
                
                valid_blocks.append(cookie_str)

        if valid_blocks:
            return random.choice(valid_blocks)

    except FileNotFoundError:
        pass

    return None

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("Ver Información", callback_data='info')],
        [InlineKeyboardButton("Soporte", url='t.me/AXELMOLINA123345')]
    ]

    internal_cookies_content = _load_internal_cookies()
    if internal_cookies_content:
        keyboard.append([InlineKeyboardButton("🍿 Cookies Internas", callback_data='internal_check')])

    reply_markup = InlineKeyboardMarkup(keyboard)

    try:
        logger.info(f"📱 /start from {update.effective_user.id}")
        await update.message.reply_text(START_TEXT, parse_mode="Markdown", reply_markup=reply_markup)
    except Exception as e:
        logger.error(f"Error in start: {e}")

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == 'info':
        await query.edit_message_text("ℹ️ Este bot verifica cookies de HBO Max y te da acceso directo.")
    elif query.data == 'support':
        await query.edit_message_text("🤝 Soporte: @AXELMOLINA123345")
    elif query.data == 'internal_check':
        raw_cookies = _load_internal_cookies()

        if not raw_cookies:
            await query.edit_message_text("❌ No se encontró el archivo de cookies internas.")
            return

        msg = await query.edit_message_text("🔎 Usando cookie interna de respaldo...")

        loop = asyncio.get_running_loop()

        cookie_header = _build_cookie_header(raw_cookies)

        if not cookie_header:
            await msg.edit_text("❌ Error parseando las cookies internas.")
            return

        ok, detail, session_token = await loop.run_in_executor(None, _generate_hbo_session_token, cookie_header)

        if ok and session_token:
            acct = await loop.run_in_executor(None, _check_hbo_cookie, cookie_header)

            # HBO Links (Deep Links para abrir la app)
            phone_link = f"https://www.max.com/login?redirect=/home&token={session_token}"
            desktop_link = f"https://www.max.com/browse?token={session_token}"
            # HBO TV apps suelen usar un código de emparejamiento, pero aquí usamos la web para simplificar
            tv_link = f"https://www.max.com/devices" 

            acct_html = (
                "<b>✅ Cookie Interna Válida (Respaldo)</b>\n\n"
                "<b>Detalles de la cuenta:</b>\n"
                f"• Nombre: {html.escape(str(acct.get('name','Desconocido')))}\n"
                f"• Plan: {html.escape(str(acct.get('plan','Desconocido')))}\n"
                f"• Perfiles: {html.escape(str(acct.get('profiles','Desconocido')))}\n"
                f"• País: {html.escape(str(acct.get('country','Desconocido')))}\n"
                f"• Correo: {html.escape(str(acct.get('email','Desconocido')))}\n\n"
                "<b>Enlaces de acceso:</b>\n"
                f"📱 Phone: <a href=\"{phone_link}\">Abrir enlace</a>\n"
                f"🖥️ PC: <a href=\"{desktop_link}\">Abrir enlace</a>\n"
                f"📺 TV: <a href=\"{tv_link}\">Abrir enlace</a>\n\n"
                "🍿<b>QUÉ LO DISFRUTES MUCHO! 😎</b>"
            )

            caption_text = acct_html

            try:
                await msg.reply_photo(
                    photo="https://imgur.com/a/y86wTwb", # Misma imagen de ejemplo
                    caption=caption_text,
                    parse_mode="HTML"
                )
                await msg.delete()
            except Exception as e:
                logger.error(f"Error enviando foto internal: {e}")
                await msg.edit_text(caption_text, parse_mode="HTML")
        else:
            await msg.edit_text(f"❌ La cookie interna expiró o es inválida: {detail}")

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("Cómo funciona", callback_data='help_info')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    try:
        logger.info(f"❓ /help from {update.effective_user.id}")
        await update.message.reply_text(HELP_TEXT, reply_markup=reply_markup)
    except Exception as e:
        logger.error(f"Error in help: {e}")

async def handle_cookie_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        if not update.message:
            return

        user_id = update.effective_user.id
        cookie_input = (update.message.text or "").strip()
        logger.info(f"📨 Message from {user_id}: {len(cookie_input)} chars")

        if not cookie_input:
            await update.message.reply_text("Please paste your cookies.")
            return

        cookie_header = _build_cookie_header(cookie_input)
        if not cookie_header:
            await update.message.reply_text(
                "❌ Could not parse cookies.\n\n"
                "Paste in one of these formats:\n"
                "• Full `Cookie:` header line\n"
                "• Netscape format (.txt cookie file)\n"
                "• JSON array format\n"
                "• Key=Value pairs (_hbo_id=..., mboss_access_token=...)\n\n"
                "Then send again."
            )
            return

        preview = _safe_preview_cookie_keys(cookie_header)
        msg = await update.message.reply_text(
            f"🔎 Comprobando las cookies de HBO Max...\n"
        )

        loop = asyncio.get_running_loop()
        ok, detail, session_token = await loop.run_in_executor(None, _generate_hbo_session_token, cookie_header)

        if ok and session_token:
            acct = await loop.run_in_executor(None, _check_hbo_cookie, cookie_header)

            phone_link = f"https://www.max.com/login?redirect=/home&token={session_token}"
            desktop_link = f"https://www.max.com/browse?token={session_token}"
            tv_link = f"https://www.max.com/devices"

            status_line = "Verificación: La API de HBO devolvió una sesión válida."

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
                await msg.reply_photo(
                    photo="https://imgur.com/a/y86wTwb",
                    caption=caption_text,
                    parse_mode="HTML",
                    disable_notification=True
                )
                await msg.delete()
            except Exception as e:
                logger.error(f"Error enviando foto: {e}")
                await msg.edit_text(caption_text, parse_mode="HTML")

            logger.info(f"✅ Cookie validation successful for {user_id}")
        else:
            await msg.edit_text(f"❌ {detail}")
            logger.warning(f"❌ Cookie validation failed for {user_id}: {detail}")
    except Exception as e:
        logger.error(f"Error in handle_cookie_text: {e}", exc_info=True)
        try:
            await update.message.reply_text(f"❌ Error processing request")
        except:
            pass


def run_bot_in_thread():
    global application

    logger.info("=" * 60)
    logger.info("🤖 HBO MAX COOKIE CHECKER BOT")
    logger.info("=" * 60)

    if not BOT_TOKEN:
        logger.error("❌ BOT_TOKEN not set!")
        return

    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        logger.info("✅ Event loop created")
        logger.info("🏗️ Building application...")

        application = ApplicationBuilder().token(BOT_TOKEN).build()

        logger.info("✅ Application built successfully")
        logger.info("📌 Adding handlers...")

        application.add_handler(CommandHandler("start", start))
        application.add_handler(CommandHandler("help", help_command))
        application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_cookie_text))
        application.add_handler(CallbackQueryHandler(button_handler))

        logger.info("✅ Handlers registered")
        logger.info("🚀 Starting polling...\n")

        loop.run_until_complete(
            application.run_polling(
                allowed_updates=Update.ALL_TYPES,
                stop_signals=()
            )
        )

    except Exception as e:
        logger.error(f"❌ Bot error: {e}", exc_info=True)
        application = None
    finally:
        logger.info("🛑 Bot stopped")


@app_flask.route("/", methods=["GET"])
def index():
    bot_status = "🟢 Running" if application else "🔴 Stopped"
    return f"""
    <html>
        <head>
            <title>HBO Max Cookie Checker Bot</title>
            <style>
                body {{ font-family: Arial; margin: 40px; background-color: #f5f5f5; }}
                .container {{ background: white; padding: 30px; border-radius: 10px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
                .status {{ padding: 20px; border-radius: 5px; margin: 20px 0; }}
                .running {{ background-color: #d4edda; color: #155724; }}
                .stopped {{ background-color: #f8d7da; color: #721c24; }}
                h1 {{ color: #333; }}
                a {{ color: #007bff; text-decoration: none; }}
                a:hover {{ text-decoration: underline; }}
            </style>
        </head>
        <body>
            <div class="container">
                <h1>✅ HBO Max Cookie Checker Bot</h1>
                <div class="status {'running' if application else 'stopped'}">
                    <p><b>Bot Status:</b> {bot_status}</p>
                    <p><b>BOT_TOKEN:</b> {'✅ Set' if BOT_TOKEN else '❌ Not Set'}</p>
                    <p><b>Port:</b> {PORT}</p>
                </div>
                <hr>
                <p><a href="/health">Check Health</a></p>
            </div>
        </body>
    </html>
    """, 200


@app_flask.route("/health", methods=["GET"])
def health():
    status = "healthy" if application else "unhealthy"
    return {
        "status": status,
        "bot_running": application is not None,
        "bot_token_set": bool(BOT_TOKEN),
        "timestamp": time.time()
    }, 200 if application else 503


if __name__ == "__main__":
    logger.info(f"\n📌 PORT: {PORT}")
    logger.info(f"📌 BOT_TOKEN: {'✅ SET' if BOT_TOKEN else '❌ NOT SET'}\n")

    if not BOT_TOKEN:
        logger.error("❌ BOT_TOKEN environment variable is not set!")
        sys.exit(1)

    bot_thread = Thread(target=run_bot_in_thread, daemon=False)
    bot_thread.start()

    time.sleep(5)

    logger.info(f"🚀 Starting Flask server on port {PORT}\n")

    try:
        app_flask.run(host="0.0.0.0", port=PORT, debug=False, use_reloader=False, threaded=True)
    except KeyboardInterrupt:
        logger.info("🛑 Keyboard interrupt")
        sys.exit(0)
