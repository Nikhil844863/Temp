#!/usr/bin/env python
# -*- coding: utf-8 -*-

import logging
import sqlite3
import requests
from datetime import datetime
import asyncio
import json
import os
import uuid
import base64
from io import BytesIO
import re

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
    CallbackQueryHandler,
    ConversationHandler
)
from telegram.constants import ParseMode
from telegram.error import Forbidden, BadRequest

# --- Configuration (Centralized Management) ---
# Global dictionary to hold all active bot configurations
BOT_CONFIGS = {}
# Global dictionary to hold all running Application instances
BOT_APPLICATIONS = {}

# --- API and File Configuration (KEPT SAME) ---
API_URL = "https://icy-paper-44f6.fuckapi.workers.dev"
API_KEY = "bhaagbhenkilodike"
MOBILE_API_URL = "https://long-flower-6e24.raghavnikhil015.workers.dev/"
MOBILE_API_KEY = "nikhilnikh87"
BANK_API_URL = "https://nikhilraghav.site/api.php"
BANK_API_KEY = "971853005004"

# --- Payment Gateway Configuration (NEW GATEWAY) ---
GATEWAY_USER_TOKEN = "b1d8997f0788186dbc63ec8fe1a564d5"
CREATE_ORDER_URL = "https://roy45.xyz/api/create-order"
ORDER_VERIFY_URL = "https://roy45.xyz/api/check-order-status"
REDIRECT_URL = "https://indianapi.xyz/webhook.php"

PRICING_PLANS = {
    40: 2,
    120: 7,
    250: 15,
    500: 32,
    1000: 69,
}

# Polling parameters
POLL_INTERVAL = 3.0
POLL_TIMEOUT_SECONDS = 240.0  # 4 minutes

# --- Database and Log Files ---
DB_NAME = "users.db"
LOG_FILE = "bot_logs.txt"
CREDIT_LOG_FILE = "credit_logs.txt"
REFER_LOG_FILE = "referral_logs.txt"
API_HIT_LOG_FILE = "api_hits_logs.txt"

# --- Logging Setup ---
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO
)
logger = logging.getLogger(__name__)

# --- State for ConversationHandler ---
WAITING_FOR_NUMBER = 1
WAITING_FOR_USER_TOKEN = 2 # Novo estado para criação de bot pelo usuário

# --- PaymentOrder class ---
class PaymentOrder:
    """Secure payment order tracking"""
    def __init__(self, user_id, username, amount, credits, order_id):
        self.user_id = user_id
        self.username = username
        self.expected_amount = amount
        self.credits_to_add = credits
        self.order_id = order_id
        self.timestamp = datetime.now()
        self.order_unic_id = None

# --- Database Setup (MODIFIED for New Token and User Bot Creation) ---
def setup_database():
    """Initializes the database and creates tables."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # 1. users table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            credits INTEGER DEFAULT 1,
            total_searches INTEGER DEFAULT 0,
            referrals INTEGER DEFAULT 0,
            joined_date TEXT NOT NULL
        )
    ''')
    try: cursor.execute("ALTER TABLE users ADD COLUMN is_banned INTEGER DEFAULT 0")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN ban_reason TEXT")
    except sqlite3.OperationalError: pass
    
    # 2. payment_logs table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS payment_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            username TEXT,
            order_id TEXT UNIQUE,
            expected_amount REAL,
            paid_amount REAL,
            credits INTEGER,
            status TEXT,
            gateway_response TEXT,
            timestamp TEXT
        )
    ''')
    
    # 3. banned_users table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS banned_users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            ban_reason TEXT,
            banned_by INTEGER,
            ban_date TEXT
        )
    ''')
    
    # 4. authorized_users table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS authorized_users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            added_date TEXT NOT NULL
        )
    ''')
    
    # 5. --- MODIFICATION --- Tabela bot_configurations atualizada
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS bot_configurations (
            token TEXT PRIMARY KEY,
            admin_user_id INTEGER NOT NULL,
            admin_username TEXT,
            created_by_user_id INTEGER NOT NULL,
            is_active INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        )
    ''')

    # --- Initial Bot Configuration (USING NEW TOKEN) ---
    initial_token = "8171641649:AAFQEtjYZ-YtSVRT6nrZ7YZC6VIsrpIKmcc" # **FIXED TOKEN**
    initial_admin_id = 7394317325                                   # Your Admin ID
    initial_admin_username = "VEHICLEHELPERBOT"                           # Your Admin Username
    
    cursor.execute("SELECT token FROM bot_configurations WHERE token = ?", (initial_token,))
    if cursor.fetchone() is None:
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor.execute("""
            INSERT INTO bot_configurations (token, admin_user_id, admin_username, created_by_user_id, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (initial_token, initial_admin_id, initial_admin_username, initial_admin_id, created_at)) # admin_id é o criador
        logger.info("✅ Initial bot configuration added to DB with new token.")
    # -------------------------------------------------------------------
    
    conn.commit()
    conn.close()
    logger.info("✅ Database setup complete with multi-bot system.")

# --- New Helper to Load Configurations ---
def load_bot_configurations():
    """Loads all active bot configurations from the database."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT token, admin_user_id, admin_username FROM bot_configurations WHERE is_active = 1")
    configs = cursor.fetchall()
    conn.close()
    
    loaded_configs = {}
    for token, admin_id, admin_username in configs:
        loaded_configs[token] = {
            'ADMIN_USER_ID': admin_id,
            'ADMIN_USERNAME': admin_username,
            'TELEGRAM_BOT_TOKEN': token
        }
    return loaded_configs

# --- Helper Functions (MODIFIED is_admin to be Context-Aware) ---
def is_admin(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> bool:
    """Checks if a user ID belongs to the admin for the *current* bot instance."""
    admin_id = context.application.bot_data.get('ADMIN_USER_ID')
    return user_id == admin_id

# (Rest of existing helper functions)
def is_user_banned(user_id: int) -> bool:
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT is_banned FROM users WHERE user_id = ? AND is_banned = 1", (user_id,))
        result = cursor.fetchone()
        conn.close()
        return result is not None
    except sqlite3.OperationalError as e:
        logger.warning(f"is_banned column check failed: {e}")
        return False

def ban_user(user_id: int, reason: str, banned_by: int) -> bool:
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        ban_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        cursor.execute("SELECT username FROM users WHERE user_id = ?", (user_id,))
        result = cursor.fetchone()
        username = result[0] if result else "Unknown"
        
        cursor.execute("UPDATE users SET is_banned = 1, ban_reason = ? WHERE user_id = ?", (reason, user_id))
        
        cursor.execute("""
            INSERT OR REPLACE INTO banned_users (user_id, username, ban_reason, banned_by, ban_date)
            VALUES (?, ?, ?, ?, ?)
        """, (user_id, username, reason, banned_by, ban_date))
        
        conn.commit()
        conn.close()
        log_to_file(LOG_FILE, f"🚫 User {user_id} (@{username}) BANNED by {banned_by}. Reason: {reason}")
        return True
    except Exception as e:
        logger.error(f"Error banning user: {e}")
        return False

def unban_user(user_id: int) -> bool:
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute("UPDATE users SET is_banned = 0, ban_reason = NULL WHERE user_id = ?", (user_id,))
            
        cursor.execute("DELETE FROM banned_users WHERE user_id = ?", (user_id,))
        success = cursor.rowcount > 0
        
        conn.commit()
        conn.close()
        return success
    except Exception as e:
        logger.error(f"Error unbanning user: {e}")
        return False

def log_payment(user_id: int, username: str, order_id: str, expected_amount: float, 
                paid_amount: float, credits: int, status: str, gateway_response: str = ""):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    try:
        cursor.execute('''
            INSERT INTO payment_logs 
            (user_id, username, order_id, expected_amount, paid_amount, credits, status, gateway_response, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (user_id, username, order_id, expected_amount, paid_amount, credits, status, gateway_response, timestamp))
        conn.commit()
    except sqlite3.IntegrityError:
        logger.warning(f"⚠️ Duplicate payment log for order {order_id}")
    finally:
        conn.close()

def validate_package_amount(amount: float) -> tuple:
    amount_int = int(round(amount))
    
    if amount_int in PRICING_PLANS:
        return (True, PRICING_PLANS[amount_int])
    
    for package_amount, credits in PRICING_PLANS.items():
        if abs(amount - package_amount) <= 1.0:
            return (True, credits)
    
    return (False, 0)


def log_to_file(filename: str, message: str):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_entry = f"[{timestamp}] {message}\n"
    os.makedirs(os.path.dirname(filename) if os.path.dirname(filename) else '.', exist_ok=True)
    with open(filename, "a", encoding="utf-8") as f:
        f.write(log_entry)

def log_search(user_id: int, username: str, number_plate: str, credits_left: int):
    message = f"User: {username} ({user_id}) | Searched: {number_plate} | Credits Left: {credits_left}"
    log_to_file(LOG_FILE, message)

def log_credit_transaction(user_id: int, username: str, amount: int, transaction_type: str, credits_after: int):
    message = f"User: {username} ({user_id}) | {transaction_type}: {amount} credits | Balance: {credits_after}"
    log_to_file(CREDIT_LOG_FILE, message)

def log_api_hit(user_id: int, username: str, number_plate: str, found: bool):
    status = "Found" if found else "Not Found"
    message = f"User: {username} ({user_id}) | Query: {number_plate} | Status: {status}"
    log_to_file(API_HIT_LOG_FILE, message)

# --- is_user_member function REMOVED ---

def get_user_credits(user_id: int) -> int:
    conn = sqlite3.connect(DB_NAME); cursor = conn.cursor()
    cursor.execute("SELECT credits FROM users WHERE user_id = ?", (user_id,)); result = cursor.fetchone(); conn.close()
    return result[0] if result else 0

def update_user_credits(user_id: int, credits: int) -> bool:
    conn = sqlite3.connect(DB_NAME); cursor = conn.cursor()
    cursor.execute("UPDATE users SET credits = ? WHERE user_id = ?", (credits, user_id)); success = cursor.rowcount > 0; conn.commit(); conn.close()
    return success

def add_user_to_db(user_id: int, username: str):
    conn = sqlite3.connect(DB_NAME); cursor = conn.cursor()
    joined_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("INSERT OR IGNORE INTO users (user_id, username, joined_date) VALUES (?, ?, ?)",(user_id, username, joined_date)); conn.commit(); conn.close()
    
def format_field_name(field_name: str) -> str:
    field_mapping = {'REGN_NO': ' Registration Number','REGN_DT': ' Registration Date','REGN_UPTO': ' Registration Valid Till','OWNER_NAME': ' Owner Name','F_NAME': " Father\'s Name",'STATE_CD': ' State Code','RTO_CD': ' RTO Code','PRESENT_ADDRESS': ' Present Address','PERMANENT_ADDRESS': ' Permanent Address','MOBILE_NO': ' Mobile Number','CHASI_NO': ' Chassis Number','ENG_NO': ' Engine Number','MAKER_DESC': ' Manufacturer','MAKER_MODEL': ' Model','BODY_TYPE_DESC': ' Body Type','FUEL_DESC': ' Fuel Type','COLOR': ' Color','FIT_UPTO': ' Fitness Valid Till','INSURANCE_COMP': ' Insurance Company','INSURANCE_UPTO': ' Insurance Valid Till','POLICY_NO': ' Insurance Policy Number','INS_POLICY_NO': ' Insurance Policy Number','FINANCER_DETAILS': ' Financer Name','MANU_MONTH_YR': ' Manufacturing Date','REGISTERED_AT': ' Registered At','STATUS_AS_ON': ' Status As On','PUCC_UPTO': ' PUC Valid Till','PUCC_NO': ' PUC Certificate No','STATUS': ' Status','VH_CLASS': ' Vehicle Class','FUEL_CD': ' Fuel Code','MAKER_CD': ' Maker Code','NORMS_CD': ' Norms Code','SALE_AMT': ' Sale Amount','VEHICLE_SURRENDERED_TO_DEALER': ' Surrendered to Dealer','OWNER_HISTORY': ' Owner History','CURRENTADD_STATENAME': ' State','CURRENTADD_DISTRICTCODE': ' District Code','CURRENTADD_PINCODE': ' Pincode','NON_USE': ' Non-Use Status','PERMIT_NO': ' Permit Number','PERMIT_ISSUE_DATE': ' Permit Issue Date','RC_NP_NO': ' National Permit RC No'}
    return field_mapping.get(field_name, f"{field_name.replace('_', ' ').title()}")

def should_display_field(field_name: str, field_value: str) -> bool:
    if not field_value or str(field_value).strip().lower() in ['', 'null', 'none', 'n/a', '0', '0.0', 'false']:
        return False
    if field_name == 'CURRENTADD_PINCODE':
        return True
    if field_name in ['FUEL_CD', 'MAKER_CD', 'VH_CLASS', 'NORMS_CD', 'VEHICLE_SURRENDERED_TO_DEALER', 'SALE_AMT', 'CURRENTADD_DISTRICTCODE']:
        if str(field_value).strip() in ['0', '0.0']:
            return False
    return True

def format_mobile_details(mobile_data: dict) -> str:
    if not mobile_data or mobile_data.get('status') != 'success':
        return ""
    
    details = f"\n\n╔═════════════════╗\n║  📱 MOBILE DETAILS\n╚═════════════════╝\n\n"
    
    details += "┌─ 👤 PERSONAL INFORMATION ─┐\n"
    if mobile_data.get('FullName'):
        details += f" Full Name: `{mobile_data['FullName']}`\n"
    if mobile_data.get('FatherName'):
        details += f" Father's Name: `{mobile_data['FatherName']}`\n"
    if mobile_data.get('DocNumber'):
        details += f" Document Number: `{mobile_data['DocNumber']}`\n"
    if mobile_data.get('Region'):
        details += f" Region: `{mobile_data['Region']}`\n"
    details += "└──────────────┘\n\n"
    
    if mobile_data.get('Addresses') and len(mobile_data['Addresses']) > 0:
        details += "┌─ 🏠 ADDRESS RECORDS ─┐\n"
        for i, addr in enumerate(mobile_data['Addresses'][:5], 1):
            if addr.strip():
                details += f" Address {i}: `{addr.strip()}`\n"
        if len(mobile_data['Addresses']) > 5:
            details += f" _...and {len(mobile_data['Addresses']) - 5} more addresses_\n"
        details += "└──────────────┘\n\n"
    
    if mobile_data.get('Phones') and len(mobile_data['Phones']) > 0:
        details += "┌─ 📞 ASSOCIATED NUMBERS ─┐\n"
        for phone in mobile_data['Phones']:
            details += f" • `{phone}`\n"
        details += "└──────────────┘\n\n"
    
    return details

def format_bank_details(bank_data: dict) -> str:
    if not bank_data or bank_data.get('error'):
        return ""
    
    details = f"\n\n╔═════════════════╗\n║  🏦 BANK DETAILS\n╚═════════════════╝\n\n"
    
    details += "┌─ 💳 ACCOUNT INFORMATION ─┐\n"
    if bank_data.get('name'):
        details += f" Account Holder: `{bank_data['name']}`\n"
    if bank_data.get('upi'):
        details += f" UPI ID: `{bank_data['upi']}`\n"
    if bank_data.get('number'):
        details += f" Mobile Number: `{bank_data['number']}`\n"
    if bank_data.get('ifsc'):
        details += f" IFSC Code: `{bank_data['ifsc']}`\n"
    details += "└──────────────┘\n\n"
    
    if bank_data.get('bank_details'):
        bd = bank_data['bank_details']
        details += "┌─ 🏢 BANK BRANCH DETAILS ─┐\n"
        
        if bd.get('BANK'):
            details += f" Bank Name: `{bd['BANK']}`\n"
        if bd.get('BRANCH'):
            details += f" Branch: `{bd['BRANCH']}`\n"
        if bd.get('ADDRESS'):
            details += f" Address: `{bd['ADDRESS']}`\n"
        if bd.get('CITY'):
            details += f" City: `{bd['CITY']}`\n"
        if bd.get('DISTRICT'):
            details += f" District: `{bd['DISTRICT']}`\n"
        if bd.get('STATE'):
            details += f" State: `{bd['STATE']}`\n"
        if bd.get('CONTACT'):
            details += f" Contact: `{bd['CONTACT']}`\n"
        if bd.get('MICR'):
            details += f" MICR Code: `{bd['MICR']}`\n"
        
        details += "└──────────────┘\n\n"
        
        services = []
        if bd.get('NEFT'): services.append('NEFT')
        if bd.get('RTGS'): services.append('RTGS')
        if bd.get('IMPS'): services.append('IMPS')
        if bd.get('UPI'): services.append('UPI')
        
        if services:
            details += "┌─ ✅ SERVICES AVAILABLE ─┐\n"
            details += f" {' | '.join(services)}\n"
            details += "└──────────────┘\n\n"
    
    return details

def create_dynamic_vehicle_details(vehicle_data: dict) -> str:
    if not vehicle_data: return "❌ No vehicle data available"
    regn_no = vehicle_data.get('REGN_NO', 'Unknown')
    details = f"╔═════════════════╗\n║  🚗 VEHICLE DETAILS: `{regn_no}`\n╚═════════════════╝\n\n"
    field_groups = {"👤 OWNER INFORMATION": ['OWNER_NAME', 'F_NAME', 'MOBILE_NO'],"🏠 ADDRESS DETAILS": ['PRESENT_ADDRESS', 'PERMANENT_ADDRESS', 'CURRENTADD_STATENAME', 'CURRENTADD_PINCODE'],"🔧 VEHICLE SPECIFICATIONS": ['MAKER_DESC', 'MAKER_MODEL', 'BODY_TYPE_DESC', 'FUEL_DESC', 'COLOR', 'MANU_MONTH_YR'],"🆔 TECHNICAL IDENTIFIERS": ['CHASI_NO', 'ENG_NO', 'VH_CLASS'],"📋 REGISTRATION & VALIDITY": ['REGN_DT', 'REGN_UPTO', 'REGISTERED_AT', 'FIT_UPTO', 'STATUS'],"🛡️ INSURANCE & PUC": ['INSURANCE_COMP', 'INSURANCE_UPTO', 'PUCC_NO', 'PUCC_UPTO', 'INSURANCE_COMP', 'INSURANCE_UPTO', 'POLICY_NO', 'PUCC_NO', 'PUCC_UPTO', 'FINANCER_DETAILS'],"ℹ️ ADDITIONAL INFORMATION": ['STATE_CD', 'RTO_CD', 'SALE_AMT', 'OWNER_HISTORY', 'NON_USE', 'NORMS_CD']}
    for group_title, field_list in field_groups.items():
        group_content = []
        for field_name in field_list:
            if field_name in vehicle_data and should_display_field(field_name, vehicle_data[field_name]):
                formatted_name = format_field_name(field_name)
                group_content.append(f"{formatted_name}: `{vehicle_data[field_name]}`")
        if group_content:
            details += f"┌─ {group_title} ─┐\n" + "\n".join(group_content) + "\n└──────────────┘\n\n"
    if 'STATUS_AS_ON' in vehicle_data and vehicle_data['STATUS_AS_ON']:
        details += f"*⏱️ Status as on: {vehicle_data['STATUS_AS_ON']}*\n\n"
    details += "════════════════════"
    return details.strip()

async def fetch_mobile_details(mobile_number: str) -> dict:
    try:
        response = requests.get(
            MOBILE_API_URL,
            params={'key': MOBILE_API_KEY, 'number': mobile_number},
            timeout=10
        )
        return response.json()
    except Exception as e:
        logger.error(f"Error fetching mobile details: {e}")
        return {}

async def fetch_bank_details(mobile_number: str) -> dict:
    try:
        response = requests.get(
            BANK_API_URL,
            params={'key': BANK_API_KEY, 'number': mobile_number},
            timeout=10
        )
        return response.json()
    except Exception as e:
        logger.error(f"Error fetching bank details: {e}")
        return {}

def create_payment_order(customer_mobile: str, amount: str, order_id: str, remark1: str = "", remark2: str = ""):
    """Create order with new gateway"""
    data = {
        "customer_mobile": customer_mobile,
        "user_token": GATEWAY_USER_TOKEN,
        "amount": str(amount),
        "order_id": order_id,
        "redirect_url": REDIRECT_URL,
        "remark1": remark1,
        "remark2": remark2,
    }
    try:
        resp = requests.post(CREATE_ORDER_URL, data=data, timeout=15)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        logger.error(f"Create order error: {e}")
        return {"status": False, "message": f"Gateway error: {str(e)}"}

async def verify_payment_with_gateway(order_id: str, expected_amount: float) -> tuple:
    """Verify payment with new gateway"""
    try:
        data = {
            "user_token": GATEWAY_USER_TOKEN,
            "order_id": order_id
        }
        response = requests.post(
            ORDER_VERIFY_URL,
            data=data,
            timeout=15
        )
        response.raise_for_status()
        result = response.json()
        
        # Check if request failed
        if result.get('status') == "ERROR":
            message = result.get('message', 'Unknown error')
            return (False, 0.0, "ERROR", message)
        
        # Check if payment completed successfully
        if result.get('status') == "COMPLETED":
            order_result = result.get('result', {})
            order_status = order_result.get('status', '')
            paid_amount = float(order_result.get('amount', 0))
            
            if order_status == "SUCCESS":
                if abs(paid_amount - expected_amount) <= 1.0:
                    utr = order_result.get('utr', 'N/A')
                    return (True, paid_amount, "SUCCESS", f"Payment verified: ₹{paid_amount} | UTR: {utr}")
                else:
                    return (False, paid_amount, "AMOUNT_MISMATCH", f"Expected ₹{expected_amount} but got ₹{paid_amount}")
            else:
                return (False, paid_amount, "PENDING", f"Payment status: {order_status}")
        else:
            return (False, 0.0, "INCOMPLETE", "Order not completed")
            
    except requests.Timeout:
        return (False, 0.0, "TIMEOUT", "Gateway verification timeout")
    except requests.RequestException as e:
        return (False, 0.0, "NETWORK_ERROR", str(e))
    except Exception as e:
        return (False, 0.0, "ERROR", str(e))


# --- Command Handlers (MODIFICADO) ---
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user; username = user.username or user.first_name
    admin_username_config = context.application.bot_data.get('ADMIN_USERNAME', 'Support')
    
    if is_user_banned(user.id):
        conn = sqlite3.connect(DB_NAME); cursor = conn.cursor()
        cursor.execute("SELECT ban_reason FROM users WHERE user_id = ?", (user.id,)); 
        reason = (cursor.fetchone() or ["Payment fraud detected."])[0]
        conn.close()
        
        await update.message.reply_text(
            f"🚫 **ACCOUNT BANNED** 🚫\n\n"
            f"Your account has been permanently banned.\n"
            f"Reason: {reason}\n\n"
            f"Contact: @{admin_username_config}",
            parse_mode=ParseMode.MARKDOWN
        )
        return

    if is_admin(context, user.id):
        keyboard = [
            [InlineKeyboardButton("🔍 Search Vehicle", callback_data="start_search"), InlineKeyboardButton("👤 Profile", callback_data="profile")],
            [InlineKeyboardButton("🛒 Buy Credits", callback_data="buy_credits"), InlineKeyboardButton("📊 Statistics", callback_data="statistics")],
            [InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast"), InlineKeyboardButton("🆘 Help", callback_data="help")],
            [InlineKeyboardButton("🤖 Bot Manager", callback_data="bot_manager"), InlineKeyboardButton("➕ Create Bot", callback_data="create_user_bot")]
        ]
        await update.message.reply_text(
            f"╔════════════════╗\n"
            f"║  👑 ADMIN PANEL 👑\n"
            f"║  Welcome, {user.first_name}!\n"
            f"╚════════════════╝\n\n"
            f"🔐 You have unlimited access.\n"
            f"⚡ All features unlocked.",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )
        return

    # --- Verificação de canal REMOVIDA ---

    # --- Acesso direto ao adicionar ao DB e mostrar menu ---
    add_user_to_db(user.id, username)
    keyboard = [
        [InlineKeyboardButton("🔍 Search Vehicle", callback_data="start_search"), InlineKeyboardButton("👤 Profile", callback_data="profile")],
        [InlineKeyboardButton("🛒 Buy Credits", callback_data="buy_credits"), InlineKeyboardButton("📊 Stats", callback_data="statistics")],
        [InlineKeyboardButton("🆘 Help", callback_data="help"), InlineKeyboardButton("❓ About", callback_data="about")],
        [InlineKeyboardButton("🤖 Make Your Own Bot", callback_data="create_user_bot")] # Botão adicionado para usuários
    ]
    credits = get_user_credits(user.id)
    await update.message.reply_text(
        f"╔════════════════╗\n"
        f"║  🎉 WELCOME {user.first_name}! 🎉\n"
        f"╚════════════════╝\n\n"
        f"💳 Your Credits: `{credits}`\n"
        f"✨ Ready to search?\n\n"
        f"Select an option below:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN
    )

# --- check_membership_callback REMOVIDO ---

async def profile_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query; await query.answer(); user_id = query.from_user.id
    conn = sqlite3.connect(DB_NAME); cursor = conn.cursor()
    cursor.execute("SELECT username, credits, total_searches, referrals, joined_date FROM users WHERE user_id = ?", (user_id,)); user_data = cursor.fetchone(); conn.close()
    if not user_data: await query.edit_message_text("❌ User data not found!"); return
    username, credits, total_searches, referrals, joined_date = user_data
    
    admin_username_config = context.application.bot_data.get('ADMIN_USERNAME', 'N/A')
    
    profile_text = (
        f"╔════════════════╗\n"
        f"║  👤 YOUR PROFILE 👤\n"
        f"╚════════════════╝\n\n"
        f"🆔 **User ID:** `{user_id}`\n"
        f"📛 **Username:** @{username or 'N/A'}\n"
        f"💳 **Credits:** `{credits}` ⭐\n"
        f"🔍 **Total Searches:** `{total_searches}`\n"
        f"👥 **Referrals:** `{referrals}`\n"
        f"📅 **Joined:** `{joined_date}`\n\n"
        f"📞 **Support:** @{admin_username_config}\n"
        f"════════════════"
    )
    keyboard = [
        [InlineKeyboardButton("🛒 Buy More Credits", callback_data="buy_credits"), InlineKeyboardButton("🔍 Search", callback_data="start_search")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]
    ]
    await query.edit_message_text(profile_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

async def statistics_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query; await query.answer(); user_id = query.from_user.id
    conn = sqlite3.connect(DB_NAME); cursor = conn.cursor()
    cursor.execute("SELECT credits, total_searches, referrals FROM users WHERE user_id = ?", (user_id,)); result = cursor.fetchone(); conn.close()
    if not result: await query.edit_message_text("❌ No data found!"); return
    credits, searches, referrals = result
    stats_text = (
        f"╔════════════════╗\n"
        f"║  📊 YOUR STATISTICS 📊\n"
        f"╚════════════════╝\n\n"
        f"💳 **Credits Available:** `{credits}`\n"
        f"🔍 **Total Searches:** `{searches}`\n"
        f"👥 **Total Referrals:** `{referrals}`\n"
        f"💰 **Earnings:** `₹{referrals * 10}`\n\n"
        f"════════════════"
    )
    keyboard = [
        [InlineKeyboardButton("🛒 Buy Credits", callback_data="buy_credits"), InlineKeyboardButton("🔍 New Search", callback_data="start_search")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]
    ]
    await query.edit_message_text(stats_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

async def help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query; await query.answer()
    admin_username_config = context.application.bot_data.get('ADMIN_USERNAME', 'Support')

    help_text = (
        f"╔═══════════════╗\n"
        f"║  🆘 HELP & GUIDE 🆘\n"
        f"╚═══════════════╝\n\n"
        f"**📖 How to Use:**\n"
        f"1️⃣ Click 'Search Vehicle'\n"
        f"2️⃣ Enter registration number\n"
        f"3️⃣ Get instant results\n\n"
        f"**💳 Credit System:**\n"
        f"• 1 search = 1 credit\n"
        f"• Buy credits anytime\n"
        f"• Never expire\n\n"
        f"**📞 Support:**\n"
        f"@{admin_username_config}\n\n"
        f"════════════════"
    )
    keyboard = [
        [InlineKeyboardButton("❓ About", callback_data="about"), InlineKeyboardButton("🛒 Buy Credits", callback_data="buy_credits")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]
    ]
    await query.edit_message_text(help_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

async def about_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query; await query.answer()
    about_text = (
        f"╔════════════════╗\n"
        f"║  ℹ️ ABOUT US ℹ️\n"
        f"╚════════════════╝\n\n"
        f"🚗 **Vehicle Search Bot**\n\n"
        f"Get complete vehicle details instantly!\n\n"
        f"✨ **Features:**\n"
        f"✅ Instant vehicle lookup\n"
        f"✅ Complete owner info\n"
        f"✅ Mobile number details\n"
        f"✅ Bank account info\n"
        f"✅ Technical specifications\n"
        f"✅ Insurance & PUC status\n"
        f"✅ 24/7 availability\n\n"
        f"💡 **Pro Tips:**\n"
        f"• Save credits by buying bulk\n"
        f"• Refer friends & earn\n"
        f"• VIP membership available\n\n"
        f"════════════════"
    )
    keyboard = [
        [InlineKeyboardButton("🔍 Search Now", callback_data="start_search"), InlineKeyboardButton("🛒 Buy Credits", callback_data="buy_credits")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]
    ]
    await query.edit_message_text(about_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

async def back_to_main_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query; await query.answer(); user = query.from_user
    
    if is_admin(context, user.id):
        keyboard = [
            [InlineKeyboardButton("🔍 Search Vehicle", callback_data="start_search"), InlineKeyboardButton("👤 Profile", callback_data="profile")],
            [InlineKeyboardButton("🛒 Buy Credits", callback_data="buy_credits"), InlineKeyboardButton("📊 Statistics", callback_data="statistics")],
            [InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast"), InlineKeyboardButton("🆘 Help", callback_data="help")],
            [InlineKeyboardButton("🤖 Bot Manager", callback_data="bot_manager"), InlineKeyboardButton("➕ Create Bot", callback_data="create_user_bot")]
        ]
    else:
        keyboard = [
            [InlineKeyboardButton("🔍 Search Vehicle", callback_data="start_search"), InlineKeyboardButton("👤 Profile", callback_data="profile")],
            [InlineKeyboardButton("🛒 Buy Credits", callback_data="buy_credits"), InlineKeyboardButton("📊 Stats", callback_data="statistics")],
            [InlineKeyboardButton("🆘 Help", callback_data="help"), InlineKeyboardButton("❓ About", callback_data="about")],
            [InlineKeyboardButton("🤖 Make Your Own Bot", callback_data="create_user_bot")]
        ]
        
    credits = get_user_credits(user.id)
    await query.edit_message_text(
        f"╔════════════════╗\n"
        f"║  🎯 MAIN MENU 🎯\n"
        f"╚════════════════╝\n\n"
        f"💳 Credits: `{credits}`\n"
        f"👋 Welcome back!\n\n"
        f"Choose an option:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN
    )
    return ConversationHandler.END

# --- Payment Flow Functions ---
pending_payments = {}

async def check_payment_status(context: ContextTypes.DEFAULT_TYPE, user_id: int, order_id: str, 
                              expected_amount: int, chat_id: int, message_id: int): 
    start_time = datetime.now()
    admin_username_config = context.application.bot_data.get('ADMIN_USERNAME', 'Support')
    admin_id_config = context.application.bot_data.get('ADMIN_USER_ID', 0)

    if order_id not in pending_payments:
        logger.error(f"❌ Order {order_id} not found in tracker!")
        return
    
    payment_order = pending_payments[order_id]
    check_count = 0
    
    while (datetime.now() - start_time).total_seconds() < POLL_TIMEOUT_SECONDS:
        await asyncio.sleep(POLL_INTERVAL)
        check_count += 1
        
        try:
            logger.info(f"🔄 Check #{check_count} - Order {order_id}: Verifying...")
            
            is_verified, paid_amount, verify_status, verify_msg = await verify_payment_with_gateway(
                order_id, 
                expected_amount
            )
            
            if is_verified:
                # Payment successful and verified
                is_valid_package, correct_credits = validate_package_amount(paid_amount)
                
                if not is_valid_package:
                    invalid_message = (
                        f"❌ **INVALID AMOUNT** ❌\n\n"
                        f"💸 Received: ₹{paid_amount}\n📦 Not a valid package!\n\n"
                        f"✅ **Valid Packages:**\n"
                    )
                    for amt, creds in sorted(PRICING_PLANS.items()):
                        invalid_message += f"• ₹{amt} = {creds} credits\n"
                    invalid_message += f"\n📋 Order: `{order_id}`\n⚠️ Contact support @{admin_username_config}"
                    
                    keyboard = [[InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]]
                    
                    await context.bot.edit_message_text(
                        chat_id=chat_id, message_id=message_id, text=invalid_message,
                        reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN
                    )
                    
                    log_payment(
                        user_id, payment_order.username, order_id, expected_amount, paid_amount,
                        0, "INVALID_PACKAGE", f"Amount ₹{paid_amount} is not a valid package"
                    )
                    
                    del pending_payments[order_id]
                    return
                
                current_credits = get_user_credits(user_id)
                new_credits = current_credits + correct_credits
                
                if update_user_credits(user_id, new_credits):
                    log_payment(
                        user_id, payment_order.username, order_id, expected_amount, paid_amount,
                        correct_credits, "SUCCESS", verify_msg
                    )
                    log_credit_transaction(
                        user_id, payment_order.username, correct_credits, "CREDIT (UPI)", new_credits
                    )
                    
                    success_message = (
                        f"╔════════════════╗\n"
                        f"║  ✅ PAYMENT SUCCESS ✅\n"
                        f"╚════════════════╝\n\n"
                        f"💰 **Paid:** ₹{paid_amount}\n"
                        f"🎁 **Credits Added:** `{correct_credits}` ⭐\n"
                        f"💳 **New Balance:** `{new_credits}` ⭐\n"
                        f"📋 **Order:** `{order_id}`\n\n"
                        f"✅ Payment verified by gateway\n"
                        f"🙏 Thank you for your purchase!"
                    )
                    keyboard = [
                        [InlineKeyboardButton("🔍 Start Searching", callback_data="start_search")],
                        [InlineKeyboardButton("⬅️ Main Menu", callback_data="back_to_main")]
                    ]
                    
                    await context.bot.edit_message_text(
                        chat_id=chat_id, message_id=message_id, text=success_message,
                        reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN
                    )
                    logger.info(f"✅ Payment successful: User {user_id}, ₹{paid_amount}, {correct_credits} credits")
                else:
                    await context.bot.edit_message_text(
                        chat_id=chat_id, message_id=message_id,
                        text=f"🚨 **Payment OK but DB Error!**\n\nContact: @{admin_username_config}\nOrder: `{order_id}`",
                        parse_mode=ParseMode.MARKDOWN
                    )
                
                del pending_payments[order_id]
                return
            
            elif verify_status == "AMOUNT_MISMATCH":
                # Fraud detected
                ban_reason = f"Payment Fraud: Paid ₹{paid_amount} but claimed ₹{expected_amount}"
                ban_user(user_id, ban_reason, admin_id_config)
                
                fraud_message = (
                    f"🚫 **ACCOUNT BANNED** 🚫\n\n"
                    f"Your account has been permanently banned.\n"
                    f"Reason: {ban_reason}\n\n"
                    f"Contact: @{admin_username_config}"
                )
                
                keyboard = [[InlineKeyboardButton("❌ Close", callback_data="back_to_main")]]
                
                await context.bot.edit_message_text(
                    chat_id=chat_id, message_id=message_id, text=fraud_message,
                    reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN
                )
                
                admin_message = (
                    f"🚨🚨🚨 **FRAUD ALERT** 🚨🚨🚨\n\n"
                    f"**Bot Token:** `...{context.application.bot.token[-10:]}`\n"
                    f"**User Details:**\n• ID: `{user_id}`\n• Username: @{payment_order.username}\n\n"
                    f"**Fraud Details:**\n• Order ID: `{order_id}`\n• Package Selected: ₹{expected_amount}\n"
                    f"• Actually Paid: ₹{paid_amount}\n\n"
                    f"**Action Taken:**\n✅ Payment REJECTED\n✅ User BANNED automatically\n"
                )
                try:
                    await context.bot.send_message(
                        chat_id=admin_id_config, text=admin_message, parse_mode=ParseMode.MARKDOWN
                    )
                except Exception as e:
                    logger.error(f"Failed to notify admin {admin_id_config}: {e}")
                
                log_payment(
                    user_id, payment_order.username, order_id, expected_amount, paid_amount,
                    0, f"FRAUD_{verify_status}", verify_msg
                )
                
                del pending_payments[order_id]
                return
                
        except Exception as e:
            logger.error(f"❌ Error checking payment: {e}")
    
    # Timeout reached
    try:
        if order_id in pending_payments:
            credits = pending_payments[order_id].credits_to_add
            amount = pending_payments[order_id].expected_amount
            
            timeout_message = (
                f"⏰ **Payment Session Expired**\n\n"
                f"Your payment session for **{credits} credits** (₹{amount}) has expired.\n\n"
                f"💡 Please start a new payment if you still want to purchase credits."
            )
            keyboard = [
                [InlineKeyboardButton("🛒 Purchase Again", callback_data="buy_credits")],
                [InlineKeyboardButton("⬅️ Main Menu", callback_data="back_to_main")]
            ]
            
            await context.bot.edit_message_text(
                chat_id=chat_id, message_id=message_id, text=timeout_message,
                reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN
            )
            log_payment(user_id, payment_order.username, order_id, expected_amount, 0, 0, "TIMEOUT", "Payment session expired after 4 minutes")
        
    except BadRequest as e:
        logger.warning(f"Failed to edit message for timeout: {e}")
    except Exception as e:
        logger.error(f"Error sending timeout message: {e}")
    
    if order_id in pending_payments:
        del pending_payments[order_id]


async def show_plans_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query; await query.answer()
    keyboard = []
    for amount, credits in sorted(PRICING_PLANS.items()):
        keyboard.append([InlineKeyboardButton(f"₹{amount} → {credits} Credits ⭐", callback_data=f"purchase_{amount}_{credits}")])
    keyboard.append([InlineKeyboardButton("⬅️ Back to Menu", callback_data="back_to_main")])
    plans_text = (
        f"╔════════════════╗\n"
        f"║  💳 BUY CREDITS 💳\n"
        f"╚════════════════╝\n\n"
        f"🎯 Choose your package:\n\n"
        f"📊 Price per credit:\n"
        f"💎 STARTER: ₹20.00/credit\n"
        f"💎 BASIC: ₹17.14/credit\n"
        f"💎 POPULAR: ₹16.67/credit\n"
        f"💎 PRO: ₹15.63/credit\n"
        f"💎 ELITE: ₹14.49/credit\n\n"
        f"════════════════"
    )
    try:
        await query.edit_message_text(plans_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)
    except BadRequest:
        pass


async def handle_purchase_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer("🔄 Creating payment...", show_alert=False)
    
    user = query.from_user
    user_id = user.id
    username = user.username or user.first_name
    admin_username_config = context.application.bot_data.get('ADMIN_USERNAME', 'Support')
    
    _, amount_str, credits_str = query.data.split('_')
    amount = int(amount_str)
    credits_to_add = int(credits_str)
    
    if amount not in PRICING_PLANS or PRICING_PLANS[amount] != credits_to_add:
        await query.edit_message_text(
            "❌ Invalid package!",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="buy_credits")]])
        )
        return
    
    order_id = f"TG{user_id}{int(datetime.now().timestamp())}{uuid.uuid4().hex[:4]}"
    
    payment_order = PaymentOrder(user_id, username, amount, credits_to_add, order_id)
    pending_payments[order_id] = payment_order
    
    logger.info(f"🆕 Payment order: {order_id} | User: {user_id} | ₹{amount} | {credits_to_add} credits")
    
    try:
        create_resp = create_payment_order("", str(amount), order_id, username, str(user_id))
        
        if not create_resp.get("status"):
            del pending_payments[order_id]
            error_msg = create_resp.get("message", "Unknown error")
            await query.edit_message_text(
                f"❌ **Gateway Error**\n\n{error_msg}\n\nPlease try again.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔄 Retry", callback_data="buy_credits")]])
            )
            return
        
        payment_url = create_resp.get("result", {}).get("payment_url")
        
        if not payment_url:
            del pending_payments[order_id]
            await query.edit_message_text(
                "❌ Gateway error. Try again.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔄 Retry", callback_data="buy_credits")]])
            )
            return
        
        payment_order.payment_url = payment_url
        
        payment_message = (
            f"╔════════════════╗\n"
            f"║  💰 PAYMENT READY 💰\n"
            f"╚════════════════╝\n\n"
            f"🎁 **Package:** {credits_to_add} Credits ⭐\n"
            f"💵 **Amount:** ₹{amount}\n"
            f"📋 **Order ID:** `{order_id}`\n\n"
            f"⚠️ **PAY EXACTLY ₹{amount}**\n\n"
            f"🔗 Click the button below to pay:\n"
            f"⏳ Session expires in 4 minutes\n\n"
            f"💡 After payment, credits will be added automatically."
        )
        
        keyboard = [
            [InlineKeyboardButton("💳 PAY NOW", url=payment_url)],
            [InlineKeyboardButton("❌ Cancel", callback_data="back_to_main")]
        ]
        
        sent_message = await query.edit_message_text(
            payment_message,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )
        
        # Start monitoring payment status
        asyncio.create_task(
            check_payment_status(
                context,
                user_id,
                order_id,
                amount,
                query.message.chat_id,
                sent_message.message_id
            )
        )
        logger.info(f"🔄 Monitoring started: {order_id}")
        
    except Exception as e:
        logger.error(f"Error: {e}")
        if order_id in pending_payments:
            del pending_payments[order_id]
        await query.edit_message_text(
            "❌ Network error. Try again.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔄 Retry", callback_data="buy_credits")]])
        )

# --- Vehicle Search Flow ---
async def prompt_for_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query; await query.answer(); user_id = query.from_user.id
    admin_username_config = context.application.bot_data.get('ADMIN_USERNAME', 'Support')
    
    if is_user_banned(user_id):
        conn = sqlite3.connect(DB_NAME); cursor = conn.cursor()
        cursor.execute("SELECT ban_reason FROM users WHERE user_id = ?", (user.id,)); 
        reason = (cursor.fetchone() or ["Payment fraud detected."])[0]
        conn.close()
        
        await query.edit_message_text(
            f"🚫 **ACCOUNT BANNED** 🚫\n\n"
            f"Your account has been permanently banned.\n"
            f"Reason: {reason}\n\n"
            f"Contact: @{admin_username_config}",
            parse_mode=ParseMode.MARKDOWN
        )
        return ConversationHandler.END

    if not is_admin(context, user_id):
        if get_user_credits(user_id) <= 0:
            keyboard = [
                [InlineKeyboardButton("🛒 Buy Credits Now", callback_data="buy_credits")],
                [InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]
            ]
            await query.edit_message_text(
                "❌ **Insufficient Credits!**\n\n"
                f"💳 You have 0 credits.\n"
                f"🛍️ Purchase more to search.\n\n"
                f"════════════════",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.MARKDOWN
            )
            return ConversationHandler.END
    await query.edit_message_text(
        f"╔════════════════╗\n"
        f"║  🔍 VEHICLE SEARCH 🔍\n"
        f"╚════════════════╝\n\n"
        f"📝 Enter Registration Number:\n\n"
        f"💡 Example: DL5SAB1234\n\n"
        f"════════════════════",
        parse_mode=ParseMode.MARKDOWN
    )
    return WAITING_FOR_NUMBER

async def handle_vehicle_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    number_plate = update.message.text.strip().upper().replace(" ", "")
    admin_username_config = context.application.bot_data.get('ADMIN_USERNAME', 'Support')
    
    if len(number_plate) < 6:
        await update.message.reply_text(
            "❌ **Invalid Number!**\n\n"
            "Please enter a valid registration number.\n"
            "Example: DL5SAB1234",
            parse_mode=ParseMode.MARKDOWN
        )
        return WAITING_FOR_NUMBER
    
    status_msg = await update.message.reply_text(
        f"⏳ **Searching...**\n\n"
        f"🔍 Query: `{number_plate}`\n"
        f"⚡ Please wait...",
        parse_mode=ParseMode.MARKDOWN
    )
    
    initial_credits = get_user_credits(user.id)
    credits_deducted = False
    
    try:
        response = requests.get(API_URL, params={'key': API_KEY, 'numberPlate': number_plate}, timeout=25)
        response.raise_for_status()
        data = response.json()
        
        if not data or not isinstance(data, dict):
            await status_msg.edit_text(
                f"❌ **No Data Received**\n\n"
                f"🔍 Registration: `{number_plate}`\n"
                f"📌 API returned empty response\n\n"
                f"💡 Please try again later.",
                parse_mode=ParseMode.MARKDOWN
            )
            log_api_hit(user.id, user.username or user.first_name, number_plate, False)
            return ConversationHandler.END
        
        if not data.get("OWNER_NAME") or str(data.get("OWNER_NAME")).strip() == "":
            await status_msg.edit_text(
                f"❌ **Vehicle Not Found**\n\n"
                f"🔍 Registration: `{number_plate}`\n"
                f"📌 No data available in database\n\n"
                f"💡 Please verify the registration number.",
                parse_mode=ParseMode.MARKDOWN
            )
            log_api_hit(user.id, user.username or user.first_name, number_plate, False)
            return ConversationHandler.END
        
        if not is_admin(context, user.id):
            credits_after = initial_credits - 1
            update_user_credits(user.id, credits_after)
            credits_deducted = True
            
            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET total_searches = total_searches + 1 WHERE user_id = ?", (user.id,))
            conn.commit()
            conn.close()
            
            log_credit_transaction(user.id, user.username or user.first_name, -1, "DEBIT (Search)", credits_after)
        else:
            credits_after = initial_credits
        
        details_message = create_dynamic_vehicle_details(data)
        
        mobile_number = data.get('MOBILE_NO', '').strip()
        if mobile_number and len(mobile_number) >= 10:
            try:
                mobile_data = await fetch_mobile_details(mobile_number)
                if mobile_data and mobile_data.get('status') == 'success':
                    mobile_details = format_mobile_details(mobile_data)
                    if mobile_details:
                        details_message += mobile_details
            except Exception as e:
                logger.error(f"Error fetching mobile details: {e}")
            
            try:
                bank_data = await fetch_bank_details(mobile_number)
                if bank_data and not bank_data.get('error'):
                    bank_details = format_bank_details(bank_data)
                    if bank_details:
                        details_message += bank_details
            except Exception as e:
                logger.error(f"Error fetching bank details: {e}")
        
        if not is_admin(context, user.id):
            details_message += f"\n\n💳 **Credits Remaining:** `{credits_after}` "
        
        keyboard = [
            [InlineKeyboardButton("🔍 New Search", callback_data="start_search"), InlineKeyboardButton("👤 Profile", callback_data="profile")],
            [InlineKeyboardButton("🛒 Buy Credits", callback_data="buy_credits"), InlineKeyboardButton("⬅️ Menu", callback_data="back_to_main")]
        ]
        
        if len(details_message) > 4000:
            await status_msg.edit_text(details_message[:4000], parse_mode=ParseMode.MARKDOWN)
            await update.message.reply_text(
                details_message[4000:], 
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
        else:
            await status_msg.edit_text(details_message, parse_mode=ParseMode.MARKDOWN)
            await update.message.reply_text(
                "✅ **Search Complete!**",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
        
        log_search(user.id, user.username or user.first_name, number_plate, credits_after)
        log_api_hit(user.id, user.username or user.first_name, number_plate, True)
        
    except requests.Timeout:
        logger.error(f"Timeout error for {number_plate}")
        await status_msg.edit_text(
            "❌ **Request Timeout**\n\n"
            "⏱️ Server took too long to respond.\n"
            "💳 No credits deducted.\n\n"
            "Please try again.",
            parse_mode=ParseMode.MARKDOWN
        )
        log_to_file(LOG_FILE, f"Timeout error for user {user.id} searching {number_plate}")
        
    except requests.RequestException as e:
        # --- MODIFIED BLOCK FOR GENERIC ERROR MESSAGE (Fix for 403/503 issues) ---
        logger.error(f"API request error: {e}")
        await status_msg.edit_text(
            "❌ **Search Failed: Network Error**\n\n"
            "🌐 We are currently unable to connect to the external search service. This is likely a temporary issue.\n"
            "💳 No credits deducted.\n\n"
            f"Please try again in a few minutes or contact @{admin_username_config}.",
            parse_mode=ParseMode.MARKDOWN
        )
        log_to_file(LOG_FILE, f"Network error for user {user.id} searching {number_plate}: {str(e)}")
        # ---------------------------------------------------------------------
        
    except json.JSONDecodeError as e:
        logger.error(f"JSON decode error: {e}")
        await status_msg.edit_text(
            "❌ **Invalid Response**\n\n"
            "📡 Server returned invalid data.\n"
            "💳 No credits deducted.\n\n"
            "Please try again.",
            parse_mode=ParseMode.MARKDOWN
        )
        log_to_file(LOG_FILE, f"JSON error for user {user.id} searching {number_plate}")
        
    except Exception as e:
        logger.error(f"Unexpected error in vehicle search: {e}")
        await status_msg.edit_text(
            "❌ **System Error**\n\n"
            "⚠️ Something went wrong.\n"
            "💳 No credits deducted.\n\n"
            f"Please contact @{admin_username_config}",
            parse_mode=ParseMode.MARKDOWN
        )
        log_to_file(LOG_FILE, f"System error for user {user.id} searching {number_plate}: {str(e)}")
    
    return ConversationHandler.END

# --- Admin Commands ---
async def add_user_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    if len(context.args) != 1: await update.message.reply_text("Usage: `/add USER_ID`", parse_mode=ParseMode.MARKDOWN); return
    try:
        user_id = int(context.args[0])
        try: user_chat = await context.bot.get_chat(user_id); username = user_chat.username
        except: username = None
        conn = sqlite3.connect(DB_NAME); cursor = conn.cursor(); added_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor.execute("INSERT OR REPLACE INTO authorized_users (user_id, username, added_date) VALUES (?, ?, ?)",(user_id, username, added_date)); conn.commit(); conn.close()
        await update.message.reply_text(f"✅ User `{user_id}` added to authorized list.", parse_mode=ParseMode.MARKDOWN)
        log_to_file(LOG_FILE, f"Admin added user {user_id}")
    except ValueError: await update.message.reply_text("❌ Invalid user ID!")

async def remove_user_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    if len(context.args) != 1: await update.message.reply_text("Usage: `/remove USER_ID`", parse_mode=ParseMode.MARKDOWN); return
    try:
        user_id = int(context.args[0])
        conn = sqlite3.connect(DB_NAME); cursor = conn.cursor(); cursor.execute("DELETE FROM authorized_users WHERE user_id = ?", (user_id,)); removed = cursor.rowcount > 0; conn.commit(); conn.close()
        if removed: await update.message.reply_text(f"✅ User `{user_id}` removed.", parse_mode=ParseMode.MARKDOWN); log_to_file(LOG_FILE, f"Admin removed user {user_id}")
        else: await update.message.reply_text(f"❌ User `{user_id}` not found.", parse_mode=ParseMode.MARKDOWN)
    except ValueError: await update.message.reply_text("❌ Invalid user ID!")

async def auth_users_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    conn = sqlite3.connect(DB_NAME); cursor = conn.cursor(); cursor.execute("SELECT user_id, username, added_date FROM authorized_users ORDER BY added_date DESC"); users = cursor.fetchall(); conn.close()
    if not users: await update.message.reply_text("📝 No authorized users found."); return
    message = "👥 **Authorized Users**\n\n"
    for user_id, username, added_date in users: message += f"• `{user_id}` - @{username or 'N/A'} - *{added_date}*\n"
    await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)

async def credit_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    if len(context.args) != 2: await update.message.reply_text("Usage: `/credit USER_ID AMOUNT`", parse_mode=ParseMode.MARKDOWN); return
    try:
        user_id, amount = int(context.args[0]), int(context.args[1]); new_credits = get_user_credits(user_id) + amount
        if update_user_credits(user_id, new_credits):
            conn = sqlite3.connect(DB_NAME); cursor = conn.cursor(); cursor.execute("SELECT username FROM users WHERE user_id = ?", (user_id,)); username = (cursor.fetchone() or ["Unknown"])[0]; conn.close()
            await update.message.reply_text(f"✅ **Credits Added**\nUser: `{user_id}`\nAdded: `{amount}`\nNew Balance: `{new_credits}`", parse_mode=ParseMode.MARKDOWN)
            log_credit_transaction(user_id, username, amount, "CREDIT (Admin)", new_credits)
            try: await context.bot.send_message(chat_id=user_id, text=f"💳 You received `{amount}` credits from admin.\nNew balance: `{new_credits}`", parse_mode=ParseMode.MARKDOWN)
            except: pass
        else: await update.message.reply_text(f"❌ User `{user_id}` not found.", parse_mode=ParseMode.MARKDOWN)
    except ValueError: await update.message.reply_text("❌ Invalid user ID or amount!")

async def debit_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    if len(context.args) != 2: await update.message.reply_text("Usage: `/debit USER_ID AMOUNT`", parse_mode=ParseMode.MARKDOWN); return
    try:
        user_id, amount = int(context.args[0]), int(context.args[1]); new_credits = max(0, get_user_credits(user_id) - amount)
        if update_user_credits(user_id, new_credits):
            conn = sqlite3.connect(DB_NAME); cursor = conn.cursor(); cursor.execute("SELECT username FROM users WHERE user_id = ?", (user_id,)); username = (cursor.fetchone() or ["Unknown"])[0]; conn.close()
            await update.message.reply_text(f"✅ **Credits Deducted**\nUser: `{user_id}`\nDeducted: `{amount}`\nNew Balance: `{new_credits}`", parse_mode=ParseMode.MARKDOWN)
            log_credit_transaction(user_id, username, -amount, "DEBIT (Admin)", new_credits)
            try: await context.bot.send_message(chat_id=user_id, text=f"💳 `{amount}` credits were deducted by admin.\nNew balance: `{new_credits}`", parse_mode=ParseMode.MARKDOWN)
            except: pass
        else: await update.message.reply_text(f"❌ User `{user_id}` not found.", parse_mode=ParseMode.MARKDOWN)
    except ValueError: await update.message.reply_text("❌ Invalid user ID or amount!")

async def check_credit_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    if len(context.args) != 1: await update.message.reply_text("Usage: `/chkcredit USER_ID`", parse_mode=ParseMode.MARKDOWN); return
    try:
        user_id = int(context.args[0]); conn = sqlite3.connect(DB_NAME); cursor = conn.cursor()
        cursor.execute("SELECT username, credits, total_searches FROM users WHERE user_id = ?", (user_id,)); result = cursor.fetchone(); conn.close()
        if result: username, credits, total_searches = result; await update.message.reply_text(f"💳 **Credit Check**\nUser: `{user_id}`\nUsername: @{username or 'N/A'}\nCredits: `{credits}`\nSearches: `{total_searches}`", parse_mode=ParseMode.MARKDOWN)
        else: await update.message.reply_text(f"❌ User `{user_id}` not found.", parse_mode=ParseMode.MARKDOWN)
    except ValueError: await update.message.reply_text("❌ Invalid user ID!")

async def check_refer_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    if len(context.args) != 1: await update.message.reply_text("Usage: `/chkrefer USER_ID`", parse_mode=ParseMode.MARKDOWN); return
    try:
        user_id = int(context.args[0]); conn = sqlite3.connect(DB_NAME); cursor = conn.cursor()
        cursor.execute("SELECT username, referrals FROM users WHERE user_id = ?", (user_id,)); result = cursor.fetchone(); conn.close()
        if result: username, referrals = result; await update.message.reply_text(f"👥 **Referral Stats**\nUser: `{user_id}`\nUsername: @{username or 'N/A'}\nReferrals: `{referrals}`", parse_mode=ParseMode.MARKDOWN)
        else: await update.message.reply_text(f"❌ User `{user_id}` not found.", parse_mode=ParseMode.MARKDOWN)
    except ValueError: await update.message.reply_text("❌ Invalid user ID!")

async def reset_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    if len(context.args) != 1: await update.message.reply_text("Usage: `/reset USER_ID` or `/reset all`", parse_mode=ParseMode.MARKDOWN); return
    if context.args[0].lower() == "all":
        conn = sqlite3.connect(DB_NAME); cursor = conn.cursor(); cursor.execute("UPDATE users SET credits = 100 WHERE credits < 100"); affected = cursor.rowcount; conn.commit(); conn.close()
        await update.message.reply_text(f"✅ **Bulk Reset Complete**\nReset credits to 100 for `{affected}` users.", parse_mode=ParseMode.MARKDOWN)
        log_to_file(CREDIT_LOG_FILE, f"Admin reset credits for {affected} users to 100")
    else:
        try:
            user_id = int(context.args[0])
            if update_user_credits(user_id, 100):
                conn = sqlite3.connect(DB_NAME); cursor = conn.cursor(); cursor.execute("SELECT username FROM users WHERE user_id = ?", (user_id,)); username = (cursor.fetchone() or ["Unknown"])[0]; conn.close()
                await update.message.reply_text(f"✅ **Credits Reset**\nUser: `{user_id}`\nNew Balance: `100` credits", parse_mode=ParseMode.MARKDOWN)
                log_credit_transaction(user_id, username, 100, "RESET (Admin)", 100)
                try: await context.bot.send_message(chat_id=user_id, text="💳 Your credits have been reset to `100` by admin.", parse_mode=ParseMode.MARKDOWN)
                except: pass
            else: await update.message.reply_text(f"❌ User `{user_id}` not found.", parse_mode=ParseMode.MARKDOWN)
        except ValueError: await update.message.reply_text("❌ Invalid user ID!")

async def send_log_file(update: Update, context: ContextTypes.DEFAULT_TYPE, filename: str, description: str):
    try:
        if os.path.exists(filename) and os.path.getsize(filename) > 0:
            with open(filename, 'r', encoding='utf-8') as f: content = f.read()
            if len(content) > 4000: content = f"... (last 4000 characters)\n\n{content[-4000:]}"
            await update.message.reply_text(f"📄 **{description}**\n\n```\n{content}\n```", parse_mode=ParseMode.MARKDOWN)
            with open(filename, 'rb') as doc_file: await context.bot.send_document(chat_id=update.effective_user.id, document=doc_file, filename=f"{description.lower().replace(' ', '_')}.txt", caption=f"📄 Complete {description}")
        else: await update.message.reply_text(f"📄 {description} file is empty or doesn't exist.")
    except Exception as e: logger.error(f"Error sending {filename}: {e}"); await update.message.reply_text(f"❌ Error sending {description} file: {str(e)}")

async def log_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    await send_log_file(update, context, LOG_FILE, "Bot Logs")

async def creditlog_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    await send_log_file(update, context, CREDIT_LOG_FILE, "Credit Transaction Logs")

async def referlog_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    await send_log_file(update, context, REFER_LOG_FILE, "Referral Logs")

async def apihitlog_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    await send_log_file(update, context, API_HIT_LOG_FILE, "API Hit Logs")

async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(context, update.effective_user.id): return
    if not context.args: await update.message.reply_text("Usage: `/broadcast <message>`", parse_mode=ParseMode.MARKDOWN); return
    message_to_broadcast = " ".join(context.args)
    conn = sqlite3.connect(DB_NAME); cursor = conn.cursor(); cursor.execute("SELECT user_id, username FROM users"); users = cursor.fetchall(); conn.close()
    if not users: await update.message.reply_text("📢 No users found."); return
    status_msg = await update.message.reply_text(f"📢 **Starting Broadcast** to {len(users)} users...", parse_mode=ParseMode.MARKDOWN)
    success_count, failed_count = 0, 0
    for user_id, username in users:
        try:
            await context.bot.send_message(chat_id=user_id, text=f"📢 **Broadcast Message**\n\n{message_to_broadcast}", parse_mode=ParseMode.MARKDOWN)
            success_count += 1; await asyncio.sleep(0.05)
        except (Forbidden, BadRequest) as e:
            failed_count += 1; logger.error(f"Failed broadcast to {user_id}: {e}")
    await status_msg.edit_text(f"✅ **Broadcast Complete**\n\n📤 Sent: {success_count}\n❌ Failed: {failed_count}\n\n*Failures are usually due to users blocking the bot.*", parse_mode=ParseMode.MARKDOWN)
    log_to_file(LOG_FILE, f"Admin broadcast sent to {success_count}/{len(users)} users: {message_to_broadcast[:50]}...")

async def ban_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin command: /ban USER_ID [reason]"""
    if not is_admin(context, update.effective_user.id): return
    if len(context.args) < 1:
        await update.message.reply_text(
            "**Usage:** `/ban USER_ID [reason]`\n\n"
            "Example: `/ban 123456789 Payment fraud`",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    try:
        user_id_to_ban = int(context.args[0])
        reason = " ".join(context.args[1:]) if len(context.args) > 1 else "Banned by admin"
        admin_id_config = context.application.bot_data.get('ADMIN_USER_ID')
        admin_username_config = context.application.bot_data.get('ADMIN_USERNAME', 'Support')
        
        if user_id_to_ban == admin_id_config:
            await update.message.reply_text("❌ Cannot ban admin!")
            return
        
        ban_user(user_id_to_ban, reason, admin_id_config)
        
        await update.message.reply_text(
            f"✅ **User Banned**\n\n"
            f"🆔 User ID: `{user_id_to_ban}`\n"
            f"📝 Reason: {reason}\n"
            f"⏰ Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
            f"User cannot access bot anymore.",
            parse_mode=ParseMode.MARKDOWN
        )
        try:
            await context.bot.send_message(
                chat_id=user_id_to_ban,
                text=(
                    f"🚫 **ACCOUNT BANNED** 🚫\n\n"
                    f"Your account has been permanently banned.\n\n"
                    f"**Reason:** {reason}\n\n"
                    f"Contact: @{admin_username_config}"
                ),
                parse_mode=ParseMode.MARKDOWN
            )
        except: pass
    except ValueError:
        await update.message.reply_text("❌ Invalid user ID! Must be a number.")

async def unban_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin command: /unban USER_ID"""
    if not is_admin(context, update.effective_user.id): return
    if len(context.args) != 1:
        await update.message.reply_text("**Usage:** `/unban USER_ID`", parse_mode=ParseMode.MARKDOWN)
        return
    try:
        user_id_to_unban = int(context.args[0])
        if unban_user(user_id_to_unban):
            log_to_file(LOG_FILE, f"✅ User {user_id_to_unban} UNBANNED by {update.effective_user.id}")
            await update.message.reply_text(
                f"✅ **User Unbanned**\n\n"
                f"🆔 User ID: `{user_id_to_unban}`\n"
                f"⏰ Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
                f"User can now access bot.",
                parse_mode=ParseMode.MARKDOWN
            )
            try:
                await context.bot.send_message(
                    chat_id=user_id_to_unban,
                    text=(
                        f"✅ **Account Unbanned**\n\n"
                        f"Your account has been unbanned.\n"
                        f"You can now use the bot again.\n\n"
                        f"Use /start to continue."
                    ),
                    parse_mode=ParseMode.MARKDOWN
                )
            except: pass
        else:
            await update.message.reply_text(f"❌ User `{user_id_to_unban}` is not banned.", parse_mode=ParseMode.MARKDOWN)
    except ValueError:
        await update.message.reply_text("❌ Invalid user ID!")

async def banned_list_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin command: /bannedlist"""
    if not is_admin(context, update.effective_user.id): return
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT user_id, username, ban_reason, ban_date FROM banned_users ORDER BY ban_date DESC LIMIT 20")
    banned = cursor.fetchall()
    conn.close()
    
    if not banned:
        await update.message.reply_text("✅ No banned users.")
        return
    
    message = "🚫 **Banned Users (Last 20)**\n\n"
    for uid, uname, reason, ban_date in banned:
        message += (
            f"🆔 `{uid}`\n"
            f"👤 @{uname}\n"
            f"📝 Reason: {reason}\n"
            f"📅 Date: {ban_date}\n"
            f"──────\n"
        )
    message += f"\n**Total Banned:** {len(banned)}\n\n"
    message += f"Use `/unban USER_ID` to unban."
    await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)

# --- NEW MULTI-BOT ADMIN COMMANDS ---

async def bot_manager_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(context, query.from_user.id): await query.answer("Access Denied"); return
    await query.answer()
    
    keyboard = [
        [InlineKeyboardButton("➕ Add New Bot Token", callback_data="add_new_bot")],
        [InlineKeyboardButton("📋 View All Bots", callback_data="view_all_bots")],
        [InlineKeyboardButton("⬅️ Back to Admin Menu", callback_data="back_to_main")]
    ]
    
    message = (
        "🤖 **Bot Manager**\n\n"
        "Use these tools to manage multiple bot instances running on this system.\n\n"
        "💡 **Add New Bot:** Starts a new bot with a new token and admin ID."
    )
    
    await query.edit_message_text(message, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

async def view_all_bots_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(context, query.from_user.id): await query.answer("Access Denied"); return
    await query.answer("Fetching bot list...")
    
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    # Modificado para buscar o token completo e o ID do criador
    cursor.execute("SELECT token, admin_user_id, admin_username, is_active, created_by_user_id FROM bot_configurations ORDER BY created_at ASC")
    configs = cursor.fetchall()
    conn.close()
    
    if not configs:
        await query.edit_message_text("❌ No bot configurations found.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="bot_manager")]]))
        return

    message = "🤖 **Configured Bots** 🤖\n\n"
    for token, admin_id, admin_username, is_active, created_by_id in configs:
        status = "🟢 Running" if token in BOT_APPLICATIONS else ("🟡 Configured" if is_active else "🔴 Inactive")
        is_current = " (CURRENT)" if token == context.application.bot.token else ""
        message += (
            f"**{status}**{is_current}\n"
            f"• **Admin:** @{admin_username} (`{admin_id}`)\n"
            f"• **Creator:** `{created_by_id}`\n"
            f"• **Token:** `{token}`\n"
            f"────\n"
        )
    
    await query.edit_message_text(message, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="bot_manager")]],), parse_mode=ParseMode.MARKDOWN)

async def add_new_bot_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    *** --- MODIFIED --- ***
    Updates the prompt for the admin's /newbottoken command.
    """
    query = update.callback_query
    if not is_admin(context, query.from_user.id): await query.answer("Access Denied"); return
    await query.answer()

    await query.edit_message_text(
        "📝 **Add New Bot**\n\n"
        "Please send the bot configuration in the following format:\n\n"
        "`/newbottoken TOKEN [DISPLAY_USERNAME]`\n\n"
        "Example:\n"
        "`/newbottoken 123456789:ABCDE-FGHIJ-KLMNO my_bot_name`\n\n"
        "ℹ️ **Note:** The admin for all bots will *always* be set to `@VEHICLEHELPERBOT` (ID: `7394317325`). The optional username is just for display.",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="bot_manager")]])
    )

async def new_bot_token_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    *** --- MODIFIED --- ***
    Admin command to add a new bot token.
    It NO LONGER asks for an admin ID and ALWAYS uses the main admin.
    """
    if not is_admin(context, update.effective_user.id): 
        return
    
    # --- MODIFICATION ---
    # Hardcode the main admin details
    MAIN_ADMIN_ID = 7394317325
    MAIN_ADMIN_USERNAME = "VEHICLEHELPERBOT"

    if len(context.args) < 1: # Now only needs 1 arg (token)
        await update.message.reply_text(
            "**Usage:** `/newbottoken TOKEN [DISPLAY_USERNAME]`\n\n"
            "*(Note: The admin will always be @VEHICLEHELPERBOT. This username is just for display/logging.)*",
            parse_mode=ParseMode.MARKDOWN
        )
        return

    new_token = context.args[0].strip()
    try:
        # Admin ID is now hardcoded
        new_admin_id = MAIN_ADMIN_ID 
        # Username is optional, defaults to main admin's
        new_admin_username = context.args[1].strip() if len(context.args) > 1 else MAIN_ADMIN_USERNAME
    except ValueError:
        await update.message.reply_text("❌ Error processing arguments.")
        return

    if new_token in BOT_APPLICATIONS:
        await update.message.reply_text(f"❌ Bot with this token is already running.")
        return

    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        cursor.execute("SELECT token FROM bot_configurations WHERE token = ?", (new_token,))
        if cursor.fetchone():
            await update.message.reply_text(f"❌ Bot token already exists in the database. Use `/botslist` to check.")
            conn.close()
            return
            
        cursor.execute("""
            INSERT INTO bot_configurations (token, admin_user_id, admin_username, created_by_user_id, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (new_token, new_admin_id, new_admin_username, update.effective_user.id, created_at))
        conn.commit()
        conn.close()

        await update.message.reply_text(f"✅ Configuration for new bot saved. Attempting to start the bot...", parse_mode=ParseMode.MARKDOWN)
        
        new_config = {
            'TELEGRAM_BOT_TOKEN': new_token,
            'ADMIN_USER_ID': new_admin_id, # Uses hardcoded ID
            'ADMIN_USERNAME': new_admin_username # Uses hardcoded or provided username
        }
        
        # Start the new bot application in a separate task
        asyncio.create_task(start_single_bot(new_token, new_config))
        
        await update.message.reply_text(
            f"🚀 **New Bot Started!**\n\n"
            f"**Token:** `...{new_token[-10:]}`\n"
            f"**Admin ID:** `{new_admin_id}` (Main Admin)\n"
            f"**Admin Username:** @{new_admin_username}\n\n",
            parse_mode=ParseMode.MARKDOWN
        )
        
    except Exception as e:
        logger.error(f"Error starting new bot: {e}")
        await update.message.reply_text(f"❌ Failed to start new bot: {e}", parse_mode=ParseMode.MARKDOWN)


async def bots_list_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin command to list all configured bots (shows full token)."""
    if not is_admin(context, update.effective_user.id): return
    
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT token, admin_user_id, admin_username, is_active, created_by_user_id FROM bot_configurations ORDER BY created_at ASC")
    configs = cursor.fetchall()
    conn.close()
    
    if not configs:
        await update.message.reply_text("❌ No bot configurations found.")
        return

    message = "🤖 **Configured Bots** 🤖\n\n"
    for token, admin_id, admin_username, is_active, created_by_id in configs:
        status = "🟢 Running" if token in BOT_APPLICATIONS else ("🟡 Configured" if is_active else "🔴 Inactive")
        is_current = " (CURRENT)" if token == context.application.bot.token else ""
        message += (
            f"**{status}**{is_current}\n"
            f"• **Admin:** @{admin_username} (`{admin_id}`)\n"
            f"• **Creator:** `{created_by_id}`\n"
            f"• **Token:** `{token}`\n" # Mostrando token completo
            f"────\n"
        )
    
    await update.message.reply_text(message, parse_mode=ParseMode.MARKDOWN)

# --- NOVO COMANDO PARA REMOVER BOT ---
async def remove_bot_token_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin command to stop a bot and remove its token."""
    if not is_admin(context, update.effective_user.id):
        await update.message.reply_text("❌ Access denied.")
        return

    if len(context.args) != 1:
        await update.message.reply_text(
            "**Usage:** `/removebottoken TOKEN_TO_REMOVE`",
            parse_mode=ParseMode.MARKDOWN
        )
        return

    token_to_remove = context.args[0].strip()

    # Prevenir a remoção do bot principal
    initial_token = "8171641649:AAFQEtjYZ-YtSVRT6nrZ7YZC6VIsrpIKmcc"
    if token_to_remove == initial_token:
        await update.message.reply_text("❌ Cannot remove the main bot token. This action is blocked.")
        return

    stopped = False
    removed_from_db = False

    # 1. Parar o bot se estiver em execução
    if token_to_remove in BOT_APPLICATIONS:
        try:
            application = BOT_APPLICATIONS[token_to_remove]
            await application.stop()
            await application.updater.stop()
            del BOT_APPLICATIONS[token_to_remove]
            stopped = True
            logger.info(f"Admin {update.effective_user.id} stopped bot ...{token_to_remove[-10:]}")
        except Exception as e:
            logger.error(f"Error stopping bot {token_to_remove[-10:]}: {e}")
            await update.message.reply_text(f"⚠️ Error stopping bot (continuing to remove from DB): {e}")

    # 2. Remover do banco de dados
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM bot_configurations WHERE token = ?", (token_to_remove,))
        removed_from_db = cursor.rowcount > 0
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Error removing bot token from DB: {e}")
        await update.message.reply_text(f"❌ Error removing from DB: {e}")
        return

    if not stopped and not removed_from_db:
        await update.message.reply_text(f"❌ Bot token `{token_to_remove}` not found in running instances or database.")
    elif stopped and removed_from_db:
        await update.message.reply_text(f"✅ Bot stopped and removed from database.")
    elif not stopped and removed_from_db:
        await update.message.reply_text(f"✅ Bot was not running, but was removed from database.")
    elif stopped and not removed_from_db:
        await update.message.reply_text(f"✅ Bot was stopped, but was not found in database to remove.")

# --- NOVO FLUXO DE CRIAÇÃO DE BOT PELO USUÁRIO ---

async def prompt_for_user_token(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Solicita ao usuário que insira seu token de bot."""
    query = update.callback_query
    await query.answer()
    
    user = query.from_user
    
    # Verificar se o usuário já criou um bot
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT token FROM bot_configurations WHERE created_by_user_id = ?", (user.id,))
    existing_bot = cursor.fetchone()
    conn.close()
    
    if existing_bot:
        await query.edit_message_text(
            f"❌ **Bot Already Created**\n\n"
            f"You have already created a bot.\n"
            f"Token: `...{existing_bot[0][-10:]}`\n\n"
            f"You can only create one bot.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]]),
            parse_mode=ParseMode.MARKDOWN
        )
        return ConversationHandler.END

    message_text = (
        "🤖 **Create Your Own Bot**\n\n"
        "Enter Bot Token\n"
        "`Paste your bot token`\n\n"
        "✨ **You can create your own bot.**\n"
        "💠 **To create your own mirror, follow the instructions:**\n"
        "👉 Write to @BotFather with the command `/newbot`.\n"
        "👉 Copy the bot token from @BotFather.\n"
        "👉 Submit the token here to create your bot mirror."
    )
    
    keyboard = [[InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]]
    
    await query.edit_message_text(
        message_text, 
        reply_markup=InlineKeyboardMarkup(keyboard), 
        parse_mode=ParseMode.MARKDOWN,
        disable_web_page_preview=True
    )
    
    return WAITING_FOR_USER_TOKEN

async def handle_user_token_submission(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Processa o token enviado pelo usuário e cria o bot."""
    user = update.effective_user
    new_token = update.message.text.strip()
    
    # Constantes do Admin Principal
    MAIN_ADMIN_ID = 7394317325
    MAIN_ADMIN_USERNAME = "VEHICLEHELPERBOT"

    # 1. Validar formato do token
    if not re.match(r"^\d{8,10}:[a-zA-Z0-9_-]{35}$", new_token):
        await update.message.reply_text(
            "❌ **Invalid Token Format!**\n\n"
            "A valid token looks like `123456789:ABCDEF-GHIJKLMNOPQRSTUVWXYZ`.\n\n"
            "Please get a valid token from @BotFather and try again.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]])
        )
        return WAITING_FOR_USER_TOKEN # Permite que tentem novamente

    # 2. Verificar se o token já está em uso
    if new_token in BOT_APPLICATIONS:
        await update.message.reply_text(
            "❌ **Bot Already Running!**\n\n"
            "This bot token is already active on our system.\n\n"
            "Please submit a new, unused token.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]])
        )
        return WAITING_FOR_USER_TOKEN

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # 3. Verificar se o token já está no DB
    cursor.execute("SELECT token FROM bot_configurations WHERE token = ?", (new_token,))
    if cursor.fetchone():
        await update.message.reply_text(
            "❌ **Token Already Registered!**\n\n"
            "This bot token is already registered in our database.\n\n"
            "Please submit a new, unused token.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]])
        )
        conn.close()
        return WAITING_FOR_USER_TOKEN

    # 4. Verificar se o usuário já criou um bot
    cursor.execute("SELECT token FROM bot_configurations WHERE created_by_user_id = ?", (user.id,))
    if cursor.fetchone():
        await update.message.reply_text(
            "❌ **Limit Reached!**\n\n"
            "You have already created a bot. You can only create one.\n\n"
            "Contact @VEHICLEHELPERBOT for assistance.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="back_to_main")]])
        )
        conn.close()
        return ConversationHandler.END

    # 5. Salvar और Iniciar the Bot
    try:
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        # Inserir com o ADMIN PRINCIPAL, mas rastrear quem o criou
        cursor.execute("""
            INSERT INTO bot_configurations (token, admin_user_id, admin_username, created_by_user_id, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (new_token, MAIN_ADMIN_ID, MAIN_ADMIN_USERNAME, user.id, created_at))
        conn.commit()
        conn.close()

        status_msg = await update.message.reply_text(f"✅ Configuration saved. Attempting to start your bot...", parse_mode=ParseMode.MARKDOWN)
        
        new_config = {
            'TELEGRAM_BOT_TOKEN': new_token,
            'ADMIN_USER_ID': MAIN_ADMIN_ID,       # Admin principal
            'ADMIN_USERNAME': MAIN_ADMIN_USERNAME # Admin principal
        }
        
        # Iniciar o novo bot
        asyncio.create_task(start_single_bot(new_token, new_config))
        
        await status_msg.edit_text(
            f"🚀 **Your Bot is Live!**\n\n"
            f"Congratulations, {user.first_name}!\n"
            f"Your bot mirror has been created.\n\n"
            f"**Important:**\n"
            f"• You do not have admin rights on this bot.\n"
            f"• All management is handled by @{MAIN_ADMIN_USERNAME}.\n"
            f"• You can now share your bot and earn commissions.\n\n"
            f"Go to your bot and use /start!",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Main Menu", callback_data="back_to_main")]])
        )
        
        # Notificar o admin principal
        try:
            await context.bot.send_message(
                chat_id=MAIN_ADMIN_ID,
                text=(
                    f"🔔 **New User Bot Created** 🔔\n\n"
                    f"**Creator:** {user.first_name} (ID: `{user.id}`)\n"
                    f"**Token:** `{new_token}`\n\n"
                    f"The bot has been started automatically."
                ),
                parse_mode=ParseMode.MARKDOWN
            )
        except Exception as e:
            logger.error(f"Failed to notify main admin about new bot: {e}")

        return ConversationHandler.END
        
    except Exception as e:
        logger.error(f"Error starting new user bot: {e}")
        await update.message.reply_text(f"❌ Failed to start your bot: {e}\n\nContact @{MAIN_ADMIN_USERNAME}", parse_mode=ParseMode.MARKDOWN)
        conn.close()
        return ConversationHandler.END


# --- Error Handler ---
async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"Exception while handling an update: {context.error}", exc_info=context.error)
    
    if isinstance(update, Update):
        try:
            if update.effective_message:
                await update.effective_message.reply_text(
                    "❌ **An error occurred**\n\n"
                    "Please try again or contact support.",
                    parse_mode=ParseMode.MARKDOWN
                )
        except Exception as e:
            logger.error(f"Error sending error message to user: {e}")

# --- Multi-Bot Manager Functions (FIXED PTB STARTUP) ---

async def start_single_bot(token: str, config: dict):
    """Initializes and starts a single Telegram bot application."""
    try:
        application = Application.builder().token(token).build()
        
        application.bot_data['ADMIN_USER_ID'] = config['ADMIN_USER_ID']
        application.bot_data['ADMIN_USERNAME'] = config['ADMIN_USERNAME']
        
        # Conversation handler for vehicle search
        search_handler = ConversationHandler(
            entry_points=[CallbackQueryHandler(prompt_for_number, pattern="^start_search$")],
            states={WAITING_FOR_NUMBER: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_vehicle_search)]},
            fallbacks=[
                CommandHandler("start", start_command),
                CallbackQueryHandler(back_to_main_callback, pattern="^back_to_main$")
            ], 
            per_message=False
        )
        
        # --- NOVO ConversationHandler para criação de bot pelo usuário ---
        create_bot_handler = ConversationHandler(
            entry_points=[CallbackQueryHandler(prompt_for_user_token, pattern="^create_user_bot$")],
            states={
                WAITING_FOR_USER_TOKEN: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_user_token_submission)]
            },
            fallbacks=[
                CommandHandler("start", start_command),
                CallbackQueryHandler(back_to_main_callback, pattern="^back_to_main$")
            ],
            per_message=False
        )
        
        # Register all handlers
        application.add_handler(CommandHandler("start", start_command))
        application.add_handler(search_handler)
        application.add_handler(create_bot_handler) # Adicionado novo handler
        # application.add_handler(CallbackQueryHandler(check_membership_callback, pattern="^check_membership$")) # REMOVIDO
        application.add_handler(CallbackQueryHandler(profile_callback, pattern="^profile$"))
        application.add_handler(CallbackQueryHandler(statistics_callback, pattern="^statistics$"))
        application.add_handler(CallbackQueryHandler(help_callback, pattern="^help$"))
        application.add_handler(CallbackQueryHandler(about_callback, pattern="^about$"))
        application.add_handler(CallbackQueryHandler(back_to_main_callback, pattern="^back_to_main$"))
        application.add_handler(CallbackQueryHandler(show_plans_callback, pattern="^buy_credits$"))
        application.add_handler(CallbackQueryHandler(handle_purchase_callback, pattern="^purchase_"))
        
        # Admin commands
        application.add_handler(CommandHandler("add", add_user_command))
        application.add_handler(CommandHandler("remove", remove_user_command))
        application.add_handler(CommandHandler("authusers", auth_users_command))
        application.add_handler(CommandHandler("credit", credit_command))
        application.add_handler(CommandHandler("debit", debit_command))
        application.add_handler(CommandHandler("chkcredit", check_credit_command))
        application.add_handler(CommandHandler("chkrefer", check_refer_command))
        application.add_handler(CommandHandler("reset", reset_command))
        application.add_handler(CommandHandler("log", log_command))
        application.add_handler(CommandHandler("creditlog", creditlog_command))
        application.add_handler(CommandHandler("referlog", referlog_command))
        application.add_handler(CommandHandler("apihitlog", apihitlog_command))
        application.add_handler(CommandHandler("broadcast", broadcast_command))
        application.add_handler(CommandHandler("ban", ban_command))
        application.add_handler(CommandHandler("unban", unban_command))
        application.add_handler(CommandHandler("bannedlist", banned_list_command))

        # Multi-Bot Admin Handlers
        application.add_handler(CommandHandler("newbottoken", new_bot_token_command)) # Modificado
        application.add_handler(CommandHandler("botslist", bots_list_command))
        application.add_handler(CommandHandler("removebottoken", remove_bot_token_command)) # Novo comando
        application.add_handler(CallbackQueryHandler(bot_manager_callback, pattern="^bot_manager$"))
        application.add_handler(CallbackQueryHandler(view_all_bots_callback, pattern="^view_all_bots$"))
        application.add_handler(CallbackQueryHandler(add_new_bot_callback, pattern="^add_new_bot$")) # Modificado

        application.add_error_handler(error_handler)
        
        BOT_APPLICATIONS[token] = application
        
        bot_info = await application.bot.get_me()
        logger.info(f"🤖 Bot Initializing: @{bot_info.username} (Token: ...{token[-10:]})")

        # --- FIXED PTB STARTUP SEQUENCE (MODIFIED FOR PENDING UPDATES) ---
        await application.initialize()
        # Changed drop_pending_updates=True to drop_pending_updates=False 
        # to process commands received while the bot was offline.
        await application.updater.start_polling(drop_pending_updates=False, allowed_updates=Update.ALL_TYPES)
        await application.start()
        
        logger.info(f"✅ Bot Started: @{bot_info.username} (Token: ...{token[-10:]})")

    except Exception as e:
        logger.error(f"❌ Failed to start bot with token ...{token[-10:]}: {e}")
        if token in BOT_APPLICATIONS:
            del BOT_APPLICATIONS[token]


async def main_async():
    """Load configurations and start all bots concurrently."""
    setup_database()
    
    # Setup log files
    for log_file in [LOG_FILE, CREDIT_LOG_FILE, REFER_LOG_FILE, API_HIT_LOG_FILE]:
        if not os.path.exists(log_file):
            with open(log_file, 'w', encoding='utf-8') as f:
                f.write(f"# {log_file} created on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    
    global BOT_CONFIGS
    BOT_CONFIGS = load_bot_configurations()
    
    if not BOT_CONFIGS:
        print("❌ No bot configurations found in DB. Please ensure the initial bot is configured.")
        return

    tasks = []
    for token, config in BOT_CONFIGS.items():
        tasks.append(start_single_bot(token, config))
    
    print(f"🤖 Starting {len(tasks)} bot instances...")
    
    await asyncio.gather(*tasks)
    
    # Keep the main process running to maintain the bots
    while True:
        await asyncio.sleep(3600)

def main():
    """Start the asynchronous multi-bot manager."""
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        print("\nStopping bots...")
        for app in BOT_APPLICATIONS.values():
            try:
                app.stop()
            except:
                pass
        print("Bots stopped.")

if __name__ == "__main__":
    main()
