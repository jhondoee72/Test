# -*- coding: utf-8 -*-
"""
Shelby Games Telegram Bot (بازنویسی کامل و رفع اشکال)
توضیحات:
- این فایل نسخهٔ کامل و بدون محدودسازی از ربات است.
- توکن ربات را مستقیم داخل فایل قرار ندهید؛ از متغیر محیطی یا فایل .env استفاده کنید.
- قبل از اجرا: پکیج های زیر را نصب کنید:
    pip install python-telegram-bot==20.4 jdatetime hijri-converter
- توجه: در برخی محیط‌ها نام پکیج‌ها یا نسخه‌ها ممکن است متفاوت باشد.
"""

from functools import wraps
import telegram
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove,
    ChatPermissions
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackContext,
    CallbackQueryHandler,
    ConversationHandler,
    filters
)
from telegram.error import BadRequest, Forbidden
import json
import os
import random
import re
import datetime
from datetime import timedelta, date
import asyncio
import sqlite3
import threading
import logging
import uuid
import math
import sys

# Optional libs (safely imported)
try:
    import jdatetime
except Exception:
    jdatetime = None

try:
    from hijri_converter import Gregorian
except Exception:
    Gregorian = None

# --- Logging Configuration ---
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# --------------------- Settings ---------------------
# IMPORTANT: do NOT hardcode your bot token in source code in public repos.
# Set the environment variable BOT_TOKEN before running the bot.
BOT_TOKEN = os.environ.get('BOT_TOKEN') or 'PUT_YOUR_TOKEN_HERE'
if BOT_TOKEN == 'PUT_YOUR_TOKEN_HERE':
    logger.warning("BOT_TOKEN is left as placeholder. Set environment variable BOT_TOKEN before running.")

MANDATORY_CHANNEL_USERNAME = 'shelbygames'
# numeric owner id
OWNER_ID = 7320056416
ADMIN_USERNAMES_FOR_PANEL = "@ondbest"
REPORT_CHAT_ID = -1002967079742
SUPPORT_GROUP_LINK = "https://t.me/+zZkLyal1gIUxMGZk"

DB_FILE = 'shelby_bot.db'
ADMIN_FILE = 'admins.json'

# --- Feature Settings ---
INITIAL_BALANCE = 500
REFERRAL_BONUS = 50
GROUP_PROFIT_RATE = 0.0
PRIVATE_PROFIT_RATE = 0.0
COMMON_BET_AMOUNTS = [100, 500, 1000, 5000]
MIN_TRANSFER_AMOUNT = 35
MAX_TRANSFER_AMOUNT = 100000
DEPOSIT_BONUS_RATE = 0.05
DAILY_BONUS_BASE = 100
DAILY_BONUS_COOLDOWN_HOURS = 24
LEVEL_UP_BONUS = 800
DAILY_TRANSFER_LIMIT_FOR_USERS = 5

# --- Global Variables ---
active_games = {}
games_lock = threading.Lock()
user_membership_cache = {}
user_group_admin_cache = {}

# Conversation states
(SELECT_GROUP_FUN, GET_TRIGGER, GET_REPLY,
 ASK_BUTTON, GET_BUTTON_LABEL, GET_BUTTON_ALERT) = range(6)

(SELECT_GROUP_LIST, LIST_FUNS,
 GET_FUN_TO_DELETE, CONFIRM_DELETE_ALL) = range(6, 10)

(WAITING_FOR_BAN_ID, WAITING_FOR_UNBAN_ID, WAITING_FOR_GROUP_SELECTION) = range(10, 13)

# --- Helpers ---
def escape_markdown_v2(text: str) -> str:
    """Escapes text for MarkdownV2."""
    if text is None:
        return ''
    if not isinstance(text, str):
        text = str(text)
    escape_chars = r'_*[]()~`>#+-=|{}.!'
    return re.sub(f'([{re.escape(escape_chars)}])', r'\\\1', text)


# --------------------- Admin Management ---------------------
def load_admins():
    initial_admins = [OWNER_ID]
    try:
        if os.path.exists(ADMIN_FILE):
            with open(ADMIN_FILE, 'r', encoding='utf-8') as f:
                admins = json.load(f)
                
                # ✅ اصلاح برای رفع خطای AttributeError: 'dict' object has no attribute 'append'
                if not isinstance(admins, list):
                    admins = []
                    
                if OWNER_ID not in admins:
                    admins.append(OWNER_ID)
                return list(set(admins))
        else:
            save_admins(initial_admins)
            return initial_admins
    except (FileNotFoundError, json.JSONDecodeError):
        save_admins(initial_admins)
        return initial_admins

def save_admins(admins_list):
    global ADMINS
    ADMINS = list(set(admins_list))
    with open(ADMIN_FILE, 'w', encoding='utf-8') as f:
        json.dump(ADMINS, f, indent=4, ensure_ascii=False)

ADMINS = load_admins()

# --------------------- Database ---------------------
def get_db_connection():
    conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, first_name TEXT, username TEXT, balance REAL DEFAULT 0, phone_number TEXT, last_daily_bonus TEXT, level INTEGER DEFAULT 0, bio TEXT)')
    cursor.execute('CREATE TABLE IF NOT EXISTS game_stats (user_id INTEGER PRIMARY KEY, games_played_weekly INTEGER DEFAULT 0, games_played_monthly INTEGER DEFAULT 0, games_played_total INTEGER DEFAULT 0, last_weekly_reset TEXT, last_monthly_reset TEXT, wins INTEGER DEFAULT 0, losses INTEGER DEFAULT 0, draws INTEGER DEFAULT 0, FOREIGN KEY (user_id) REFERENCES users (user_id))')
    cursor.execute('CREATE TABLE IF NOT EXISTS leaders (user_id INTEGER PRIMARY KEY)')
    cursor.execute('CREATE TABLE IF NOT EXISTS banned_users (user_id INTEGER PRIMARY KEY, ban_date TEXT)')
    cursor.execute('CREATE TABLE IF NOT EXISTS managed_groups (chat_id INTEGER PRIMARY KEY, title TEXT, is_active INTEGER DEFAULT 1)')
    cursor.execute('CREATE TABLE IF NOT EXISTS daily_limits (user_id INTEGER, action_date TEXT, count INTEGER DEFAULT 0, PRIMARY KEY (user_id, action_date))')
    cursor.execute('CREATE TABLE IF NOT EXISTS user_nicknames (user_id INTEGER, chat_id INTEGER, nickname TEXT, PRIMARY KEY (user_id, chat_id))')
    cursor.execute('CREATE TABLE IF NOT EXISTS group_funs (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, trigger_text TEXT NOT NULL, reply_text TEXT NOT NULL, button_label TEXT, button_alert TEXT, creator_id INTEGER NOT NULL, UNIQUE(chat_id, trigger_text))')
    cursor.execute('CREATE TABLE IF NOT EXISTS gift_codes (code TEXT PRIMARY KEY, reward_amount REAL NOT NULL, total_uses INTEGER NOT NULL, uses_left INTEGER NOT NULL, creator_id INTEGER NOT NULL, creation_date TEXT NOT NULL)')
    cursor.execute('CREATE TABLE IF NOT EXISTS used_gift_codes (user_id INTEGER NOT NULL, code TEXT NOT NULL, used_date TEXT NOT NULL, PRIMARY KEY (user_id, code))')
    cursor.execute('CREATE TABLE IF NOT EXISTS quests (quest_id INTEGER PRIMARY KEY AUTOINCREMENT, quest_type TEXT NOT NULL, title TEXT NOT NULL, target TEXT, reward REAL NOT NULL, is_active INTEGER DEFAULT 1)')
    cursor.execute('CREATE TABLE IF NOT EXISTS completed_quests (user_id INTEGER NOT NULL, quest_id INTEGER NOT NULL, completion_date TEXT NOT NULL, PRIMARY KEY (user_id, quest_id))')
    cursor.execute('CREATE TABLE IF NOT EXISTS transactions (transaction_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, type TEXT NOT NULL, amount REAL NOT NULL, description TEXT, timestamp TEXT NOT NULL)')
    cursor.execute("INSERT OR IGNORE INTO leaders (user_id) VALUES (?)", (OWNER_ID,))
    conn.commit()
    conn.close()

# --------------------- User/Account Utilities ---------------------
def get_user_data(user_id):
    conn = get_db_connection()
    row = conn.cursor().execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return dict(row) if row else None

async def check_and_update_level(user_id: int, context: CallbackContext):
    if is_leader(user_id):
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET level = 100 WHERE user_id = ? AND level != 100", (user_id,))
        if cursor.rowcount > 0:
            logger.info(f"User {user_id} promoted to Leader. Level set to 100.")
        conn.commit()
        conn.close()
        return
        
User_data = get_user_data(user_id)
stats = get_game_stats(user_id)
if not user_data or not stats:

        return

Current_level = user_data.get('level', 0)
wins = stats.get('wins', 0)
balance = user_data.get('balance', 0)
new_level = 0

if wins >= 480 and balance >= 1200000:
    new_level = 30
elif wins >= 450 and balance >= 1080000:
    new_level = 29
elif wins >= 425 and balance >= 970000:
    new_level = 28
elif wins >= 400 and balance >= 870000:
    new_level = 27
elif wins >= 375 and balance >= 780000:
    new_level = 26
elif wins >= 350 and balance >= 700000:
    new_level = 25
elif wins >= 330 and balance >= 625000:
    new_level = 24
elif wins >= 310 and balance >= 555000:
    new_level = 23
elif wins >= 290 and balance >= 490000:
    new_level = 22
elif wins >= 270 and balance >= 430000:
    new_level = 21
elif wins >= 250 and balance >= 375000:
    new_level = 20
elif wins >= 235 and balance >= 325000:
    new_level = 19
elif wins >= 220 and balance >= 280000:
    new_level = 18
elif wins >= 205 and balance >= 240000:
    new_level = 17
elif wins >= 190 and balance >= 205000:
    new_level = 16
elif wins >= 175 and balance >= 175000:
    new_level = 15
elif wins >= 160 and balance >= 150000:
    new_level = 14
elif wins >= 145 and balance >= 128000:
    new_level = 13
elif wins >= 130 and balance >= 108000:
    new_level = 12
elif wins >= 115 and balance >= 90000:
    new_level = 11
elif wins >= 100 and balance >= 75000:
    new_level = 10
elif wins >= 90 and balance >= 63000:
    new_level = 9
elif wins >= 80 and balance >= 52000:
    new_level = 8
elif wins >= 70 and balance >= 42000:
    new_level = 7
elif wins >= 60 and balance >= 33000:
    new_level = 6
elif wins >= 50 and balance >= 25000:
    new_level = 5
elif wins >= 40 and balance >= 18000:
    new_level = 4
elif wins >= 30 and balance >= 12000:
    new_level = 3
elif wins >= 20 and balance >= 7000:
    new_level = 2
elif wins >= 10 and balance >= 3000:
    new_level = 1


    if new_level != current_level:
        conn = get_db_connection()
        conn.cursor().execute("UPDATE users SET level = ? WHERE user_id = ?", (new_level, user_id))
        conn.commit()
        conn.close()
        logger.info(f"User {user_id} level changed from {current_level} to {new_level}.")
        if new_level > current_level:
            conn = get_db_connection()
            conn.cursor().execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (LEVEL_UP_BONUS, user_id))
            conn.commit()
            conn.close()
            try:
                await context.bot.send_message(
                    chat_id=user_id,
                    text=f"🎉 تبریک! شما به سطح **{new_level}** ارتقا پیدا کردید و **{LEVEL_UP_BONUS:,.0f}** سکه جایزه گرفتید!",
                    parse_mode='Markdown'
                )
            except (Forbidden, BadRequest):
                logger.warning(f"Could not send level-up PM to {user_id}")

def get_game_stats(user_id):
    conn = get_db_connection()
    stats = conn.cursor().execute("SELECT wins, losses, draws FROM game_stats WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return dict(stats) if stats else {'wins': 0, 'losses': 0, 'draws': 0}

async def log_game_result(user_id: int, result: str, context: CallbackContext):
    field_map = {'win': 'wins', 'loss': 'losses', 'draw': 'draws'}
    field = field_map.get(result)
    if not field:
        return
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT OR IGNORE INTO game_stats (user_id) VALUES (?)", (user_id,))
    cursor.execute(f"UPDATE game_stats SET {field} = {field} + 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    await check_and_update_level(user_id, context)

def is_banned(user_id: int) -> bool:
    conn = get_db_connection()
    result = conn.cursor().execute("SELECT 1 FROM banned_users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return result is not None

def check_banned_user(func):
    @wraps(func)
    async def wrapped(update: Update, context: CallbackContext, *args, **kwargs):
        if update.effective_user and is_banned(update.effective_user.id):
            text = "⛔️ حساب کاربری شما مسدود شده و اجازه‌ی استفاده از ربات را ندارید."
            if update.message:
                await update.message.reply_text(text)
            elif update.callback_query:
                await update.callback_query.answer(text, show_alert=True)
            context.user_data.clear()
            try:
                return ConversationHandler.END
            except Exception:
                return
        return await func(update, context, *args, **kwargs)
    return wrapped

def is_group_active(chat_id: int) -> bool:
    conn = get_db_connection()
    result = conn.cursor().execute("SELECT is_active FROM managed_groups WHERE chat_id = ?", (chat_id,)).fetchone()
    conn.close()
    return bool(result['is_active']) if result else True

def check_active_group(func):
    @wraps(func)
    async def wrapped(update: Update, context: CallbackContext, *args, **kwargs):
        chat = update.effective_chat
        if chat and chat.type in [telegram.constants.ChatType.GROUP, telegram.constants.ChatType.SUPERGROUP]:
            conn = get_db_connection()
            conn.cursor().execute("INSERT OR IGNORE INTO managed_groups (chat_id, title) VALUES (?, ?)", (chat.id, chat.title or ""))
            conn.commit()
            conn.close()
            if not is_group_active(chat.id):
                if update.message:
                    await update.message.reply_text("🤖 متاسفانه ربات در این گروه توسط ادمین غیرفعال شده است.")
                return
        return await func(update, context, *args, **kwargs)
    return wrapped

async def is_group_admin(user_id: int, chat_id: int, context: CallbackContext, force_check=False) -> bool:
    cache_key = f"{user_id}_{chat_id}"
    if not force_check and cache_key in user_group_admin_cache:
        return user_group_admin_cache[cache_key]
    if is_leader(user_id):
        user_group_admin_cache[cache_key] = True
        return True
    try:
        member = await context.bot.get_chat_member(chat_id, user_id)
        is_admin_flag = member.status in [telegram.constants.ChatMemberStatus.ADMINISTRATOR, telegram.constants.ChatMemberStatus.CREATOR]
        user_group_admin_cache[cache_key] = is_admin_flag
        return is_admin_flag
    except Exception:
        user_group_admin_cache[cache_key] = False
        return False

# Transaction logger
def log_transaction(user_id: int, tx_type: str, amount: float, description: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    timestamp = datetime.datetime.now().isoformat()
    cursor.execute(
        "INSERT INTO transactions (user_id, type, amount, description, timestamp) VALUES (?, ?, ?, ?, ?)",
        (user_id, tx_type, amount, description, timestamp)
    )
    conn.commit()
    conn.close()

def add_or_update_user(user_id, first_name, username, bio=None):
    conn = get_db_connection()
    cursor = conn.cursor()
    user = get_user_data(user_id)
    if user:
        cursor.execute("UPDATE users SET first_name = ?, username = ?, bio = ? WHERE user_id = ?", (first_name, username, bio, user_id))
    else:
        cursor.execute("INSERT INTO users (user_id, first_name, username, balance, level, bio) VALUES (?, ?, ?, ?, 0, ?)", (user_id, first_name, username, INITIAL_BALANCE, bio))
        cursor.execute("INSERT OR IGNORE INTO game_stats (user_id, last_weekly_reset, last_monthly_reset) VALUES (?, ?, ?)", (user_id, date.today().isoformat(), date.today().isoformat()))
        log_transaction(user_id, 'initial_bonus', INITIAL_BALANCE, 'Welcome bonus')
    conn.commit()
    conn.close()

async def update_user_balance(user_id, amount_change, context: CallbackContext = None, check_level=True):
    conn = get_db_connection()
    cursor = conn.cursor()
    # ensure user exists
    cursor.execute("INSERT OR IGNORE INTO users (user_id, first_name, username, balance, level) VALUES (?, ?, ?, ?, ?)", (user_id, "", "", 0, 0))
    cursor.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount_change, user_id))
    conn.commit()
    conn.close()
    if check_level and context:
        await check_and_update_level(user_id, context)

def get_user_balance(user_id):
    data = get_user_data(user_id)
    return data['balance'] if data else 0

def get_all_users_data(page=1, per_page=10):
    conn = get_db_connection()
    cursor = conn.cursor()
    offset = (page - 1) * per_page
    cursor.execute("SELECT * FROM users ORDER BY user_id LIMIT ? OFFSET ?", (per_page, offset))
    users = [dict(row) for row in cursor.fetchall()]
    cursor.execute("SELECT COUNT(user_id) FROM users")
    total_users = cursor.fetchone()[0]
    conn.close()
    return users, total_users

def update_user_field(user_id, field, value):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(f"UPDATE users SET {field} = ? WHERE user_id = ?", (value, user_id))
    conn.commit()
    conn.close()

def log_game_played(user_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    today = date.today()
    cursor.execute("SELECT * FROM game_stats WHERE user_id = ?", (user_id,))
    stats = cursor.fetchone()
    if not stats:
        cursor.execute("INSERT INTO game_stats (user_id, last_weekly_reset, last_monthly_reset) VALUES (?, ?, ?)", (user_id, today.isoformat(), today.isoformat()))
        conn.commit()
        cursor.execute("SELECT * FROM game_stats WHERE user_id = ?", (user_id,))
        stats = cursor.fetchone()

    stats = dict(stats)
    # safe parsing
    try:
        last_weekly_reset = date.fromisoformat(stats.get('last_weekly_reset', today.isoformat()))
    except Exception:
        last_weekly_reset = today
    try:
        last_monthly_reset = date.fromisoformat(stats.get('last_monthly_reset', today.isoformat()))
    except Exception:
        last_monthly_reset = today

    if (today - last_weekly_reset).days >= 7:
        cursor.execute("UPDATE game_stats SET games_played_weekly = 1, last_weekly_reset = ? WHERE user_id = ?", (today.isoformat(), user_id))
    else:
        cursor.execute("UPDATE game_stats SET games_played_weekly = games_played_weekly + 1 WHERE user_id = ?", (user_id,))
    if today.month != last_monthly_reset.month or today.year != last_monthly_reset.year:
        cursor.execute("UPDATE game_stats SET games_played_monthly = 1, last_monthly_reset = ? WHERE user_id = ?", (today.isoformat(), user_id))
    else:
        cursor.execute("UPDATE game_stats SET games_played_monthly = games_played_monthly + 1 WHERE user_id = ?", (user_id,))
    cursor.execute("UPDATE game_stats SET games_played_total = games_played_total + 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def get_leaderboard(category, period):
    conn = get_db_connection()
    cursor = conn.cursor()
    if category == 'coins':
        query = "SELECT u.first_name, u.balance FROM users u WHERE u.user_id != ? ORDER BY u.balance DESC LIMIT 10"
        cursor.execute(query, (OWNER_ID,))
    else:
        period_map = {'weekly': 'games_played_weekly', 'monthly': 'games_played_monthly', 'total': 'games_played_total'}
        column = period_map.get(period, 'games_played_total')
        query = f"SELECT u.first_name, gs.{column} FROM game_stats gs JOIN users u ON u.user_id = gs.user_id WHERE u.user_id != ? AND gs.{column} > 0 ORDER BY gs.{column} DESC LIMIT 10"
        cursor.execute(query, (OWNER_ID,))
    leaders = cursor.fetchall()
    conn.close()
    return leaders

def get_user_transactions(user_id, page=1, per_page=8):
    conn = get_db_connection()
    cursor = conn.cursor()
    offset = (page - 1) * per_page
    cursor.execute(
        "SELECT * FROM transactions WHERE user_id = ? ORDER BY timestamp DESC LIMIT ? OFFSET ?",
        (user_id, per_page, offset)
    )
    transactions = [dict(row) for row in cursor.fetchall()]
    cursor.execute("SELECT COUNT(transaction_id) FROM transactions WHERE user_id = ?", (user_id,))
    total = cursor.fetchone()[0]
    conn.close()
    return transactions, total

# --------------------- Membership ---------------------
async def is_user_member(user_id: int, context: CallbackContext, channel: str = None, force_check: bool = False) -> bool:
    target_channel = channel or f'@{MANDATORY_CHANNEL_USERNAME}'
    cache_key = f"{user_id}_{target_channel}"
    # cache 60s
    if not force_check and cache_key in user_membership_cache and (datetime.datetime.now() - user_membership_cache[cache_key]['time']).total_seconds() < 60:
        return user_membership_cache[cache_key]['status']
    try:
        chat_member = await context.bot.get_chat_member(target_channel, user_id)
        is_member = chat_member.status in ['member', 'administrator', 'creator']
        user_membership_cache[cache_key] = {'status': is_member, 'time': datetime.datetime.now()}
        return is_member
    except Exception as e:
        logger.warning(f"Could not check membership for {user_id} in {target_channel}: {e}")
        return False

# --------------------- Reporting & Notifications ---------------------
async def notify_and_report(context: CallbackContext, user_id: int, reason: str, amount: float = 0, new_balance: float = None):
    user_data = get_user_data(user_id)
    if not user_data:
        return
    username = f"@{user_data['username']}" if user_data.get('username') else f"`{user_id}`"
    if new_balance is None:
        new_balance = get_user_balance(user_id)
    report_text = f"**گزارش تراکنش** 💸\n\n👤 **کاربر:** {username}\n💬 **دلیل:** {reason}\n"
    if amount != 0:
        sign = "➕" if amount > 0 else "➖"
        report_text += f"💰 **مبلغ:** `{sign}{abs(amount):,.0f}` سکه\n"
    report_text += f"🏦 **موجودی جدید:** `{new_balance:,.0f}` سکه"
    try:
        await send_report(context, report_text)
    except Exception as e:
        logger.warning(f"Failed to send report: {e}")
    try:
        user_notification_text = f"🔔 **اطلاعیه تراکنش**\n\n💬 **دلیل:** {reason}\n"
        if amount != 0:
            sign = "➕" if amount > 0 else "➖"
            user_notification_text += f"💰 **مبلغ:** `{sign}{abs(amount):,.0f}` سکه\n"
        user_notification_text += f"🏦 **موجودی جدید شما:** `{new_balance:,.0f}` سکه"
        await context.bot.send_message(chat_id=user_id, text=user_notification_text, parse_mode='Markdown')
    except Exception as e:
        logger.warning(f"Could not send notification to user {user_id}: {e}")

async def send_report(context: CallbackContext, text: str, reply_markup=None, parse_mode='Markdown'):
    try:
        final_parse_mode = 'MarkdownV2' if parse_mode == 'MarkdownV2' else 'Markdown'
        await context.bot.send_message(chat_id=REPORT_CHAT_ID, text=text, parse_mode=final_parse_mode, reply_markup=reply_markup)
    except Exception as e:
        logger.error(f"Failed to send report: {e}")

# --------------------- Menus ---------------------
def get_main_menu_keyboard():
    keyboard = [
        [InlineKeyboardButton("ورود به دنیای بازی 🎮", callback_data='game_menu')],
        [InlineKeyboardButton("حساب کاربری 👤", callback_data='account')],
        [InlineKeyboardButton("🎁 پاداش روزانه", callback_data='daily_bonus'), InlineKeyboardButton("کد هدیه 🎁", callback_data='redeem_gift_start')],
        [InlineKeyboardButton("🏆 لیدربرد", callback_data='leaderboard_main'), InlineKeyboardButton("📜 ماموریت‌ها", callback_data='show_quests')],
        [InlineKeyboardButton("قوانین 📜", callback_data='rules'), InlineKeyboardButton("ℹ️ درباره ما", callback_data='about_us')],
        [InlineKeyboardButton("🤝 پنل همکاری", callback_data='partner_panel')]
    ]
    return InlineKeyboardMarkup(keyboard)

async def show_game_selection_menu(update: Update, context: CallbackContext):
    query = update.callback_query
    keyboard = [
        [InlineKeyboardButton("تاس 🎲", callback_data='select_game_dice')],
        [InlineKeyboardButton("بسکتبال 🏀", callback_data='select_game_basketball')],
        [InlineKeyboardButton("دارت 🎯", callback_data='select_game_dart')],
        [InlineKeyboardButton("بازگشت به منوی اصلی ⬅️", callback_data='back_to_menu')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    text = "یک بازی برای شروع انتخاب کنید:"
    try:
        await query.edit_message_text(text, reply_markup=reply_markup)
    except BadRequest:
        await context.bot.send_message(chat_id=query.from_user.id, text=text, reply_markup=reply_markup)

# --------------------- Core Command Handlers ---------------------
@check_banned_user
@check_active_group
async def start_command(update: Update, context: CallbackContext):
    user = update.effective_user
    chat = update.effective_chat

    # If in group -> prompt to DM
    if chat and chat.type in [telegram.constants.ChatType.GROUP, telegram.constants.ChatType.SUPERGROUP]:
        bot_me = await context.bot.get_me()
        try:
            await update.message.reply_text(
                "🤖 ربات در گروه فعال است!\nبرای استفاده از تمام امکانات، به چت خصوصی من بیایید.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ورود به چت خصوصی", url=f"https://t.me/{bot_me.username}?start=group")]])
            )
        except Exception:
            await update.message.reply_text("🤖 ربات در گروه فعال است! برای استفاده از امکانات به چت خصوصی مراجعه کنید.")
        return

    # Check required channel membership
    if not await is_user_member(user.id, context, force_check=True):
        keyboard = [[InlineKeyboardButton("عضویت در کانال", url=f"https://t.me/{MANDATORY_CHANNEL_USERNAME}")]]
        await update.message.reply_text(
            "برای استفاده از ربات، لطفاً ابتدا در کانال ما عضو شوید و سپس دوباره دستور /start را اجرا کنید.",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    # Add/update user
    try:
        chat_obj = await context.bot.get_chat(user.id)
        bio = getattr(chat_obj, 'bio', None)
    except Exception:
        bio = None
    existing = get_user_data(user.id)
    add_or_update_user(user.id, user.first_name or "", user.username or "", bio)

    if existing is None and context.args:
        # referral handling
        if context.args[0].isdigit():
            referrer_id = int(context.args[0])
            if referrer_id != user.id and get_user_data(referrer_id):
                await update_user_balance(referrer_id, REFERRAL_BONUS, context)
                await update_user_balance(user.id, REFERRAL_BONUS, context)
                log_transaction(referrer_id, 'referral', REFERRAL_BONUS, f"Bonus for inviting {user.id}")
                log_transaction(user.id, 'referral', REFERRAL_BONUS, f"Bonus from referrer {referrer_id}")
                await update.message.reply_text(f"خوش آمدید! شما و دوستتان هر کدام {REFERRAL_BONUS} سکه جایزه گرفتید.")
                await notify_and_report(context, referrer_id, "پاداش دعوت از دوستان", REFERRAL_BONUS)
                await notify_and_report(context, user.id, "پاداش عضویت با لینک دعوت", REFERRAL_BONUS)
            else:
                await update.message.reply_text(f"به ربات خوش آمدید. شما {INITIAL_BALANCE} سکه جایزه گرفتید.")
        else:
            await update.message.reply_text(f"به ربات خوش آمدید. شما {INITIAL_BALANCE} سکه جایزه گرفتید.")
    else:
        await update.message.reply_text("خوش آمدید!")

    await show_main_menu(update, context)

async def show_main_menu(update: Update, context: CallbackContext):
    user = update.effective_user
    user_id = user.id
    balance = get_user_balance(user_id)
    text = f"به بازی Shelby Games خوش آمدید!\n\nموجودی شما: **{balance:,.0f}** سکه 💰"
    reply_markup = get_main_menu_keyboard()
    try:
        if update.callback_query:
            await update.callback_query.edit_message_text(text, reply_markup=reply_markup, parse_mode='Markdown')
        else:
            await update.message.reply_text(text, reply_markup=reply_markup, parse_mode='Markdown')
    except BadRequest as e:
        if "message is not modified" not in str(e):
            logger.warning(f"Error showing main menu: {e}")

# Account menu
async def show_account_menu(update: Update, context: CallbackContext):
    query = update.callback_query
    user = query.from_user
    user_id = user.id
    user_data = get_user_data(user_id) or {}
    balance = user_data.get('balance', 0)
    is_verified = user_data.get('phone_number') is not None
    username = user.username if user.username else "ندارد"
    phone_number = user_data.get('phone_number', 'تایید نشده')
    keyboard = [
        [InlineKeyboardButton("دعوت از دوستان 🎁", callback_data='referral_info')],
        [InlineKeyboardButton("واریز 💸", callback_data='deposit_start'), InlineKeyboardButton("برداشت 💰", callback_data='withdrawal_start')],
        [InlineKeyboardButton("انتقال سکه ➡️", callback_data='transfer_start'), InlineKeyboardButton("تاریخچه 📜", callback_data='history_menu')],
    ]
    if not is_verified:
        keyboard.append([InlineKeyboardButton("احراز هویت (تایید شماره تلفن) 📞", callback_data='request_contact')])
    keyboard.append([InlineKeyboardButton("بازگشت به منو", callback_data='back_to_menu')])
    full_name = (user.first_name or "") + (" " + user.last_name if getattr(user, 'last_name', None) else "")
    text = (f"👤 **حساب کاربری شما**\n\nنام: **{escape_markdown_v2(full_name.strip())}**\nآیدی عددی: `{user_id}`\nنام کاربری: @{escape_markdown_v2(username)}\nشماره تلفن: `{phone_number}`\n\nموجودی فعلی: **{balance:,.0f}** سکه 💰")
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')

# Deposit, withdrawal, history
async def deposit_start(update: Update, context: CallbackContext):
    query = update.callback_query
    context.user_data['user_flow_state'] = 'waiting_for_deposit_amount'
    keyboard = [[InlineKeyboardButton("انصراف", callback_data='account')]]
    text = "لطفاً مبلغی که قصد واریز آن را دارید (به تومان) وارد کنید:"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))

async def withdrawal_start(update: Update, context: CallbackContext):
    query = update.callback_query
    user_id = query.from_user.id
    balance = get_user_balance(user_id)
    context.user_data['user_flow_state'] = 'waiting_for_withdrawal_amount'
    keyboard = [[InlineKeyboardButton("انصراف", callback_data='account')]]
    text = (f"موجودی شما: **{balance:,.0f}** سکه\n\n"
            "لطفاً مبلغی که قصد برداشت آن را دارید (به سکه) وارد کنید:")
    await query.edit_message_text(text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup(keyboard))

async def handle_admin_transaction_confirmation(update: Update, context: CallbackContext):
    # This handles admin approve/reject buttons that contain necessary info
    query = update.callback_query
    await query.answer()
    parts = query.data.split('_')
    # patterns handled depend on what was emitted; we'll parse generically
    try:
        # expected something like: admin_approve_withdrawal_userid_amount_txid
        # or admin_reject_deposit_userid_amount_txid
        action = parts[1]  # approve / reject
        tx_type = parts[2]  # deposit/withdrawal
        user_id = int(parts[3])
        amount = float(parts[4])
    except Exception:
        await query.edit_message_text("داده‌های دکمه نامعتبر است.")
        return
    admin_user = query.from_user
    user_data = get_user_data(user_id)
    if not user_data:
        await query.edit_message_text("کاربر یافت نشد.")
        return
    user_mention = f"[{escape_markdown_v2(user_data['first_name'])}](tg://user?id={user_id})"
    admin_mention = f"[{escape_markdown_v2(admin_user.first_name)}](tg://user?id={admin_user.id})"
    if action == 'approve':
        if 'deposit' in tx_type:
            await update_user_balance(user_id, amount, context)
            log_transaction(user_id, 'deposit', amount, f"Approved by admin {admin_user.id}")
            await notify_and_report(context, user_id, "واریز تایید شده", amount)
            try:
                await context.bot.send_message(user_id, f"✅ درخواست واریز شما به مبلغ **{amount:,.0f}** سکه تایید شد.", parse_mode='Markdown')
            except Exception:
                logger.warning(f"Could not notify user {user_id}")
            await query.edit_message_text(f"✅ درخواست {user_mention} توسط {admin_mention} تایید شد.", parse_mode='MarkdownV2', reply_markup=None)
        else:
            # withdrawal
            if get_user_balance(user_id) < amount:
                await query.edit_message_text(f"❌ رد شد. موجودی کاربر ({get_user_balance(user_id):,.0f}) کمتر از مبلغ برداشت است.", reply_markup=None)
                return
            await update_user_balance(user_id, -amount, context)
            log_transaction(user_id, 'withdrawal', -amount, f"Approved by admin {admin_user.id}")
            await notify_and_report(context, user_id, "برداشت تایید شده", -amount)
            try:
                await context.bot.send_message(user_id, f"✅ درخواست برداشت شما به مبلغ **{amount:,.0f}** سکه تایید شد.", parse_mode='Markdown')
            except Exception:
                logger.warning(f"Could not notify user {user_id}")
            await query.edit_message_text(f"✅ درخواست {user_mention} توسط {admin_mention} تایید شد.", parse_mode='MarkdownV2', reply_markup=None)
    else:
        # reject
        log_transaction(user_id, f'{tx_type}_rejected', 0, f"Rejected by admin {admin_user.id}")
        try:
            await context.bot.send_message(user_id, f"❌ درخواست شما برای {'واریز' if 'deposit' in tx_type else 'برداشت'} مبلغ **{amount:,.0f}** سکه رد شد. لطفاً به پشتیبانی مراجعه کنید.", parse_mode='Markdown')
        except Exception:
            logger.warning(f"Could not notify user {user_id}")
        await query.edit_message_text(f"❌ درخواست {user_mention} توسط {admin_mention} رد شد.", parse_mode='MarkdownV2', reply_markup=None)

async def show_history_menu(update: Update, context: CallbackContext):
    query = update.callback_query
    keyboard = [
        [InlineKeyboardButton("📜 تاریخچه تراکنش‌ها", callback_data='history_transactions_1')],
        [InlineKeyboardButton("بازگشت", callback_data='account')]
    ]
    await query.edit_message_text("کدام تاریخچه را می‌خواهید مشاهده کنید؟", reply_markup=InlineKeyboardMarkup(keyboard))

async def show_paginated_history(update: Update, context: CallbackContext, category: str):
    query = update.callback_query
    user_id = query.from_user.id
    try:
        page = int(query.data.split('_')[-1])
    except Exception:
        page = 1
    ITEMS_PER_PAGE = 8
    if category == 'transaction':
        items, total_items = get_user_transactions(user_id, page=page, per_page=ITEMS_PER_PAGE)
        total_pages = math.ceil(total_items / ITEMS_PER_PAGE) if total_items > 0 else 1
        text = f"📜 **تاریخچه تراکنش‌ها** (صفحه {page}/{total_pages})\n\n"
        if not items:
            text += "هیچ تراکنشی یافت نشد."
        else:
            for tx in items:
                amount = tx['amount']
                sign = "➕" if amount >= 0 else "➖"
                tx_type_map = {'deposit': 'واریز', 'withdrawal': 'برداشت', 'win_vs_bot': 'برد (ربات)', 'loss_vs_bot': 'باخت (ربات)', 'win_pv': 'برد (خصوصی)', 'loss_pv': 'باخت (خصوصی)', 'win': 'برد (گروه)', 'loss': 'باخت (گروه)', 'draw': 'مساوی', 'referral': 'جایزه دعوت', 'daily_bonus': 'پاداش روزانه', 'gift_code': 'کد هدیه', 'quest_reward': 'جایزه ماموریت', 'transfer_sent': 'انتقال', 'transfer_received': 'دریافت', 'admin_change': 'تغییر توسط ادمین', 'initial_bonus': 'جایزه اولیه'}
                tx_type_str = tx_type_map.get(tx['type'], tx['type'])
                try:
                    dt_obj = datetime.datetime.fromisoformat(tx['timestamp'])
                    date_str = dt_obj.strftime('%Y/%m/%d - %H:%M')
                except Exception:
                    date_str = tx['timestamp']
                text += f"`{date_str}` | **{tx_type_str}**\nمقدار: **{sign}{abs(amount):,.0f}** سکه\n--------------------\n"
        callback_prefix = 'history_transactions_'
        back_callback = 'account'
    else:
        await query.answer("تاریخچه مورد نظر یافت نشد.", show_alert=True)
        return
    keyboard_nav = []
    row = []
    if page > 1:
        row.append(InlineKeyboardButton("<< قبلی", callback_data=f'{callback_prefix}{page-1}'))
    if page < total_pages:
        row.append(InlineKeyboardButton("بعدی >>", callback_data=f'{callback_prefix}{page+1}'))
    if row:
        keyboard_nav.append(row)
    keyboard_nav.append([InlineKeyboardButton("بازگشت", callback_data=back_callback)])
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard_nav), parse_mode='Markdown')

# Negative admin command (deduct)
async def negative_command(update: Update, context: CallbackContext):
    admin_user = update.effective_user
    if admin_user.id not in ADMINS:
        await update.message.reply_text("این دستور فقط برای ادمین‌ها قابل استفاده است.")
        return
    if not update.message.reply_to_message:
        return
    target_user = update.message.reply_to_message.from_user
    if admin_user.id == target_user.id:
        await update.message.reply_text("نمی‌توانید از خودتان سکه کم کنید.")
        return
    try:
        amount = int(context.args[0])
        if amount <= 0:
            await update.message.reply_text("مبلغ باید یک عدد مثبت باشد.")
            return
    except (IndexError, ValueError):
        await update.message.reply_text("فرمت دستور اشتباه است. مثال: `/negative 1000`", parse_mode='Markdown')
        return
    if not get_user_data(target_user.id):
        add_or_update_user(target_user.id, target_user.first_name or "", target_user.username or "")
    await update_user_balance(target_user.id, -amount, context)
    new_balance = get_user_balance(target_user.id)
    log_transaction(target_user.id, 'admin_change', -amount, f"Admin @{admin_user.username or admin_user.id} decreased balance")
    await notify_and_report(context, target_user.id, f"کسر سکه توسط ادمین @{admin_user.username or admin_user.id}", -amount, new_balance)
    await update.message.reply_text(f"✅ عملیات موفق!\n\n**{amount:,.0f}** سکه از **{escape_markdown_v2(target_user.first_name)}** کسر شد.", parse_mode='Markdown')

# --------------------- Group & Private Game Logic ---------------------
async def start_group_game(update: Update, context: CallbackContext):
    # supports /1v1 in group chats
    user_id = update.effective_user.id
    if not await is_user_member(user_id, context):
        keyboard = [[InlineKeyboardButton("عضویت در کانال", url=f"https://t.me/{MANDATORY_CHANNEL_USERNAME}")]]
        await update.message.reply_text("برای شروع بازی، لطفاً ابتدا در کانال ما عضو شوید:", reply_markup=InlineKeyboardMarkup(keyboard), reply_to_message_id=update.message.message_id)
        return
    chat_id = update.effective_chat.id
    with games_lock:
        if any(game.get('starter_id') == user_id for game in active_games.values()):
            await update.message.reply_text("شما در حال حاضر یک بازی فعال دارید. از دستور /refreshme برای پاک کردن آن استفاده کنید.", reply_to_message_id=update.message.message_id)
            return
    try:
        if not context.args:
            await update.message.reply_text("لطفا مبلغ شرط را بعد از دستور وارد کنید.\nمثال: `/1v1 1000`", parse_mode='Markdown')
            return
        bet_amount = int(context.args[0])
        if bet_amount <= 0:
            await update.message.reply_text("مبلغ شرط باید یک عدد مثبت باشد.")
            return
    except (ValueError):
        await update.message.reply_text("مبلغ شرط نامعتبر است. لطفا یک عدد وارد کنید.\nمثال: `/1v1 1000`", parse_mode='Markdown')
        return
    if get_user_balance(user_id) < bet_amount:
        await update.message.reply_text(f"موجودی شما برای این شرط کافی نیست.")
        return
    game_id = str(uuid.uuid4())[:8]
    keyboard = [[InlineKeyboardButton("پیوستن به بازی ⚔️", callback_data=f'group_join_{game_id}')], [InlineKeyboardButton("لغو بازی ❌", callback_data=f'group_cancel_{game_id}')]]
    message = await update.message.reply_text(f"**{escape_markdown_v2(update.effective_user.first_name)}** یک بازی جدید با مبلغ **{bet_amount:,.0f}** سکه شروع کرد!\n\nاین بازی تا ۳ دقیقه دیگر منقضی می‌شود.", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')
    with games_lock:
        active_games[game_id] = {'starter_id': user_id, 'starter_name': update.effective_user.first_name, 'bet': bet_amount, 'chat_id': chat_id, 'message_id': message.message_id}
    # schedule auto cancel
    context.job_queue.run_once(auto_cancel_game, 180, data={'game_id': game_id, 'chat_id': chat_id, 'message_id': message.message_id}, name=f"cancel_{game_id}")
    log_game_played(user_id)

async def robottoss_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if not await is_user_member(user_id, context):
        keyboard = [[InlineKeyboardButton("عضویت در کانال", url=f"https://t.me/{MANDATORY_CHANNEL_USERNAME}")]]
        await update.message.reply_text("برای بازی با ربات، لطفاً ابتدا در کانال ما عضو شوید.", reply_markup=InlineKeyboardMarkup(keyboard))
        return
    try:
        if not context.args:
            await update.message.reply_text("لطفا مبلغ شرط را بعد از دستور وارد کنید.\nمثال: `/1vbot 500`", parse_mode='Markdown')
            return
        bet_amount = int(context.args[0])
        if bet_amount <= 0:
            await update.message.reply_text("مبلغ شرط باید یک عدد مثبت باشد.")
            return
    except (ValueError):
        await update.message.reply_text("مبلغ شرط نامعتبر است. لطفا یک عدد وارد کنید.\nمثال: `/1vbot 500`", parse_mode='Markdown')
        return
    if get_user_balance(user_id) < bet_amount:
        await update.message.reply_text(f"موجودی شما ({get_user_balance(user_id):,.0f} سکه) برای این شرط کافی نیست.")
        return
    game_id = str(uuid.uuid4())[:8]
    context.chat_data[f'robot_game_{game_id}_starter'] = user_id
    keyboard = [[InlineKeyboardButton("زوج 🎲", callback_data=f'robottoss_choice_even_{game_id}_{bet_amount}'), InlineKeyboardButton("فرد 🎲", callback_data=f'robottoss_choice_odd_{game_id}_{bet_amount}')]]
    await update.message.reply_text(f"بازی با ربات با مبلغ **{bet_amount:,.0f}** سکه ثبت شد. حالا انتخاب کنید:", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')

# admin panel
async def admin_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if user_id not in ADMINS:
        await update.message.reply_text("شما اجازه دسترسی به این پنل را ندارید.")
        return
    keyboard = [
        [InlineKeyboardButton("👤 مدیریت کاربران", callback_data='admin_users_menu')],
        [InlineKeyboardButton("🎁 مدیریت کد هدیه", callback_data='admin_gift_menu')],
        [InlineKeyboardButton("📜 مدیریت ماموریت‌ها", callback_data='admin_quest_menu')],
        [InlineKeyboardButton("📢 ارسال پیام همگانی", callback_data='admin_broadcast')]
    ]
    if user_id == OWNER_ID:
        keyboard.append([InlineKeyboardButton("🛠️ مدیریت ادمین‌ها", callback_data='admin_manage_admins')])
    reply_markup = InlineKeyboardMarkup(keyboard)
    message_text = "به پنل ادمین خوش آمدید. لطفا گزینه مورد نظر را انتخاب کنید:"
    if update.callback_query:
        await update.callback_query.edit_message_text(message_text, reply_markup=reply_markup)
    else:
        await update.message.reply_text(message_text, reply_markup=reply_markup)

# manage users menu
async def show_manage_users_menu(update: Update, context: CallbackContext):
    query = update.callback_query
    keyboard = [
        [InlineKeyboardButton("➕ افزایش موجودی", callback_data='admin_increase_balance'), InlineKeyboardButton("➖ کاهش موجودی", callback_data='admin_decrease_balance')],
        [InlineKeyboardButton("📜 نمایش لیست کاربران", callback_data='admin_users_list_page_1')],
    ]
    if query.from_user.id == OWNER_ID:
        keyboard.append([InlineKeyboardButton("⚠️ ریست کردن کل سکه‌ها", callback_data='admin_reset_all_balances_confirm1')])
    keyboard.append([InlineKeyboardButton("بازگشت به پنل ادمین", callback_data='admin_main_menu')])
    await query.edit_message_text("بخش مدیریت کاربران:", reply_markup=InlineKeyboardMarkup(keyboard))

# paginated user list
async def show_all_users_paginated(update: Update, context: CallbackContext):
    query = update.callback_query
    try:
        page = int(query.data.split('_')[-1])
    except Exception:
        page = 1
    USERS_PER_PAGE = 8
    users, total_users = get_all_users_data(page=page, per_page=USERS_PER_PAGE)
    total_pages = math.ceil(total_users / USERS_PER_PAGE) if total_users > 0 else 1
    text = f"*لیست کاربران ربات \\(صفحه {page}/{total_pages}\\)*\n\n"
    if not users:
        text += "کاربری یافت نشد."
    else:
        for user in users:
            safe_first_name = escape_markdown_v2(user.get('first_name') or "")
            username = f"@{escape_markdown_v2(user['username'])}" if user.get('username') else "ندارد"
            balance_str = f"{user['balance']:,.0f}"
            text += f"👤 `{user['user_id']}` \\| {safe_first_name}\n   \\- یوزرنیم: {username}\n   \\- موجودی: *{escape_markdown_v2(balance_str)}* سکه\n\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\\-\n"
    keyboard_nav = []
    row = []
    if page > 1:
        row.append(InlineKeyboardButton("<< قبلی", callback_data=f'admin_users_list_page_{page-1}'))
    row.append(InlineKeyboardButton(f"صفحه {page}", callback_data='noop'))
    if page < total_pages:
        row.append(InlineKeyboardButton("بعدی >>", callback_data=f'admin_users_list_page_{page+1}'))
    if row:
        keyboard_nav.append(row)
    keyboard_nav.append([InlineKeyboardButton("بازگشت", callback_data='admin_users_menu')])
    try:
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard_nav), parse_mode='MarkdownV2')
    except BadRequest as e:
        logger.error(f"BadRequest in show_all_users_paginated: {e}")
        await query.edit_message_text("خطایی در نمایش لیست کاربران رخ داد. این خطا معمولاً به دلیل وجود کاراکترهای خاص در نام یکی از کاربران است.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='admin_users_menu')]]))

# reset confirmations
async def confirm_reset_all_balances_1(update: Update, context: CallbackContext):
    query = update.callback_query
    if query.from_user.id != OWNER_ID:
        await query.answer("شما دسترسی ندارید.", show_alert=True); return
    keyboard = [[InlineKeyboardButton("✅ بله، مطمئنم", callback_data='admin_reset_all_balances_confirm2')], [InlineKeyboardButton("❌ خیر، لغو کن", callback_data='admin_users_menu')]]
    text = f"⚠️ **اخطار جدی** ⚠️\n\nآیا از ریست کردن موجودی **تمام کاربران** (به جز شما) به **{INITIAL_BALANCE}** سکه مطمئن هستید؟"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')

async def confirm_reset_all_balances_2(update: Update, context: CallbackContext):
    query = update.callback_query
    if query.from_user.id != OWNER_ID:
        await query.answer("شما دسترسی ندارید.", show_alert=True); return
    keyboard = [[InlineKeyboardButton("‼️ بله، همه را ریست کن", callback_data='admin_reset_all_balances_execute')], [InlineKeyboardButton("❌ منصرف شدم", callback_data='admin_users_menu')]]
    text = "این عمل **غیرقابل بازگشت** است. با این کار تمام موجودی‌های کاربران به مقدار اولیه برمی‌گردد.\n\n**آیا کاملاً مطمئن هستید؟**"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')

async def execute_reset_all_balances(update: Update, context: CallbackContext):
    query = update.callback_query
    if query.from_user.id != OWNER_ID:
        await query.answer("شما دسترسی ندارید.", show_alert=True); return
    await query.edit_message_text("در حال ریست کردن موجودی کاربران...")
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET balance = ? WHERE user_id != ?", (INITIAL_BALANCE, OWNER_ID))
    count = cursor.rowcount
    conn.commit()
    conn.close()
    text = f"✅ عملیات با موفقیت انجام شد. موجودی **{count}** کاربر به **{INITIAL_BALANCE}** ریست شد."
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='admin_users_menu')]]), parse_mode='Markdown')
    await send_report(context, f"🚨 **کل موجودی‌ها ریست شد** 🚨\n\nادمین اصلی ({OWNER_ID}) موجودی {count} کاربر را ریست کرد.")

# manage admins
async def show_manage_admins_menu(update: Update, context: CallbackContext):
    query = update.callback_query
    if query.from_user.id != OWNER_ID:
        await query.answer("شما دسترسی ندارید.", show_alert=True); return
    keyboard = [
        [InlineKeyboardButton("➕ افزودن ادمین", callback_data='admin_add_admin'), InlineKeyboardButton("➖ حذف ادمین", callback_data='admin_remove_admin_list')],
        [InlineKeyboardButton("📜 لیست ادمین‌ها", callback_data='admin_list_admins')],
        [InlineKeyboardButton("بازگشت به پنل اصلی", callback_data='admin_main_menu')]
    ]
    await query.edit_message_text("بخش مدیریت ادمین‌ها:", reply_markup=InlineKeyboardMarkup(keyboard))

async def add_admin_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if user_id != OWNER_ID:
        await update.message.reply_text("این دستور فقط برای مالک اصلی ربات است.")
        return
    try:
        new_admin_id = int(context.args[0])
        if new_admin_id not in ADMINS:
            new_admins = ADMINS + [new_admin_id]
            save_admins(new_admins)
            await update.message.reply_text(f"✅ کاربر `{new_admin_id}` با موفقیت به لیست ادمین‌ها اضافه شد.", parse_mode='Markdown')
        else:
            await update.message.reply_text("این کاربر در حال حاضر ادمین است.")
    except (IndexError, ValueError):
        await update.message.reply_text("فرمت دستور اشتباه است. مثال: `/addadmin 12345678`")

async def remove_admin_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if user_id != OWNER_ID:
        await update.message.reply_text("این دستور فقط برای مالک اصلی ربات است.")
        return
    try:
        admin_to_remove = int(context.args[0])
        if admin_to_remove == OWNER_ID:
            await update.message.reply_text("نمی‌توانید مالک اصلی را از لیست ادمین‌ها حذف کنید.")
            return
        if admin_to_remove in ADMINS:
            new_admins = [admin for admin in ADMINS if admin != admin_to_remove]
            save_admins(new_admins)
            await update.message.reply_text(f"✅ کاربر `{admin_to_remove}` با موفقیت از لیست ادمین‌ها حذف شد.", parse_mode='Markdown')
        else:
            await update.message.reply_text("کاربر مورد نظر در لیست ادمین‌ها وجود ندارد.")
    except (IndexError, ValueError):
        await update.message.reply_text("فرمت دستور اشتباه است. مثال: `/unadmin 12345678`")

# Gifts
async def show_gift_menu(update: Update, context: CallbackContext):
    query = update.callback_query
    keyboard = [
        [InlineKeyboardButton("➕ ساخت کد جدید", callback_data='admin_gift_create')],
        [InlineKeyboardButton("📜 لیست کدها", callback_data='admin_gift_list')],
        [InlineKeyboardButton("🗑️ حذف کد", callback_data='admin_gift_delete')],
        [InlineKeyboardButton("بازگشت", callback_data='admin_main_menu')]
    ]
    await query.edit_message_text("مدیریت کدهای هدیه:", reply_markup=InlineKeyboardMarkup(keyboard))

async def list_gifts_command(update: Update, context: CallbackContext):
    query = update.callback_query
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT code, reward_amount, uses_left, total_uses FROM gift_codes")
    gifts = cursor.fetchall()
    conn.close()
    text = "**📜 لیست کدهای هدیه فعال**\n\n"
    if not gifts:
        text += "هیچ کد فعالی وجود ندارد."
    else:
        for gift in gifts:
            text += f"`{gift['code']}` | **{gift['reward_amount']:,.0f}** سکه | **{gift['uses_left']}/{gift['total_uses']}** مانده\n"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='admin_gift_menu')]]), parse_mode='Markdown')

# Quests
async def show_quest_menu(update: Update, context: CallbackContext):
    query = update.callback_query
    keyboard = [
        [InlineKeyboardButton("➕ ماموریت عضویت", callback_data='admin_quest_add_join')],
        [InlineKeyboardButton("➕ ماموریت دستی", callback_data='admin_quest_add_manual')],
        [InlineKeyboardButton("🗑️ حذف ماموریت", callback_data='admin_quest_delete_list')],
        [InlineKeyboardButton("بازگشت", callback_data='admin_main_menu')]
    ]
    await query.edit_message_text("مدیریت ماموریت‌ها:", reply_markup=InlineKeyboardMarkup(keyboard))

# Admin generic input handler
async def handle_admin_input(update: Update, context: CallbackContext):
    admin_id = update.effective_user.id
    state = context.user_data.get('admin_flow_state')
    if not state or admin_id not in ADMINS:
        return
    text = update.message.text
    # state machine
    if state in ['waiting_for_user_id_increase', 'waiting_for_user_id_decrease']:
        if not text.isdigit():
            await update.message.reply_text("لطفا یک آیدی عددی معتبر وارد کنید.")
            return
        context.user_data['target_user_id'] = int(text)
        context.user_data['admin_flow_state'] = 'waiting_for_amount_increase' if 'increase' in state else 'waiting_for_amount_decrease'
        await update.message.reply_text("لطفا مبلغ مورد نظر را وارد کنید:")
        return
    if state in ['waiting_for_amount_increase', 'waiting_for_amount_decrease']:
        if not text.isdigit() or int(text) <= 0:
            await update.message.reply_text("لطفا یک مبلغ عددی معتبر و مثبت وارد کنید.")
            return
        target_user_id, amount = context.user_data['target_user_id'], int(text)
        action = 'increase' if 'increase' in state else 'decrease'
        amount_change = amount if action == 'increase' else -amount
        if not get_user_data(target_user_id):
            await update.message.reply_text(f"کاربری با آیدی `{target_user_id}` یافت نشد.", parse_mode='Markdown')
            context.user_data.clear(); return
        await update_user_balance(target_user_id, amount_change, context)
        new_balance = get_user_balance(target_user_id)
        log_transaction(target_user_id, 'admin_change', amount_change, f"Admin @{update.effective_user.username} changed balance by {amount_change}")
        await notify_and_report(context, target_user_id, f"{'افزایش' if action == 'increase' else 'کاهش'} موجودی توسط ادمین @{update.effective_user.username}", amount_change, new_balance)
        await update.message.reply_text(f"✅ موجودی کاربر `{target_user_id}` با موفقیت به **{new_balance:,.0f}** تغییر یافت.", parse_mode='Markdown')
        context.user_data.clear()
        return
    if state == 'waiting_for_new_admin_id':
        try:
            new_admin_id = int(text)
            if new_admin_id not in ADMINS:
                ADMINS.append(new_admin_id)
                save_admins(ADMINS)
                await update.message.reply_text(f"✅ کاربر `{new_admin_id}` با موفقیت به لیست ادمین‌ها اضافه شد.", parse_mode='Markdown')
            else:
                await update.message.reply_text("این کاربر در حال حاضر ادمین است.")
        except ValueError:
            await update.message.reply_text("آیدی وارد شده نامعتبر است.")
        context.user_data.pop('admin_flow_state', None)
        return
    if state == 'waiting_for_gift_info':
        # expected: "<amount> <total_uses> <optional code>"
        parts = text.split()
        try:
            amount = int(parts[0])
            total_uses = int(parts[1])
            code = parts[2] if len(parts) > 2 else str(uuid.uuid4()).split('-')[0].upper()
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("INSERT OR REPLACE INTO gift_codes (code, reward_amount, total_uses, uses_left, creator_id, creation_date) VALUES (?, ?, ?, ?, ?, ?)", (code, amount, total_uses, total_uses, admin_id, datetime.datetime.now().isoformat()))
            conn.commit(); conn.close()
            await update.message.reply_text(f"✅ کد هدیه ساخته شد:\n`{code}`\nمبلغ: {amount:,.0f} | تعداد: {total_uses}", parse_mode='Markdown')
        except Exception:
            await update.message.reply_text("ورودی نامعتبر است. لطفاً مبلغ، تعداد و (اختیاری) کد را با فاصله وارد کنید.")
        context.user_data.pop('admin_flow_state', None)
        return
    if state == 'waiting_for_gift_delete':
        code_to_delete = text.strip()
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM gift_codes WHERE code = ?", (code_to_delete,))
        conn.commit()
        if cursor.rowcount > 0:
            await update.message.reply_text(f"کد `{code_to_delete}` با موفقیت حذف شد.", parse_mode='Markdown')
        else:
            await update.message.reply_text("کدی با این مشخصات یافت نشد.")
        conn.close()
        context.user_data.pop('admin_flow_state', None)
        return
    if state == 'waiting_for_join_quest_info':
        try:
            lines = text.splitlines()
            target_channel = lines[0].strip()
            reward = float(lines[1].strip())
            title = lines[2].strip()
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("INSERT INTO quests (quest_type, title, target, reward) VALUES (?, ?, ?, ?)", ('join_channel', title, target_channel, reward))
            conn.commit(); conn.close()
            await update.message.reply_text("✅ ماموریت عضویت با موفقیت ساخته شد.")
        except Exception:
            await update.message.reply_text("ورودی نامعتبر است. لطفاً اطلاعات را در سه خط جداگانه وارد کنید.")
        context.user_data.pop('admin_flow_state', None)
        return
    if state == 'waiting_for_manual_quest_info':
        try:
            lines = text.splitlines()
            reward = float(lines[0].strip())
            title = lines[1].strip()
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("INSERT INTO quests (quest_type, title, reward) VALUES (?, ?, ?)", ('manual_verify', title, reward))
            conn.commit(); conn.close()
            await update.message.reply_text("✅ ماموریت دستی با موفقیت ساخته شد.")
        except Exception:
            await update.message.reply_text("ورودی نامعتبر است. لطفاً اطلاعات را در دو خط جداگانه وارد کنید.")
        context.user_data.pop('admin_flow_state', None)
        return
    if state == 'waiting_for_broadcast_message':
        message_text = update.message.text
        _, total_users = get_all_users_data(page=1, per_page=1)
        all_users_data, _ = get_all_users_data(page=1, per_page=total_users)
        await update.message.reply_text(f"پیام شما برای {total_users} کاربر ارسال خواهد شد... (این فرآیند ممکن است زمان‌بر باشد)")
        sent_count, failed_count = 0, 0
        for user in all_users_data:
            try:
                await context.bot.send_message(chat_id=user['user_id'], text=message_text)
                sent_count += 1
                await asyncio.sleep(0.1)
            except Exception as e:
                failed_count += 1
                logger.warning(f"Could not send broadcast to {user['user_id']}: {e}")
        await update.message.reply_text(f"پیام همگانی با موفقیت به {sent_count} کاربر ارسال شد.\n{failed_count} ارسال ناموفق بود.")
        context.user_data.clear()
        return

# Join group game from inline
async def join_group_game(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    joiner_id = query.from_user.id
    game_id = query.data.split('_')[-1]
    with games_lock:
        if game_id not in active_games:
            await query.answer("این بازی دیگر فعال نیست.", show_alert=True); return
        game_info = active_games[game_id]
        if joiner_id == game_info['starter_id']:
            await query.answer("شما نمی‌توانید به بازی خودتان بپیوندید.", show_alert=True); return
        if get_user_balance(joiner_id) < game_info['bet']:
            await query.answer("موجودی شما برای این بازی کافی نیست.", show_alert=True); return
        if game_info.get('joiner_id'):
            await query.answer("یک نفر دیگر در حال پیوستن به این بازی است.", show_alert=True); return
        active_games[game_id]['joiner_id'] = joiner_id
        active_games[game_id]['joiner_name'] = query.from_user.first_name
    keyboard = [[InlineKeyboardButton("✅ بله، شروع کن", callback_data=f'group_confirm_yes_{game_id}'), InlineKeyboardButton("❌ انصراف", callback_data=f'group_confirm_no_{game_id}')]]
    confirmation_message = await query.message.reply_text(text=f"**{escape_markdown_v2(query.from_user.first_name)}** عزیز،\nآیا برای بازی با **{escape_markdown_v2(game_info['starter_name'])}** سر مبلغ **{game_info['bet']:,.0f}** سکه آماده‌ای؟", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')
    with games_lock:
        if game_id in active_games:
            active_games[game_id]['confirmation_msg_id'] = confirmation_message.message_id

async def start_confirmed_group_game(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    game_id = query.data.split('_')[-1]
    with games_lock:
        if game_id not in active_games or query.from_user.id != active_games[game_id].get('joiner_id'):
            await query.answer("این درخواست برای شما نیست یا بازی منقضی شده.", show_alert=True); return
        game_info = active_games.pop(game_id)
    starter_id = game_info['starter_id']; joiner_id = game_info['joiner_id']; bet = game_info['bet']; chat_id = game_info['chat_id']
    # deduct bets
    await update_user_balance(starter_id, -bet, context)
    await update_user_balance(joiner_id, -bet, context)
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=game_info.get('confirmation_msg_id'))
    except Exception:
        pass
    try:
        await context.bot.edit_message_text(chat_id=chat_id, message_id=game_info['message_id'], text=f"بازی بین **{escape_markdown_v2(game_info['starter_name'])}** و **{escape_markdown_v2(game_info['joiner_name'])}** شروع شد! تاس‌ها انداخته می‌شوند...", parse_mode='Markdown')
    except Exception:
        pass
    p1_dice = await context.bot.send_dice(chat_id=chat_id)
    p2_dice = await context.bot.send_dice(chat_id=chat_id)
    await asyncio.sleep(4)
    starter_value = p1_dice.dice.value
    joiner_value = p2_dice.dice.value
    result_text = f"🎲 نتیجه بازی:\n\n**{escape_markdown_v2(game_info['starter_name'])}**: {starter_value}\n**{escape_markdown_v2(game_info['joiner_name'])}**: {joiner_value}\n\n"
    winnings = bet * 2
    if starter_value > joiner_value:
        await update_user_balance(starter_id, winnings, context)
        result_text += f"🏆 **{escape_markdown_v2(game_info['starter_name'])}** برنده شد و **{winnings:,.0f}** سکه دریافت کرد!"
        await asyncio.gather(log_game_result(starter_id, 'win', context), log_game_result(joiner_id, 'loss', context))
        await notify_and_report(context, starter_id, f"برد در مقابل {game_info['joiner_name']}", bet); await notify_and_report(context, joiner_id, f"باخت در مقابل {game_info['starter_name']}", -bet)
    elif joiner_value > starter_value:
        await update_user_balance(joiner_id, winnings, context)
        result_text += f"🏆 **{escape_markdown_v2(game_info['joiner_name'])}** برنده شد و **{winnings:,.0f}** سکه دریافت کرد!"
        await asyncio.gather(log_game_result(joiner_id, 'win', context), log_game_result(starter_id, 'loss', context))
        await notify_and_report(context, joiner_id, f"برد در مقابل {game_info['starter_name']}", bet); await notify_and_report(context, starter_id, f"باخت در مقابل {game_info['joiner_name']}", -bet)
    else:
        await update_user_balance(starter_id, bet, context)
        await update_user_balance(joiner_id, bet, context)
        result_text += "🤝 نتیجه مساوی شد! سکه‌ها به بازیکنان برگردانده شد."
        await asyncio.gather(log_game_result(starter_id, 'draw', context), log_game_result(joiner_id, 'draw', context))
    await context.bot.send_message(chat_id, result_text, parse_mode='Markdown')

async def decline_group_game(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    game_id = query.data.split('_')[-1]
    with games_lock:
        if game_id in active_games and query.from_user.id == active_games[game_id].get('joiner_id'):
            game_info = active_games[game_id]
            game_info.pop('joiner_id', None); game_info.pop('joiner_name', None)
            try:
                await context.bot.delete_message(chat_id=game_info['chat_id'], message_id=game_info.get('confirmation_msg_id'))
            except Exception:
                pass
            game_info.pop('confirmation_msg_id', None)
        else:
            await query.answer("این درخواست برای شما نیست.", show_alert=True)

async def cancel_group_game(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    game_id = query.data.split('_')[-1]
    user_id = query.from_user.id
    with games_lock:
        if game_id in active_games and user_id == active_games[game_id]['starter_id']:
            active_games.pop(game_id)
            await query.edit_message_text(f"بازی توسط **{escape_markdown_v2(query.from_user.first_name)}** لغو شد.")
        else:
            await query.answer("شما شروع کننده این بازی نیستید.", show_alert=True)

async def refreshme_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    games_to_remove = []
    with games_lock:
        for game_id, game_info in list(active_games.items()):
            if game_info.get('starter_id') == user_id:
                games_to_remove.append(game_id)
        for game_id in games_to_remove:
            del active_games[game_id]
    if games_to_remove:
        await update.message.reply_text(f"✅ تعداد {len(games_to_remove)} بازی فعال شما با موفقیت لغو شد.")
    else:
        await update.message.reply_text("شما هیچ بازی فعالی برای لغو کردن ندارید.")

async def ping_command(update: Update, context: CallbackContext):
    start_time = datetime.datetime.now()
    message = await update.message.reply_text("در حال محاسبه پینگ...")
    end_time = datetime.datetime.now()
    ping_duration = (end_time - start_time).total_seconds() * 1000
    await message.edit_text(f"✅ **حاضرم!**\n⚡️ پینگ: `{ping_duration:.0f}ms`", parse_mode='Markdown')

async def auto_cancel_game(context: CallbackContext):
    job = context.job
    data = job.data or {}
    game_id = data.get('game_id')
    chat_id = data.get('chat_id')
    message_id = data.get('message_id')
    with games_lock:
        if game_id in active_games and not active_games[game_id].get('joiner_id'):
            del active_games[game_id]
            logger.info(f"Game {game_id} expired and was cancelled automatically.")
            try:
                await context.bot.edit_message_text("زمان این بازی به پایان رسید و به صورت خودکار لغو شد. ⌛️", chat_id=chat_id, message_id=message_id)
            except Exception:
                logger.warning("Could not edit expired game message")

# Private vs bot / PV game logic
async def handle_pv_game_logic(update: Update, context: CallbackContext):
    # Supports dice/basketball/dart private games
    # Can be triggered by callback queries or text input
    # We'll accept if update.callback_query or update.message exists
    is_query = isinstance(update, Update) and update.callback_query is not None
    # use context.user_data for game_type and bet_amount
    user = update.effective_user
    user_id = user.id
    bet_amount = context.user_data.get('bet_amount', 0)
    game_type = context.user_data.get('game_type', 'dice')
    if bet_amount <= 0 or get_user_balance(user_id) < bet_amount:
        text_to_send = "موجودی کافی نیست یا مبلغ شرط معتبر نیست."
        if update.callback_query:
            await update.callback_query.edit_message_text(text_to_send, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='back_to_menu')]]))
        else:
            await update.message.reply_text(text_to_send, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='back_to_menu')]]))
        context.user_data.clear(); return
    # deduct bet
    await update_user_balance(user_id, -bet_amount, context)
    # send dice
    emoji_map = {'dice': '🎲', 'basketball': '🏀', 'dart': '🎯'}
    try:
        dice_message = await context.bot.send_dice(chat_id=user_id, emoji=emoji_map.get(game_type, '🎲'))
        await asyncio.sleep(4)
        dice_value = dice_message.dice.value
    except Exception as e:
        logger.error(f"Dice send failed: {e}")
        await update.message.reply_text("خطا در ارسال تاس. لطفا دوباره تلاش کنید.")
        # refund
        await update_user_balance(user_id, bet_amount, context)
        context.user_data.clear()
        return
    # determine win
    is_winner = False
    result_description = ""
    if game_type == 'dice':
        user_choice = context.user_data.get('user_choice')
        is_even = dice_value % 2 == 0
        is_winner = (is_even and user_choice == 'even') or (not is_even and user_choice == 'odd')
        result_description = f"عدد تاس: {dice_value} ({'زوج' if is_even else 'فرد'})"
    elif game_type == 'basketball':
        is_winner = dice_value >= 4
        result_description = f"عدد: {dice_value} - {'داخل سبد' if is_winner else 'خارج'}"
    elif game_type == 'dart':
        user_choice = context.user_data.get('user_choice')
        is_red = dice_value in [2,4,6]
        is_winner = (is_red and user_choice == 'red') or (not is_red and user_choice == 'white')
        result_description = f"تیر روی رنگ {'قرمز 🔴' if is_red else 'سفید ⚪️'} نشست."
    # payout
    winnings = bet_amount * 2
    profit_amount = bet_amount if is_winner else -bet_amount
    if is_winner:
        await update_user_balance(user_id, winnings, context)
    final_balance = get_user_balance(user_id)
    if is_winner:
        result_text = f"شما برنده شدید 🏆\n{emoji_map.get(game_type,'🎲')} نتیجه: **{result_description}**\nموجودی جدید: **{final_balance:,.0f}** سکه"
        log_type = 'win_pv'
    else:
        result_text = f"شما باختید ❌\n{emoji_map.get(game_type,'🎲')} نتیجه: **{result_description}**\nموجودی جدید: **{final_balance:,.0f}** سکه"
        log_type = 'loss_pv'
    log_transaction(user_id, log_type, profit_amount, f"PV {game_type} {'win' if is_winner else 'loss'}")
    game_name_map = {'dice': 'تاس', 'basketball': 'بسکتبال', 'dart': 'دارت'}
    await notify_and_report(context, user_id, f"بازی خصوصی {game_name_map.get(game_type, 'ناشناس')}", profit_amount, final_balance)
    log_game_played(user_id)
    context.user_data.clear()
    # send result
    if update.callback_query:
        try:
            await update.callback_query.edit_message_text(result_text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازی مجدد 🎮", callback_data='game_menu')]]))
        except Exception:
            await context.bot.send_message(user_id, result_text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازی مجدد 🎮", callback_data='game_menu')]]))
    else:
        await update.message.reply_text(result_text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازی مجدد 🎮", callback_data='game_menu')]]))

# gift redeem command (slash)
async def redeem_gift_command(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    if not context.args:
        await update.message.reply_text("لطفا کد هدیه را بعد از دستور وارد کنید. مثال: /gift MYCODE123")
        return
    code = context.args[0].strip()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM used_gift_codes WHERE user_id = ? AND code = ?", (user_id, code))
    if cursor.fetchone():
        await update.message.reply_text("شما قبلاً از این کد هدیه استفاده کرده‌اید."); conn.close(); return
    cursor.execute("SELECT * FROM gift_codes WHERE code = ?", (code,))
    gift_data = cursor.fetchone()
    if not gift_data or gift_data['uses_left'] <= 0:
        await update.message.reply_text("این کد هدیه معتبر نیست یا ظرفیت آن تمام شده است."); conn.close(); return
    reward = gift_data['reward_amount']
    await update_user_balance(user_id, reward, context)
    cursor.execute("UPDATE gift_codes SET uses_left = uses_left - 1 WHERE code = ?", (code,))
    cursor.execute("INSERT INTO used_gift_codes (user_id, code, used_date) VALUES (?, ?, ?)", (user_id, code, datetime.datetime.now().isoformat()))
    conn.commit(); conn.close()
    new_balance = get_user_balance(user_id)
    log_transaction(user_id, 'gift_code', reward, f"Used code: {code}")
    await update.message.reply_text(f"🎁 تبریک! شما **{reward:,.0f}** سکه از کد هدیه دریافت کردید.\nموجودی جدید: **{new_balance:,.0f}** سکه", parse_mode='Markdown')
    await notify_and_report(context, user_id, f"استفاده از کد هدیه {code}", reward, new_balance)

# transfer in group (reply + message "send X")
async def transfer_sh_in_group(update: Update, context: CallbackContext):
    sender = update.effective_user
    if not update.message.reply_to_message:
        return
    receiver = update.message.reply_to_message.from_user
    if sender.id == receiver.id:
        await update.message.reply_text("نمی‌توانید به خودتان سکه منتقل کنید."); return
    try:
        amount = int(update.message.text.split()[1])
    except (IndexError, ValueError):
        await update.message.reply_text("فرمت دستور اشتباه است. مثال: `send 100`", parse_mode='Markdown'); return
    if amount <= 0:
        await update.message.reply_text("مبلغ باید مثبت باشد."); return
    sender_balance = get_user_balance(sender.id)
    if sender_balance < amount:
        await update.message.reply_text(f"موجودی شما کافی نیست. موجودی: {sender_balance:,.0f}", parse_mode='Markdown'); return
    if not get_user_data(receiver.id):
        add_or_update_user(receiver.id, receiver.first_name or "", receiver.username or "")
    await update_user_balance(sender.id, -amount, context)
    await update_user_balance(receiver.id, amount, context)
    log_transaction(sender.id, 'transfer_sent', -amount, f"To {receiver.id}")
    log_transaction(receiver.id, 'transfer_received', amount, f"From {sender.id}")
    await update.message.reply_text(f"✅ انتقال موفق!\n\n**{amount:,.0f}** سکه از **{escape_markdown_v2(sender.first_name)}** به **{escape_markdown_v2(receiver.first_name)}** منتقل شد.", parse_mode='Markdown')
    await notify_and_report(context, sender.id, f"انتقال به {receiver.first_name}", -amount)
    await notify_and_report(context, receiver.id, f"دریافت از {sender.first_name}", amount)

# admin list admins
async def admin_list_admins(update: Update, context: CallbackContext):
    query = update.callback_query
    text = "**📜 لیست ادمین‌های ربات**\n\n"
    for admin_id in ADMINS:
        try:
            chat = await context.bot.get_chat(admin_id)
            user_link = f"[{escape_markdown_v2(chat.first_name or str(admin_id))}](tg://user?id={admin_id})"
            role = "👑 (مالک اصلی)" if admin_id == OWNER_ID else ""
            text += f"👤 {user_link} - `{admin_id}` {role}\n"
        except Exception:
            text += f"⚠️ کاربر ناشناس - `{admin_id}`\n"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='admin_manage_admins')]]), parse_mode='Markdown')

async def admin_remove_admin_list(update: Update, context: CallbackContext):
    query = update.callback_query
    keyboard, text = [], "کدام ادمین را می‌خواهید حذف کنید؟\n(مالک اصلی قابل حذف نیست)"
    for admin_id in ADMINS:
        if admin_id != OWNER_ID:
            try:
                chat = await context.bot.get_chat(admin_id)
                keyboard.append([InlineKeyboardButton(f"❌ {escape_markdown_v2(chat.first_name or str(admin_id))} ({admin_id})", callback_data=f'admin_confirm_remove_{admin_id}')])
            except Exception:
                keyboard.append([InlineKeyboardButton(f"❌ کاربر ناشناس ({admin_id})", callback_data=f'admin_confirm_remove_{admin_id}')])
    if not keyboard:
        text = "ادمین دیگری برای حذف وجود ندارد."
    keyboard.append([InlineKeyboardButton("بازگشت", callback_data='admin_manage_admins')])
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))

async def admin_confirm_remove_admin(update: Update, context: CallbackContext):
    query = update.callback_query
    admin_to_remove = int(query.data.split('_')[-1])
    try:
        name = (await context.bot.get_chat(admin_to_remove)).first_name
    except Exception:
        name = f"کاربر `{admin_to_remove}`"
    text = f"آیا از حذف **{escape_markdown_v2(name)}** از لیست ادمین‌ها مطمئن هستید؟"
    keyboard = [[InlineKeyboardButton("✅ بله، حذف کن", callback_data=f'admin_execute_remove_{admin_to_remove}')], [InlineKeyboardButton("❌ خیر، لغو", callback_data='admin_manage_admins')]]
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')

async def admin_execute_remove_admin(update: Update, context: CallbackContext):
    query = update.callback_query
    admin_to_remove = int(query.data.split('_')[-1])
    if admin_to_remove in ADMINS:
        ADMINS.remove(admin_to_remove); save_admins(ADMINS)
        await query.edit_message_text(f"✅ کاربر `{admin_to_remove}` با موفقیت از لیست ادمین‌ها حذف شد.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='admin_manage_admins')]]), parse_mode='Markdown')
    else:
        await query.edit_message_text("این کاربر دیگر ادمین نیست.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='admin_manage_admins')]]))

# quest delete list
async def admin_quest_delete_list(update: Update, context: CallbackContext):
    query = update.callback_query
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT quest_id, title FROM quests WHERE is_active = 1")
    quests = cursor.fetchall()
    conn.close()
    keyboard, text = [], "کدام ماموریت را می‌خواهید حذف کنید؟"
    if not quests:
        text = "ماموریت فعالی برای حذف وجود ندارد."
    else:
        for quest in quests:
            keyboard.append([InlineKeyboardButton(f"🗑️ {escape_markdown_v2(quest['title'])}", callback_data=f"admin_confirm_delete_quest_{quest['quest_id']}")])
    keyboard.append([InlineKeyboardButton("بازگشت", callback_data='admin_quest_menu')])
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))

async def admin_confirm_delete_quest(update: Update, context: CallbackContext):
    query = update.callback_query
    quest_id = int(query.data.split('_')[-1])
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT title FROM quests WHERE quest_id = ?", (quest_id,))
    quest = cursor.fetchone()
    conn.close()
    if not quest:
        await query.edit_message_text("این ماموریت یافت نشد.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='admin_quest_menu')]])); return
    text = f"آیا از حذف ماموریت **«{escape_markdown_v2(quest['title'])}»** مطمئن هستید؟ این عمل غیرقابل بازگشت است."
    keyboard = [[InlineKeyboardButton("✅ بله، حذف کن", callback_data=f'admin_execute_delete_quest_{quest_id}')], [InlineKeyboardButton("❌ خیر، لغو", callback_data='admin_quest_menu')]]
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')

async def admin_execute_delete_quest(update: Update, context: CallbackContext):
    query = update.callback_query
    quest_id = int(query.data.split('_')[-1])
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM quests WHERE quest_id = ?", (quest_id,))
    cursor.execute("DELETE FROM completed_quests WHERE quest_id = ?", (quest_id,))
    conn.commit(); conn.close()
    await query.edit_message_text("✅ ماموریت با موفقیت حذف شد.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='admin_quest_menu')]]))

# referral info
async def referral_info(update: Update, context: CallbackContext):
    query = update.callback_query
    user_id = query.from_user.id
    bot_username = (await context.bot.get_me()).username
    referral_link = f"https://t.me/{bot_username}?start={user_id}"
    text = (f"🎁 **دعوت از دوستان**\n\n"
            f"با اشتراک‌گذاری لینک زیر، هر دو شما {REFERRAL_BONUS} سکه جایزه خواهید گرفت!\n\n"
            f"`{referral_link}`")
    keyboard = [[InlineKeyboardButton("بازگشت", callback_data='account')]]
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')

# request contact
async def request_phone_number(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    keyboard = [[KeyboardButton("اشتراک‌گذاری شماره تلفن 📞", request_contact=True)]]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True)
    text = "برای استفاده از امکانات ویژه در آینده، لطفاً شماره تلفن خود را به اشتراک بگذارید."
    await context.bot.send_message(query.from_user.id, text, reply_markup=reply_markup)

# handle contact
async def handle_contact(update: Update, context: CallbackContext):
    user_id = update.effective_user.id
    contact = update.message.contact
    if contact and contact.user_id == user_id:
        update_user_field(user_id, 'phone_number', contact.phone_number)
        await update.message.reply_text("شماره تلفن شما با موفقیت ثبت شد! 🎉", reply_markup=ReplyKeyboardRemove())
        await show_main_menu(update, context)
        report_msg = (f"✅ **کاربر احراز هویت کرد**\n\n"
                      f"کاربر: `{user_id}` (@{update.effective_user.username or 'None'})\n"
                      f"شماره: `{contact.phone_number}`")
        await send_report(context, report_msg)
    else:
        await update.message.reply_text("لطفاً از دکمه اشتراک شماره استفاده کنید تا شماره شما تایید شود.")

# daily bonus
async def daily_bonus_handler(update: Update, context: CallbackContext):
    query = update.callback_query
    user_id = query.from_user.id
    user_data = get_user_data(user_id) or {}
    last_bonus_str = user_data.get('last_daily_bonus')
    cooldown = timedelta(hours=DAILY_BONUS_COOLDOWN_HOURS)
    if last_bonus_str:
        try:
            last_bonus_time = datetime.datetime.fromisoformat(last_bonus_str)
            if (datetime.datetime.now() - last_bonus_time) < cooldown:
                remaining_time = cooldown - (datetime.datetime.now() - last_bonus_time)
                hours, remainder = divmod(int(remaining_time.total_seconds()), 3600)
                minutes, _ = divmod(remainder, 60)
                await query.answer(f"شما قبلاً پاداش خود را دریافت کرده‌اید. لطفاً {hours} ساعت و {minutes} دقیقه دیگر تلاش کنید.", show_alert=True)
                return
        except Exception:
            pass
    await query.edit_message_text("در حال انداختن تاس شانس... 🎲")
    try:
        dice_message = await context.bot.send_dice(chat_id=user_id)
        dice_value = dice_message.dice.value
        await asyncio.sleep(4)
    except Exception as e:
        await query.edit_message_text("خطایی در ارسال تاس رخ داد. لطفا دوباره تلاش کنید.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='back_to_menu')]]))
        logger.error(f"Dice sending error: {e}"); return
    bonus_amount = DAILY_BONUS_BASE * dice_value
    await update_user_balance(user_id, bonus_amount, context)
    update_user_field(user_id, 'last_daily_bonus', datetime.datetime.now().isoformat())
    new_balance = get_user_balance(user_id)
    text = f"تبریک! 🎉\nتاس شما عدد **{dice_value}** را نشان داد.\nشما **{bonus_amount:,.0f}** سکه پاداش روزانه دریافت کردید!\n\nموجودی جدید شما: **{new_balance:,.0f}** سکه"
    log_transaction(user_id, 'daily_bonus', bonus_amount, f"Dice value: {dice_value}")
    await notify_and_report(context, user_id, "پاداش روزانه", bonus_amount, new_balance)
    try:
        await context.bot.edit_message_text(chat_id=user_id, message_id=query.message.message_id, text=text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به منو", callback_data='back_to_menu')]]))
    except Exception:
        await context.bot.send_message(user_id, text, parse_mode='Markdown', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به منو", callback_data='back_to_menu')]]))


async def about_us(update: Update, context: CallbackContext):
    query = update.callback_query
    about_text = f"**درباره ما** ℹ️\n\nاین بازی توسط تیم Shelby Games ساخته شده است.\nبا حمایت خود در کانال رسمی، ما را خوشحال کنید.\n\nکانال ما: @{MANDATORY_CHANNEL_USERNAME}"
    await query.edit_message_text(about_text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به منو", callback_data='back_to_menu')]]), parse_mode='Markdown')

async def partner_panel(update: Update, context: CallbackContext):
    query = update.callback_query
    panel_text = (f"**🤝 پنل همکاری**\n\nشما نیز می‌توانید رباتی مشابه با تمام امکانات و تنظیمات شخصی‌سازی شده برای خود داشته باشید.\n\n"
                  f"برای خرید و اطلاع از شرایط، به آیدی زیر پیام دهید:\n👤 **{ADMIN_USERNAMES_FOR_PANEL}**\n\nقیمت در حال حاضر توافقی است.")
    await query.edit_message_text(panel_text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به منو", callback_data='back_to_menu')]]), parse_mode='Markdown')

async def show_leaderboard_main(update: Update, context: CallbackContext):
    query = update.callback_query
    keyboard = [[InlineKeyboardButton("💰 بیشترین سکه", callback_data='leaderboard_coins_total')], [InlineKeyboardButton("🎮 بیشترین بازی", callback_data='leaderboard_games_main')], [InlineKeyboardButton("بازگشت", callback_data='back_to_menu')]]
    await query.edit_message_text("کدام جدول برترین‌ها را می‌خواهید ببینید؟", reply_markup=InlineKeyboardMarkup(keyboard))

async def show_leaderboard_games_menu(update: Update, context: CallbackContext):
    query = update.callback_query
    keyboard = [[InlineKeyboardButton("هفتگی", callback_data='leaderboard_games_weekly')], [InlineKeyboardButton("ماهانه", callback_data='leaderboard_games_monthly')], [InlineKeyboardButton("دائمی", callback_data='leaderboard_games_total')], [InlineKeyboardButton("بازگشت", callback_data='leaderboard_main')]]
    await query.edit_message_text("دوره زمانی جدول بیشترین بازی را انتخاب کنید:", reply_markup=InlineKeyboardMarkup(keyboard))

async def display_leaderboard(update: Update, context: CallbackContext):
    query = update.callback_query
    parts = query.data.split('_')
    # possible patterns: leaderboard_coins_total, leaderboard_games_weekly
    if len(parts) >= 3:
        category = parts[1]
        period = parts[2] if len(parts) > 2 else 'total'
    else:
        await query.answer("درخواست نامعتبر است.", show_alert=True); return
    if category == 'coins':
        leaders = get_leaderboard('coins', 'total')
        title = '💰 بیشترین سکه'
    else:
        # games
        if period in ['weekly','monthly','total']:
            leaders = get_leaderboard('games', period)
        else:
            leaders = get_leaderboard('games', 'total')
        title = {'weekly':'🎮 بیشترین بازی (هفتگی)','monthly':'🎮 بیشترین بازی (ماهانه)','total':'🎮 بیشترین بازی (دائمی)'}[period]
    text = f"**🏆 جدول برترین‌ها - {title}**\n\n"
    if not leaders:
        text += "هنوز رکوردی ثبت نشده است."
    else:
        for i, row_data in enumerate(leaders, 1):
            row = dict(row_data)
            name = row_data['first_name'] or 'کاربر'
            # second column name might be 'balance' or custom
            keys = list(row_data.keys())
            score_key = keys[1]
            score = row_data[score_key]
            emoji = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else f"**{i}.**"
            unit = "بازی" if category == 'games' else "سکه"
            try:
                score_fmt = f"{score:,.0f}"
            except Exception:
                score_fmt = str(score)
            text += f"{emoji} {escape_markdown_v2(name)}:  **{escape_markdown_v2(score_fmt)}** {unit}\n"
    back_callback = 'leaderboard_games_main' if category == 'games' else 'leaderboard_main'
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data=back_callback)]]), parse_mode='Markdown')

# Quests user menu
async def show_quests_menu(update: Update, context: CallbackContext):
    query = update.callback_query
    user_id = query.from_user.id
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT q.* FROM quests q LEFT JOIN completed_quests cq ON q.quest_id = cq.quest_id AND cq.user_id = ? WHERE q.is_active = 1 AND cq.user_id IS NULL", (user_id,))
    available_quests = cursor.fetchall()
    conn.close()
    keyboard = []
    if not available_quests:
        text = "در حال حاضر ماموریت جدیدی برای شما وجود ندارد. 📜"
    else:
        text = "ماموریت‌های زیر برای شما در دسترس است. با انجام هر کدام سکه جایزه بگیرید:👇"
        for quest in available_quests:
            keyboard.append([InlineKeyboardButton(f"{escape_markdown_v2(quest['title'])} (🎁 {quest['reward']:,.0f} سکه)", callback_data=f"quest_do_{quest['quest_id']}")])
    keyboard.append([InlineKeyboardButton("بازگشت به منو", callback_data='back_to_menu')])
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))

async def do_quest(update: Update, context: CallbackContext):
    query = update.callback_query
    quest_id = int(query.data.split('_')[-1])
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM quests WHERE quest_id = ?", (quest_id,))
    quest = cursor.fetchone()
    conn.close()
    if not quest:
        await query.answer("این ماموریت دیگر وجود ندارد.", show_alert=True); return
    quest_type, target = quest['quest_type'], quest['target']
    if quest_type == 'join_channel':
        keyboard = [[InlineKeyboardButton("🔗 عضویت در کانال", url=f"https://t.me/{target.lstrip('@')}")], [InlineKeyboardButton("✅ بررسی عضویت", callback_data=f"quest_verify_{quest_id}")], [InlineKeyboardButton("بازگشت", callback_data='show_quests')]]
        await query.edit_message_text(f"**ماموریت: {escape_markdown_v2(quest['title'])}**\n\nلطفاً ابتدا در کانال **{escape_markdown_v2(target)}** عضو شوید و سپس دکمه بررسی را بزنید.", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')
    elif quest_type == 'manual_verify':
        await query.edit_message_text(f"**ماموریت: {escape_markdown_v2(quest['title'])}**\n\nلطفاً پس از انجام این ماموریت، مدرک خود (مثلاً اسکرین‌شات) را برای ادمین ارسال کنید تا جایزه شما واریز شود.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data='show_quests')]]), parse_mode='Markdown')

async def verify_quest_completion(update: Update, context: CallbackContext):
    query = update.callback_query
    user_id = query.from_user.id
    quest_id = int(query.data.split('_')[-1])
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM quests WHERE quest_id = ?", (quest_id,))
    quest = cursor.fetchone()
    if not quest or quest['quest_type'] != 'join_channel':
        conn.close(); return
    target_channel, reward = quest['target'], quest['reward']
    if await is_user_member(user_id, context, channel=target_channel, force_check=True):
        cursor.execute("INSERT OR IGNORE INTO completed_quests (user_id, quest_id, completion_date) VALUES (?, ?, ?)", (user_id, quest_id, datetime.datetime.now().isoformat()))
        conn.commit()
        await update_user_balance(user_id, reward, context)
        log_transaction(user_id, 'quest_reward', reward, f"Completed: {quest['title']}")
        await notify_and_report(context, user_id, f"انجام ماموریت: {quest['title']}", reward)
        try:
            await query.edit_message_text(f"✅ تایید شد! شما با موفقیت ماموریت را انجام دادید و **{reward:,.0f}** سکه دریافت کردید.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به ماموریت‌ها", callback_data='show_quests')]]), parse_mode='Markdown')
        except Exception:
            pass
    else:
        await query.answer(f"شما هنوز در کانال {target_channel} عضو نشده‌اید!", show_alert=True)
    conn.close()

async def rules_handler(update: Update, context: CallbackContext):
    query = update.callback_query
    rules_text = ("**قوانین بازی Shelby Games** 📜\n\n1. برای استفاده از ربات، عضویت در کانال الزامی است.\n2. هرگونه تلاش برای تقلب یا سوءاستفاده منجر به مسدود شدن حساب خواهد شد.\n3. مسئولیت تمام تراکنش‌ها و بازی‌ها بر عهده کاربر است.\n4. پاداش روزانه هر ۲۴ ساعت یکبار قابل دریافت است.\n5. برای واریز و برداشت، احراز هویت با شماره تلفن الزامی است.")
    await query.edit_message_text(rules_text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به منو", callback_data='back_to_menu')]]), parse_mode='Markdown')

# Gift code flow (inline start)
async def start_redeem_gift_flow(update: Update, context: CallbackContext):
    query = update.callback_query
    context.user_data['user_flow_state'] = 'waiting_for_gift_code'
    keyboard = [[InlineKeyboardButton("انصراف", callback_data='back_to_menu')]]
    await query.edit_message_text("لطفا کد هدیه خود را وارد کنید:", reply_markup=InlineKeyboardMarkup(keyboard))

# --------------------- Callback Query Router ---------------------
async def handle_callback_query(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    data = query.data
    user_id = query.from_user.id

    # membership guard (for main menu actions)
    if not await is_user_member(user_id, context, force_check=True):
        keyboard = [[InlineKeyboardButton("عضویت در کانال", url=f"https://t.me/{MANDATORY_CHANNEL_USERNAME}")]]
        try:
            await query.edit_message_text("برای استفاده از ربات، لطفاً ابتدا در کانال ما عضو شوید و سپس دوباره /start را بزنید:", reply_markup=InlineKeyboardMarkup(keyboard))
        except BadRequest:
            await context.bot.send_message(user_id, "برای استفاده از ربات، لطفاً ابتدا در کانال ما عضو شوید و سپس دوباره /start را بزنید:", reply_markup=InlineKeyboardMarkup(keyboard))
        return

    if data == "noop": return
    # navigation / main
    if data == 'back_to_menu': await show_main_menu(update, context); return
    if data == 'account': await show_account_menu(update, context); return
    if data == 'game_menu': await show_game_selection_menu(update, context); return
    if data == 'referral_info': await referral_info(update, context); return
    if data == 'about_us': await about_us(update, context); return
    if data == 'partner_panel': await partner_panel(update, context); return
    if data == 'daily_bonus': await daily_bonus_handler(update, context); return
    if data == 'rules': await rules_handler(update, context); return
    if data == 'request_contact': await request_phone_number(update, context); return
    if data == 'redeem_gift_start': await start_redeem_gift_flow(update, context); return
    # deposit/withdrawal/history
    if data == 'deposit_start': await deposit_start(update, context); return
    if data == 'withdrawal_start': await withdrawal_start(update, context); return
    if data == 'history_menu': await show_history_menu(update, context); return
    if data.startswith('history_transactions_'): await show_paginated_history(update, context, 'transaction'); return
    # leaderboard
    if data == 'leaderboard_main': await show_leaderboard_main(update, context); return
    if data == 'leaderboard_games_main': await show_leaderboard_games_menu(update, context); return
    if data.startswith('leaderboard_'): await display_leaderboard(update, context); return
    # quests
    if data == 'show_quests': await show_quests_menu(update, context); return
    if data.startswith('quest_do_'): await do_quest(update, context); return
    if data.startswith('quest_verify_'): await verify_quest_completion(update, context); return
    # group game actions
    if data.startswith('group_join_'): await join_group_game(update, context); return
    if data.startswith('group_confirm_yes_'): await start_confirmed_group_game(update, context); return
    if data.startswith('group_confirm_no_'): await decline_group_game(update, context); return
    if data.startswith('group_cancel_'): await cancel_group_game(update, context); return

    # robottoss
    if data.startswith('robottoss_choice_'):
        parts = data.split('_')
        # format: robottoss_choice_even_gameid_amount
        if len(parts) >= 5:
            choice = parts[2]
            game_id = parts[3]
            try:
                bet_amount = int(parts[4])
            except Exception:
                await query.edit_message_text("خطا در مقدار شرط."); return
            chat_id = query.message.chat.id if query.message else query.message.chat_id
            if get_user_balance(user_id) < bet_amount:
                await query.edit_message_text("موجودی شما در این لحظه برای انجام بازی کافی نیست."); return
            await query.edit_message_text(f"انتخاب شما ثبت شد: **{'زوج' if choice == 'even' else 'فرد'}**.\nربات در حال انداختن تاس است...", parse_mode='Markdown')
            await update_user_balance(user_id, -bet_amount, context)
            log_game_played(user_id)
            try:
                dice_message = await context.bot.send_dice(chat_id=chat_id)
                await context.bot.send_message(chat_id, f"تاس ربات در مقابل {escape_markdown_v2(query.from_user.first_name)}", reply_to_message_id=dice_message.message_id)
                await asyncio.sleep(4)
                dice_value = dice_message.dice.value
                is_even = dice_value % 2 == 0
                user_won = (is_even and choice == 'even') or (not is_even and choice == 'odd')
                profit_amount = bet_amount if user_won else -bet_amount
                if user_won:
                    await update_user_balance(user_id, bet_amount * 2, context)
                    result_part = f"شما **{bet_amount * 2:,.0f}** سکه برنده شدید."
                    log_type = 'win_vs_bot'
                else:
                    result_part = f"شما **{bet_amount:,.0f}** سکه باختید."
                    log_type = 'loss_vs_bot'
                log_transaction(user_id, log_type, profit_amount, f"Bet: {bet_amount}")
                new_balance = get_user_balance(user_id)
                result_text = f"نتیجه: **{'برد' if user_won else 'باخت'}**\nعدد ربات: **{dice_value} ({'زوج' if is_even else 'فرد'})**\n{result_part}\nموجودی جدید: **{new_balance:,.0f}**"
                await notify_and_report(context, user_id, f"بازی با ربات", profit_amount, new_balance)
                await context.bot.edit_message_text(text=result_text, chat_id=chat_id, message_id=query.message.message_id, parse_mode='Markdown')
            except Exception as e:
                logger.error(f"FATAL: Could not send dice in 1vbot game for user {user_id} in chat {chat_id}. Error: {e}")
                await update_user_balance(user_id, bet_amount, context) # refund
                await context.bot.send_message(chat_id, "متاسفانه مشکلی در انداختن تاس پیش آمد. سکه شما بازگردانده شد.")
                try:
                    await query.edit_message_text("بازی به دلیل خطای فنی لغو شد.")
                except Exception:
                    pass
        return

    # private game selection
    if data.startswith('select_game_'):
        game_type = data.split('_')[-1]
        context.user_data['game_type'] = game_type
        balance = get_user_balance(user_id)
        keyboard_rows = []
        # common bets <= balance
        buttons = [InlineKeyboardButton(f"{amount:,} سکه", callback_data=f'bet_amount_{amount}') for amount in COMMON_BET_AMOUNTS if amount <= balance]
        if buttons:
            keyboard_rows.append(buttons)
        keyboard_rows.append([InlineKeyboardButton("مبلغ دلخواه ✍️", callback_data='custom_bet_amount')])
        keyboard_rows.append([InlineKeyboardButton("بازگشت", callback_data='game_menu')])
        await query.edit_message_text("مبلغ شرط را انتخاب کنید:", reply_markup=InlineKeyboardMarkup(keyboard_rows))
        return

    if data.startswith('bet_amount_'):
        try:
            bet_amount = int(data.split('_')[2])
        except Exception:
            await query.answer("مقدار نامعتبر است.", show_alert=True); return
        context.user_data['bet_amount'] = bet_amount
        game_type = context.user_data.get('game_type')
        if game_type == 'dice':
            keyboard = [[InlineKeyboardButton("زوج", callback_data='confirm_bet_even'), InlineKeyboardButton("فرد", callback_data='confirm_bet_odd')]]
            await query.edit_message_text(f"مبلغ **{bet_amount:,.0f}** سکه ثبت شد. حالا بین **زوج** و **فرد** انتخاب کنید:", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')
        elif game_type == 'dart':
            keyboard = [[InlineKeyboardButton("قرمز 🔴", callback_data='confirm_bet_red'), InlineKeyboardButton("سفید ⚪️", callback_data='confirm_bet_white')]]
            await query.edit_message_text(f"مبلغ **{bet_amount:,.0f}** سکه ثبت شد. حالا بین **قرمز** و **سفید** انتخاب کنید:", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')
        else:
            await query.edit_message_text(f"مبلغ **{bet_amount:,.0f}** سکه برای بازی {escape_markdown_v2(game_type)} ثبت شد. بازی شروع می‌شود...")
            await handle_pv_game_logic(update, context)
        return

    if data == 'custom_bet_amount':
        context.user_data['user_flow_state'] = 'waiting_for_bet'
        await query.edit_message_text("لطفاً مبلغ مورد نظر خود را در یک پیام جداگانه وارد کنید.")
        return

    if data.startswith('confirm_bet_'):
        context.user_data['user_choice'] = data.split('_')[-1]
        await query.edit_message_text(f"انتخاب شما ثبت شد. بازی شروع می‌شود...")
        await handle_pv_game_logic(update, context)
        return

    # admin callbacks
    if data.startswith('admin_'):
        if user_id not in ADMINS:
            await query.answer("شما ادمین نیستید.", show_alert=True); return
        # dispatch admin actions
        if data == 'admin_main_menu': await admin_command(update, context); return
        if data == 'admin_users_menu': await show_manage_users_menu(update, context); return
        if data.startswith('admin_users_list_page_'): await show_all_users_paginated(update, context); return
        if data == 'admin_increase_balance':
            context.user_data['admin_flow_state'] = 'waiting_for_user_id_increase'
            await query.edit_message_text("لطفا آیدی عددی کاربر برای افزایش موجودی را وارد کنید:"); return
        if data == 'admin_decrease_balance':
            context.user_data['admin_flow_state'] = 'waiting_for_user_id_decrease'
            await query.edit_message_text("لطفا آیدی عددی کاربر برای کاهش موجودی را وارد کنید:"); return
        if data.startswith('admin_reset_all_balances_'):
            if data == 'admin_reset_all_balances_confirm1': await confirm_reset_all_balances_1(update, context)
            elif data == 'admin_reset_all_balances_confirm2': await confirm_reset_all_balances_2(update, context)
            elif data == 'admin_reset_all_balances_execute': await execute_reset_all_balances(update, context)
            return
        if data == 'admin_manage_admins': await show_manage_admins_menu(update, context); return
        if data == 'admin_add_admin':
            context.user_data['admin_flow_state'] = 'waiting_for_new_admin_id'
            await query.edit_message_text("آیدی عددی ادمین جدید را وارد کنید:"); return
        if data == 'admin_list_admins': await admin_list_admins(update, context); return
        if data == 'admin_remove_admin_list': await admin_remove_admin_list(update, context); return
        if data.startswith('admin_confirm_remove_'): await admin_confirm_remove_admin(update, context); return
        if data.startswith('admin_execute_remove_'): await admin_execute_remove_admin(update, context); return
        if data == 'admin_gift_menu': await show_gift_menu(update, context); return
        if data == 'admin_gift_create':
            context.user_data['admin_flow_state'] = 'waiting_for_gift_info'
            await query.edit_message_text("لطفا مبلغ، تعداد و (اختیاری) کد را با فاصله وارد کنید.\nمثال: `1000 50 MYCODE`", parse_mode='Markdown'); return
        if data == 'admin_gift_list': await list_gifts_command(update, context); return
        if data == 'admin_gift_delete':
            context.user_data['admin_flow_state'] = 'waiting_for_gift_delete'
            await query.edit_message_text("لطفا کدی که می‌خواهید حذف شود را وارد کنید:"); return
        if data == 'admin_quest_menu': await show_quest_menu(update, context); return
        if data == 'admin_quest_add_join':
            context.user_data['admin_flow_state'] = 'waiting_for_join_quest_info'
            await query.edit_message_text("لطفا اطلاعات را در سه خط جداگانه وارد کنید:\n1. آیدی کانال (با @)\n2. مبلغ جایزه\n3. عنوان ماموریت", parse_mode='Markdown'); return
        if data == 'admin_quest_add_manual':
            context.user_data['admin_flow_state'] = 'waiting_for_manual_quest_info'
            await query.edit_message_text("لطفا اطلاعات را در دو خط جداگانه وارد کنید:\n1. مبلغ جایزه\n2. عنوان کامل ماموریت", parse_mode='Markdown'); return
        if data == 'admin_quest_delete_list': await admin_quest_delete_list(update, context); return
        if data.startswith('admin_confirm_delete_quest_'): await admin_confirm_delete_quest(update, context); return
        if data.startswith('admin_execute_delete_quest_'): await admin_execute_delete_quest(update, context); return
        if data == 'admin_broadcast':
            context.user_data['admin_flow_state'] = 'waiting_for_broadcast_message'
            await query.edit_message_text("لطفا پیام همگانی را برای ارسال وارد کنید:"); return

    # other admin approve/reject patterns
    if data.startswith('admin_approve_') or data.startswith('admin_reject_') or data.startswith('admin_confirm_'):
        # unify format to pass to handler
        await handle_admin_transaction_confirmation(update, context); return

# --------------------- Text Handlers ---------------------
async def handle_user_text_input(update: Update, context: CallbackContext):
    # only for private chats
    if update.effective_chat.type != 'private':
        return
    user_id = update.effective_user.id
    # if admin flow in progress
    if user_id in ADMINS and 'admin_flow_state' in context.user_data:
        await handle_admin_input(update, context); return
    state = context.user_data.get('user_flow_state')
    if not state:
        return
    text = update.message.text.strip()

    if state == 'waiting_for_gift_code':
        context.user_data.pop('user_flow_state', None)
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM used_gift_codes WHERE user_id = ? AND code = ?", (user_id, text))
        if cursor.fetchone():
            await update.message.reply_text("شما قبلاً از این کد هدیه استفاده کرده‌اید.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به منو", callback_data='back_to_menu')]])); conn.close(); return
        cursor.execute("SELECT * FROM gift_codes WHERE code = ?", (text,))
        gift_data = cursor.fetchone()
        if not gift_data or gift_data['uses_left'] <= 0:
            await update.message.reply_text("این کد هدیه معتبر نیست یا ظرفیت آن تمام شده است.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به منو", callback_data='back_to_menu')]])); conn.close(); return
        reward = gift_data['reward_amount']
        await update_user_balance(user_id, reward, context)
        cursor.execute("UPDATE gift_codes SET uses_left = uses_left - 1 WHERE code = ?", (text,))
        cursor.execute("INSERT INTO used_gift_codes (user_id, code, used_date) VALUES (?, ?, ?)", (user_id, text, datetime.datetime.now().isoformat()))
        conn.commit(); conn.close()
        new_balance = get_user_balance(user_id)
        log_transaction(user_id, 'gift_code', reward, f"Used code: {text}")
        await update.message.reply_text(f"🎁 تبریک! شما **{reward:,.0f}** سکه از کد هدیه دریافت کردید.\nموجودی جدید: **{new_balance:,.0f}** سکه", parse_mode='Markdown', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به منو", callback_data='back_to_menu')]]))
        await notify_and_report(context, user_id, f"استفاده از کد هدیه {text}", reward, new_balance)
        return

    if state == 'waiting_for_bet':
        try:
            bet_amount = int(text)
            if bet_amount <= 0 or bet_amount > get_user_balance(user_id):
                await update.message.reply_text("مبلغ نامعتبر است یا موجودی شما کافی نیست."); return
            context.user_data['bet_amount'] = bet_amount
            context.user_data.pop('user_flow_state', None)
            game_type = context.user_data.get('game_type')
            if game_type == 'dice':
                keyboard = [[InlineKeyboardButton("زوج", callback_data='confirm_bet_even'), InlineKeyboardButton("فرد", callback_data='confirm_bet_odd')]]
                await update.message.reply_text(f"مبلغ **{bet_amount:,.0f}** سکه ثبت شد. حالا بین **زوج** و **فرد** انتخاب کنید:", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')
            elif game_type == 'dart':
                keyboard = [[InlineKeyboardButton("قرمز 🔴", callback_data='confirm_bet_red'), InlineKeyboardButton("سفید ⚪️", callback_data='confirm_bet_white')]]
                await update.message.reply_text(f"مبلغ **{bet_amount:,.0f}** سکه ثبت شد. حالا بین **قرمز** و **سفید** انتخاب کنید:", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')
            else:
                await update.message.reply_text(f"مبلغ **{bet_amount:,.0f}** سکه برای بازی {escape_markdown_v2(game_type)} ثبت شد. بازی شروع می‌شود...")
                await handle_pv_game_logic(update, context)
        except ValueError:
            await update.message.reply_text("لطفا یک عدد معتبر وارد کنید.")
        return

    if state == 'waiting_for_withdrawal_amount':
        context.user_data.pop('user_flow_state', None)
        try:
            amount = int(text)
            balance = get_user_balance(user_id)
            if amount <= 0:
                await update.message.reply_text("مبلغ باید یک عدد مثبت باشد."); return
            if balance < amount:
                await update.message.reply_text(f"موجودی شما ({balance:,.0f}) برای برداشت این مبلغ کافی نیست."); return
            tx_id = str(uuid.uuid4())[:6]
            user_mention = f"[{escape_markdown_v2(update.effective_user.full_name)}](tg://user?id={user_id})"
            report_text = (f"🔴 *درخواست برداشت جدید*\n\n"
                           f"کاربر: {user_mention}\n"
                           f"مبلغ: *{amount:,.0f}* سکه\n"
                           f"کد پیگیری: `{tx_id}`")
            keyboard = [[InlineKeyboardButton("✅ تایید", callback_data=f'admin_approve_withdrawal_{user_id}_{amount}_{tx_id}'), InlineKeyboardButton("❌ رد", callback_data=f'admin_reject_withdrawal_{user_id}_{amount}_{tx_id}')]]
            await send_report(context, report_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='MarkdownV2')
            await update.message.reply_text(f"درخواست برداشت شما ثبت شد. لطفاً برای تکمیل فرآیند به گروه پشتیبانی مراجعه کنید:\n{SUPPORT_GROUP_LINK}")
        except ValueError:
            await update.message.reply_text("لطفا یک عدد معتبر وارد کنید.")
        return

    if state == 'waiting_for_deposit_amount':
        context.user_data.pop('user_flow_state', None)
        try:
            amount = int(text)
            if amount <= 0:
                await update.message.reply_text("مبلغ باید یک عدد مثبت باشد."); return
            tx_id = str(uuid.uuid4())[:6]
            coin_amount = amount  # simple mapping (1 to 1). change logic if needed
            user_mention = f"[{escape_markdown_v2(update.effective_user.full_name)}](tg://user?id={user_id})"
            report_text = (f"🟢 *درخواست واریز جدید*\n\n"
                           f"کاربر: {user_mention}\n"
                           f"مبلغ: *{amount:,.0f}* تومان \\(معادل *{coin_amount:,.0f}* سکه\\)\n"
                           f"کد پیگیری: `{tx_id}`")
            keyboard = [[InlineKeyboardButton("✅ تایید", callback_data=f'admin_approve_deposit_{user_id}_{coin_amount}_{tx_id}'), InlineKeyboardButton("❌ رد", callback_data=f'admin_reject_deposit_{user_id}_{coin_amount}_{tx_id}')]]
            await send_report(context, report_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='MarkdownV2')
            await update.message.reply_text(f"درخواست واریز شما ثبت شد. لطفاً برای تکمیل فرآیند به گروه پشتیبانی مراجعه کنید:\n{SUPPORT_GROUP_LINK}")
        except ValueError:
            await update.message.reply_text("لطفا یک عدد معتبر وارد کنید.")
        return

# --------------------- New Commands: RPS (Rock Paper Scissors) ---------------------
@check_banned_user
@check_active_group
async def start_rps_command(update: Update, context: CallbackContext):
    # wrapper to start a 1v1 with rock/paper/scissors
    user_id = update.effective_user.id
    if not await is_user_member(user_id, context):
        await update.message.reply_text("برای شروع بازی، لطفاً ابتدا در کانال ما عضو شوید.")
        return
    try:
        if not context.args:
            await update.message.reply_text("لطفا مبلغ شرط را بعد از دستور وارد کنید.\nمثال: `/rps 500`", parse_mode='Markdown'); return
        bet_amount = int(context.args[0])
        if bet_amount <= 0:
            await update.message.reply_text("مبلغ شرط باید یک عدد مثبت باشد."); return
    except Exception:
        await update.message.reply_text("مبلغ شرط نامعتبر است."); return
    if get_user_balance(user_id) < bet_amount:
        await update.message.reply_text("موجودی شما کافی نیست."); return
    chat_id = update.effective_chat.id
    game_id = str(uuid.uuid4())[:8]
    keyboard = [[InlineKeyboardButton("پیوستن به RPS ✋✌️", callback_data=f'rps_join_{game_id}')], [InlineKeyboardButton("لغو بازی ❌", callback_data=f'group_cancel_{game_id}')]]
    message = await update.message.reply_text(f"**{escape_markdown_v2(update.effective_user.first_name)}** یک بازی RPS جدید با مبلغ **{bet_amount:,.0f}** سکه شروع کرد!\n\nاین بازی تا ۳ دقیقه دیگر منقضی می‌شود.", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')
    with games_lock:
        active_games[game_id] = {'starter_id': user_id, 'starter_name': update.effective_user.first_name, 'bet': bet_amount, 'chat_id': chat_id, 'message_id': message.message_id, 'type': 'rps'}
    context.job_queue.run_once(auto_cancel_game, 180, data={'game_id': game_id, 'chat_id': chat_id, 'message_id': message.message_id}, name=f"cancel_{game_id}")
    log_game_played(user_id)

async def handle_game_join(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    parts = query.data.split('_')
    if len(parts) < 3:
        await query.answer("خطا در دیتای دکمه", show_alert=True); return
    _, game_type, game_id = parts[0], parts[1], parts[2]
    joiner_id = query.from_user.id
    with games_lock:
        if game_id not in active_games:
            await query.answer("بازی فعال نیست.", show_alert=True); return
        game = active_games[game_id]
        if joiner_id == game['starter_id']:
            await query.answer("نمی‌توانید به بازی خودتان بپیوندید!", show_alert=True); return
        if get_user_balance(joiner_id) < game['bet']:
            await query.answer("موجودی شما کافی نیست.", show_alert=True); return
        if 'joiner_id' in game:
            await query.answer("یک نفر قبلا پیوسته است.", show_alert=True); return
        game['joiner_id'] = joiner_id
        game['joiner_name'] = query.from_user.first_name
    if game.get('type') == 'rps' or game_type == 'rps':
        text = f"بازی بین **{escape_markdown_v2(game['starter_name'])}** و **{escape_markdown_v2(game['joiner_name'])}** شروع شد!\n\nانتخاب خود را ثبت کنید (مخفی می‌ماند):"
        keyboard = [[
            InlineKeyboardButton("✊ سنگ", callback_data=f'choice_rps_rock_{game_id}'),
            InlineKeyboardButton("✋ کاغذ", callback_data=f'choice_rps_paper_{game_id}'),
            InlineKeyboardButton("✌️ قیچی", callback_data=f'choice_rps_scissors_{game_id}')
        ]]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='Markdown')
    else:
        # fallback for 1v1 dice
        await query.answer("پیوستید!", show_alert=False)
        await finish_1v1_game(game_id, context)

async def finish_1v1_game(game_id: str, context: CallbackContext):
    with games_lock:
        if game_id not in active_games: return
        game = active_games.pop(game_id)
    p1 = game['starter_id']; p2 = game.get('joiner_id'); bet = game['bet']; chat_id = game['chat_id']
    if not p2:
        return
    await update_user_balance(p1, -bet, context); await update_user_balance(p2, -bet, context)
    try:
        await context.bot.edit_message_text(chat_id=chat_id, message_id=game['message_id'], text=f"بازی شروع شد...")
    except Exception:
        pass
    p1_dice = await context.bot.send_dice(chat_id=chat_id)
    p2_dice = await context.bot.send_dice(chat_id=chat_id)
    await asyncio.sleep(4)
    p1_val = p1_dice.dice.value; p2_val = p2_dice.dice.value
    result_text = f"🎲 **نتیجه:**\n\n**{escape_markdown_v2(game['starter_name'])}**: {p1_val}\n**{escape_markdown_v2(game.get('joiner_name','بازیکن'))}**: {p2_val}\n\n"
    if p1_val > p2_val:
        await update_user_balance(p1, bet * 2, context)
        result_text += f"🏆 **{escape_markdown_v2(game['starter_name'])}** برنده شد!"
        await asyncio.gather(log_game_result(p1, 'win', context), log_game_result(p2, 'loss', context))
    elif p2_val > p1_val:
        await update_user_balance(p2, bet * 2, context)
        result_text += f"🏆 **{escape_markdown_v2(game.get('joiner_name'))}** برنده شد!"
        await asyncio.gather(log_game_result(p2, 'win', context), log_game_result(p1, 'loss', context))
    else:
        await update_user_balance(p1, bet, context); await update_user_balance(p2, bet, context)
        result_text += "🤝 مساوی!"
        await asyncio.gather(log_game_result(p1, 'draw', context), log_game_result(p2, 'draw', context))
    await context.bot.send_message(chat_id, result_text, parse_mode='Markdown')

async def handle_rps_choice(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    parts = query.data.split('_')
    # choice_rps_rock_gameid
    if len(parts) != 4:
        await query.answer("داده نامعتبر", show_alert=True); return
    _, _, choice, game_id = parts
    user_id = query.from_user.id
    with games_lock:
        if game_id not in active_games:
            await query.answer("بازی تمام شده.", show_alert=True); return
        game = active_games[game_id]
        # determine player key
        if user_id == game['starter_id']:
            player_key = 'p1_choice'
            player_num = 'starter'
        elif user_id == game.get('joiner_id'):
            player_key = 'p2_choice'
            player_num = 'joiner'
        else:
            await query.answer("شما در این بازی نیستید.", show_alert=True); return
        if game.get(player_key):
            await query.answer("شما قبلاً انتخاب کرده‌اید.", show_alert=True); return
        game[player_key] = choice
        await query.answer(f"انتخاب شما: {choice}", show_alert=False)
        if game.get('p1_choice') and game.get('p2_choice'):
            await finish_rps_game(game_id, context)

async def finish_rps_game(game_id, context: CallbackContext):
    with games_lock:
        if game_id not in active_games: return
        game = active_games.pop(game_id)
    p1 = game['starter_id']; p2 = game['joiner_id']
    c1 = game.get('p1_choice'); c2 = game.get('p2_choice'); bet = game['bet']; chat_id = game['chat_id']
    await update_user_balance(p1, -bet, context); await update_user_balance(p2, -bet, context)
    beats = {('rock','scissors'), ('scissors','paper'), ('paper','rock')}
    winner_id = None
    if c1 == c2:
        winner_id = None
    elif (c1, c2) in beats:
        winner_id = p1
    else:
        winner_id = p2
    choice_map = {'rock': '✊', 'paper': '✋', 'scissors': '✌️'}
    result_text = f"**نتیجه:**\n\n{escape_markdown_v2(game['starter_name'])}: {choice_map.get(c1,'?')}\n{escape_markdown_v2(game['joiner_name'])}: {choice_map.get(c2,'?')}\n\n"
    if winner_id:
        winner_name = game['starter_name'] if winner_id == p1 else game['joiner_name']
        loser_id = p2 if winner_id == p1 else p1
        await update_user_balance(winner_id, bet * 2, context)
        result_text += f"🏆 **{escape_markdown_v2(winner_name)}** برنده شد!"
        await asyncio.gather(log_game_result(winner_id, 'win', context), log_game_result(loser_id, 'loss', context))
    else:
        await update_user_balance(p1, bet, context); await update_user_balance(p2, bet, context)
        result_text += "🤝 مساوی!"
        await asyncio.gather(log_game_result(p1, 'draw', context), log_game_result(p2, 'draw', context))
    try:
        await context.bot.edit_message_text(chat_id=chat_id, message_id=game['message_id'], text=result_text, parse_mode='Markdown')
    except Exception:
        await context.bot.send_message(chat_id, result_text, parse_mode='Markdown')

# --------------------- Moderation, Nicknames, Delete ---------------------
@check_banned_user
@check_active_group
async def profile_info_command(update: Update, context: CallbackContext):
    if not update.message.reply_to_message:
        return
    target_user = update.message.reply_to_message.from_user
    chat_id = update.effective_chat.id
    try:
        user_profile = await context.bot.get_chat(target_user.id)
    except Exception:
        await update.message.reply_text("خطا: کاربر یافت نشد.")
        return
    game_stats = get_game_stats(target_user.id)
    if target_user.id == OWNER_ID:
        rank = "👑 مالک ربات"
    elif is_leader(target_user.id):
        rank = "🛡️ لیدر"
    elif await is_group_admin(target_user.id, chat_id, context):
        rank = "👨‍✈️ ادمین گروه"
    else:
        rank = "👤 کاربر عادی"
    conn = get_db_connection()
    nickname_data = conn.cursor().execute("SELECT nickname FROM user_nicknames WHERE user_id = ? AND chat_id = ?", (target_user.id, chat_id)).fetchone()
    conn.close()
    nickname = escape_markdown_v2(nickname_data['nickname']) if nickname_data else "ندارد"
    text = (f"👤 **پروفایل کاربر**\n\n"
            f"**نام:** {escape_markdown_v2(user_profile.first_name)}\n"
            f"**آیدی:** `{user_profile.id}`\n"
            f"**لقب در گروه:** {nickname}\n"
            f"**بیوگرافی:** {escape_markdown_v2(user_profile.bio or 'ندارد')}\n\n"
            f"**رتبه:** {rank}\n"
            f"**آمار بازی:** 🏆برد: {game_stats.get('wins',0)} | ❌باخت: {game_stats.get('losses',0)} | 🤝مساوی: {game_stats.get('draws',0)}")
    await update.message.reply_text(text, parse_mode='Markdown')

@check_banned_user
@check_active_group
async def date_handler(update: Update, context: CallbackContext):
    now = datetime.datetime.now()
    days_fa = {"Saturday": "شنبه", "Sunday": "یکشنبه", "Monday": "دوشنبه", "Tuesday": "سه‌شنبه", "Wednesday": "چهارشنبه", "Thursday": "پنج‌شنبه", "Friday": "جمعه"}
    day_fa = days_fa.get(now.strftime('%A'), now.strftime('%A'))
    if jdatetime:
        try:
            shamsi = jdatetime.date.fromgregorian(date=now.date()).strftime('%Y/%m/%d')
        except Exception:
            shamsi = now.strftime('%Y/%m/%d')
    else:
        shamsi = now.strftime('%Y/%m/%d')
    if Gregorian:
        try:
            hijri = Gregorian(now.year, now.month, now.day).to_hijri().strftime('%Y/%m/%d')
        except Exception:
            hijri = now.strftime('%Y/%m/%d')
    else:
        hijri = now.strftime('%Y/%m/%d')
    text = (f"📅 **تاریخ و ساعت امروز**\n\n"
            f"امروز: **{day_fa}**\n"
            f"ساعت: **{now.strftime('%H:%M:%S')}**\n\n"
            f" شمسی:  `{shamsi}`\n"
            f" قمری:   `{hijri}`\n"
            f" میلادی: `{now.strftime('%Y/%m/%d')}`")
    await update.message.reply_text(text, parse_mode='Markdown')

@check_banned_user
@check_active_group
async def set_nickname_handler(update: Update, context: CallbackContext):
    user = update.effective_user; chat = update.effective_chat; text = update.message.text; reply = update.message.reply_to_message
    if not reply: return
    if await is_group_admin(user.id, chat.id, context):
        try:
            nickname = text.split(" ", 1)[1]
        except Exception:
            await update.message.reply_text("فرمت دستور اشتباه است. مثال: `تنظیم لقب بهترین کاربر`"); return
        target_user = reply.from_user
        conn = get_db_connection()
        conn.cursor().execute("INSERT OR REPLACE INTO user_nicknames (user_id, chat_id, nickname) VALUES (?, ?, ?)", (target_user.id, chat.id, nickname))
        conn.commit(); conn.close()
        await update.message.reply_text(f"✅ لقب کاربر {escape_markdown_v2(target_user.first_name)} به «{escape_markdown_v2(nickname)}» تغییر یافت.")

@check_banned_user
@check_active_group
async def moderation_handler(update: Update, context: CallbackContext):
    user = update.effective_user; chat = update.effective_chat; text = update.message.text; reply = update.message.reply_to_message
    if not reply: return
    if not await is_group_admin(user.id, chat.id, context):
        await update.message.reply_text("شما ادمین گروه نیستید."); return
    target_user = reply.from_user
    if target_user.id == OWNER_ID or is_leader(target_user.id) or await is_group_admin(target_user.id, chat.id, context):
        await update.message.reply_text("شما نمی‌توانید این کاربر را مدیریت کنید."); return
    try:
        if text == "بن":
            await context.bot.ban_chat_member(chat_id=chat.id, user_id=target_user.id)
            await update.message.reply_text(f"کاربر {escape_markdown_v2(target_user.first_name)} بن شد.")
        elif text == "حذف بن":
            await context.bot.unban_chat_member(chat_id=chat.id, user_id=target_user.id)
            await update.message.reply_text(f"کاربر {escape_markdown_v2(target_user.first_name)} از بن خارج شد.")
        elif text.startswith("سکوت"):
            parts = text.split()
            duration_minutes = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            until_date = datetime.datetime.now() + timedelta(minutes=duration_minutes) if duration_minutes > 0 else None
            permissions = ChatPermissions(can_send_messages=False)
            await context.bot.restrict_chat_member(chat_id=chat.id, user_id=target_user.id, permissions=permissions, until_date=until_date)
            duration_text = f"برای {duration_minutes} دقیقه" if duration_minutes > 0 else "برای همیشه"
            await update.message.reply_text(f"کاربر {escape_markdown_v2(target_user.first_name)} {duration_text} سکوت شد.")
        elif text == "حذف سکوت":
            permissions = ChatPermissions(
                can_send_messages=True,
                can_send_media_messages=True,
                can_send_other_messages=True,
                can_add_web_page_previews=True
            )
            await context.bot.restrict_chat_member(chat_id=chat.id, user_id=target_user.id, permissions=permissions)
            await update.message.reply_text(f"کاربر {target_user.first_name} از حالت سکوت خارج شد.")
    except Exception as e:
        await update.message.reply_text(f"خطا در اجرای دستور: {e}")


@check_banned_user
@check_active_group
async def delete_message_handler(update: Update, context: CallbackContext):
    """
    حذف پیام ریپلای شده توسط ادمین گروه (یا لیدر/مالک)
    """
    user = update.effective_user
    chat = update.effective_chat
    reply = update.message.reply_to_message
    if not reply:
        return

    if await is_group_admin(user.id, chat.id, context):
        target_user = reply.from_user
        # جلوگیری از حذف پیام‌های کاربران بالاتر
        if target_user.id == OWNER_ID or is_leader(target_user.id) or await is_group_admin(target_user.id, chat.id, context):
            await update.message.reply_text("شما نمی‌توانید پیام این کاربر را حذف کنید.", quote=False)
            return
        try:
            await context.bot.delete_message(chat_id=chat.id, message_id=reply.message_id)
            # حذف پیام فرمانی که خواست حذف را صادر کرده
            try:
                await context.bot.delete_message(chat_id=chat.id, message_id=update.message.message_id)
            except Exception:
                pass
        except Exception as e:
            logger.warning(f"Failed to delete message in {chat.id}: {e}")
            await update.message.reply_text("خطا در حذف پیام. احتمالاً دسترسی لازم را ندارم.")


@check_banned_user
async def leader_command(update: Update, context: CallbackContext):
    """
    پنل لیدر: مدیریت گروه‌ها و متقلبین
    """
    user_id = update.effective_user.id
    if not is_leader(user_id):
        await update.message.reply_text("شما اجازه‌ی دسترسی به این پنل را ندارید.")
        return
    keyboard = [
        [InlineKeyboardButton("🏢 مدیریت گروه‌ها", callback_data='leader_groups_menu')],
        [InlineKeyboardButton("🚫 مدیریت متقلبین", callback_data='leader_ban_menu')]
    ]
    if user_id == OWNER_ID:
        keyboard.append([InlineKeyboardButton("🛡️ مدیریت لیدرها", callback_data='owner_leaders_menu')])
    text = "به پنل مدیریت خوش آمدید. لطفا گزینه مورد نظر را انتخاب کنید:"
    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard))


@check_banned_user
async def addleader_command(update: Update, context: CallbackContext):
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("این دستور فقط برای مالک اصلی ربات است.")
        return
    try:
        target_id = int(context.args[0])
        conn = get_db_connection(); cursor = conn.cursor()
        cursor.execute("INSERT OR IGNORE INTO leaders (user_id) VALUES (?)", (target_id,))
        conn.commit()
        if cursor.rowcount > 0:
            await update.message.reply_text(f"✅ کاربر `{target_id}` با موفقیت به لیست لیدرها اضافه شد.", parse_mode='Markdown')
            await check_and_update_level(target_id, context)
        else:
            await update.message.reply_text("این کاربر از قبل لیدر بوده است.")
        conn.close()
    except (IndexError, ValueError):
        await update.message.reply_text("مثال: `/addleader 12345678`")
    except Exception as e:
        await update.message.reply_text(f"خطا: {e}")


@check_banned_user
async def unleader_command(update: Update, context: CallbackContext):
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("این دستور فقط برای مالک اصلی ربات است.")
        return
    try:
        target_id = int(context.args[0])
        if target_id == OWNER_ID:
            await update.message.reply_text("نمی‌توانید مالک اصلی را حذف کنید.")
            return
        conn = get_db_connection(); cursor = conn.cursor()
        cursor.execute("DELETE FROM leaders WHERE user_id = ?", (target_id,))
        conn.commit()
        if cursor.rowcount > 0:
            await update.message.reply_text(f"✅ کاربر با آیدی `{target_id}` با موفقیت از لیست لیدرها حذف شد.")
            await check_and_update_level(target_id, context)
        else:
            await update.message.reply_text("کاربری با این آیدی در لیست لیدرها یافت نشد.")
        conn.close()
    except (IndexError, ValueError):
        await update.message.reply_text("مثال: `/unleader 12345678`")
    except Exception as e:
        await update.message.reply_text(f"خطا: {e}")


# --------------------- Fun / Conversation Handlers ---------------------
async def fun_start(update: Update, context: CallbackContext) -> int:
    """
    شروع کانورسیشن برای ثبت فان در گروه
    """
    user_id = update.effective_user.id
    conn = get_db_connection()
    groups = conn.cursor().execute("SELECT chat_id, title FROM managed_groups").fetchall(); conn.close()
    admin_in_groups = []
    for g in groups:
        # باید چک کنیم که کاربر در آن گروه ادمین باشد
        if await is_group_admin(user_id, g['chat_id'], context, force_check=True):
            admin_in_groups.append(g)
    if not admin_in_groups:
        await update.message.reply_text("شما ادمین هیچ گروهی نیستید که ربات در آن عضو باشد.")
        return ConversationHandler.END
    keyboard = [[KeyboardButton(g['title'])] for g in admin_in_groups]
    await update.message.reply_text("برای کدام گروه می‌خواهید فان ثبت کنید؟", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True))
    context.user_data['admin_groups'] = {g['title']: g['chat_id'] for g in admin_in_groups}
    context.user_data['in_conversation'] = True
    return SELECT_GROUP_FUN


async def cancel_conversation(update: Update, context: CallbackContext) -> int:
    await update.message.reply_text('عملیات لغو شد.', reply_markup=ReplyKeyboardRemove())
    context.user_data.clear()
    context.user_data.pop('in_conversation', None)
    return ConversationHandler.END


async def get_group_for_fun(update: Update, context: CallbackContext) -> int:
    group_title = update.message.text
    admin_groups = context.user_data.get('admin_groups', {})
    if group_title not in admin_groups:
        await update.message.reply_text("لطفا یک گروه از لیست انتخاب کنید.")
        return SELECT_GROUP_FUN
    context.user_data['fun_chat_id'] = admin_groups[group_title]
    await update.message.reply_text("کلمه یا جمله ماشه را وارد کنید:", reply_markup=ReplyKeyboardRemove())
    return GET_TRIGGER


async def get_trigger(update: Update, context: CallbackContext) -> int:
    context.user_data['fun_trigger'] = update.message.text.strip()
    await update.message.reply_text("پاسخی که ربات باید ارسال کند را وارد کنید:")
    return GET_REPLY


async def get_reply(update: Update, context: CallbackContext) -> int:
    context.user_data['fun_reply'] = update.message.text
    await update.message.reply_text("آیا می‌خواهید دکمه شیشه‌ای اضافه کنید؟", reply_markup=ReplyKeyboardMarkup([["بله", "خیر"]], one_time_keyboard=True))
    return ASK_BUTTON


async def ask_button(update: Update, context: CallbackContext) -> int:
    if update.message.text == "بله":
        await update.message.reply_text("متن روی دکمه را وارد کنید:", reply_markup=ReplyKeyboardRemove())
        return GET_BUTTON_LABEL
    else:
        context.user_data['fun_button_label'] = None
        context.user_data['fun_button_alert'] = None
        return await save_fun(update, context)


async def get_button_label(update: Update, context: CallbackContext) -> int:
    context.user_data['fun_button_label'] = update.message.text
    await update.message.reply_text("پیام آلرت (Alert) دکمه را وارد کنید:")
    return GET_BUTTON_ALERT


async def save_fun(update: Update, context: CallbackContext) -> int:
    ud = context.user_data
    # اگر user متن alert را فرستاده، در ud ذخیره می‌کنیم
    if 'fun_button_alert' not in ud:
        ud['fun_button_alert'] = update.message.text
    conn = get_db_connection()
    conn.cursor().execute(
        "INSERT OR REPLACE INTO group_funs (chat_id, trigger_text, reply_text, button_label, button_alert, creator_id) VALUES (?, ?, ?, ?, ?, ?)",
        (ud['fun_chat_id'], ud['fun_trigger'], ud['fun_reply'], ud.get('fun_button_label'), ud.get('fun_button_alert'), update.effective_user.id)
    )
    conn.commit(); conn.close()
    await update.message.reply_text("✅ فان با موفقیت ثبت/ویرایش شد!", reply_markup=ReplyKeyboardRemove())
    ud.clear()
    context.user_data.pop('in_conversation', None)
    return ConversationHandler.END


async def handle_fun_trigger(update: Update, context: CallbackContext):
    """
    واکنش به متون فان در گروه (trigger matching)
    """
    if not update.message or not update.message.text:
        return
    chat_id = update.effective_chat.id
    trigger = update.message.text.strip()
    conn = get_db_connection()
    fun = conn.cursor().execute("SELECT id, reply_text, button_label, button_alert FROM group_funs WHERE chat_id = ? AND trigger_text = ?", (chat_id, trigger)).fetchone()
    conn.close()
    if fun:
        keyboard = [[InlineKeyboardButton(fun['button_label'], callback_data=f"fun_alert_{fun['id']}")]] if fun['button_label'] else None
        try:
            await update.message.reply_text(fun['reply_text'], reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None)
        except Exception as e:
            logger.warning(f"Could not send fun reply in chat {chat_id}: {e}")


# --------------------- Main: Register Handlers & Run ---------------------
def main():
    init_db()
    application = Application.builder().token(BOT_TOKEN).build()

    # Conversation handler for /fun
    fun_conv = ConversationHandler(
        entry_points=[CommandHandler('fun', fun_start, filters=filters.ChatType.PRIVATE)],
        states={
            SELECT_GROUP_FUN: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_group_for_fun)],
            GET_TRIGGER: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_trigger)],
            GET_REPLY: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_reply)],
            ASK_BUTTON: [MessageHandler(filters.Regex('^(بله|خیر)$'), ask_button)],
            GET_BUTTON_LABEL: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_button_label)],
            GET_BUTTON_ALERT: [MessageHandler(filters.TEXT & ~filters.COMMAND, save_fun)],
        },
        fallbacks=[CommandHandler('cancel', cancel_conversation)],
    )
    application.add_handler(fun_conv)

    # Basic commands
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command if 'help_command' in globals() else lambda u, c: u.message.reply_text("راهنما در دسترس نیست.")))
    application.add_handler(CommandHandler("balance", balance_command if 'balance_command' in globals() else lambda u, c: u.message.reply_text("موجودی در دسترس نیست.")))
    application.add_handler(CommandHandler("refreshme", refreshme_command, filters=filters.ChatType.GROUPS))
    application.add_handler(CommandHandler("gift", redeem_gift_command))

    # Game commands
    application.add_handler(CommandHandler("1v1", start_group_game, filters=filters.ChatType.GROUPS))
    application.add_handler(CommandHandler("1vbot", robottoss_command, filters=filters.ChatType.GROUPS))
    application.add_handler(CommandHandler("rps", start_rps_command, filters=filters.ChatType.GROUPS))

    # Leader/admin commands
    application.add_handler(CommandHandler("leader", leader_command, filters=filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("addleader", addleader_command, filters=filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("unleader", unleader_command, filters=filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("admin", admin_command, filters=filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("addadmin", add_admin_command if 'add_admin_command' in globals() else add_admin_command, filters=filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("unadmin", remove_admin_command if 'remove_admin_command' in globals() else remove_admin_command, filters=filters.ChatType.PRIVATE))
    application.add_handler(CommandHandler("negative", negative_command, filters=filters.ChatType.GROUPS & filters.REPLY))

    # Persian group text handlers
    application.add_handler(MessageHandler(filters.Regex(r'^(موجودی|سکه|آیدی گروه|آیدی|کسر \d+|send \d+)$') & filters.ChatType.GROUPS, handle_persian_commands if 'handle_persian_commands' in globals() else handle_persian_commands))
    application.add_handler(MessageHandler(filters.Regex(r'^(پروفایل|اطلاعات)$') & filters.REPLY & filters.ChatType.GROUPS, profile_info_command))
    application.add_handler(MessageHandler(filters.Regex(r'^تاریخ$'), date_handler))
    application.add_handler(MessageHandler(filters.Regex(r'^ربات$'), ping_command))
    application.add_handler(MessageHandler(filters.Regex(r'^سکه بده$'), lambda u, c: u.message.reply_text("شرمنده اصفهانی ام 😉")))
    application.add_handler(MessageHandler(filters.Regex(r'^تنظیم لقب '), set_nickname_handler, block=False))
    application.add_handler(MessageHandler(filters.Regex(r'^(بن|حذف بن|سکوت|حذف سکوت)'), moderation_handler, block=False))
    application.add_handler(MessageHandler(filters.Regex(r'^حذف$'), delete_message_handler, block=False))

    # Other handlers
    application.add_handler(MessageHandler(filters.CONTACT & filters.ChatType.PRIVATE, handle_contact))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, handle_user_text_input))
    application.add_handler(CallbackQueryHandler(handle_callback_query))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.GROUPS, handle_fun_trigger), group=1)

    logger.info("ربات در حال اجراست...")
    application.run_polling(drop_pending_updates=True)


if __name__ == '__main__':
    main()