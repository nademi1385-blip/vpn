import asyncio
import aiosqlite
import logging
from datetime import datetime, timedelta
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)
import random
import string
import re

# ============================================================
# تنظیمات اصلی
# ============================================================
BOT_TOKEN = "8515009604:AAH-kNraomdMah2UFJ_uacGNzJXAkGuYLZs"
PRIMARY_ADMIN_IDS = [8523163361]

CHANNEL_RECEIPTS = -1003930885810
CHANNEL_CONFIGS = -1003778957991
CHANNEL_INCOME = -1003975552450
CHANNEL_NEW_USERS = -1003956571710
CHANNEL_MANAGEMENT = -1003901297113
MAIN_CHANNEL = "@kodisavpn"
MAIN_CHANNEL_ID = -1003910019083

CARD_NUMBER = "5859471028869612"
CARD_OWNER = "نادمی"

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ============================================================
# دیتابیس با اتصال دائم
# ============================================================
class Database:
    def __init__(self, db_path="vpn_bot.db"):
        self.db_path = db_path
        self.conn = None
        self._write_lock = asyncio.Lock()

    async def init(self):
        self.conn = await aiosqlite.connect(self.db_path)
        self.conn.row_factory = aiosqlite.Row
        await self._create_tables()
        await self._create_indexes()
        await self._load_card_settings()
        await self._load_bot_status()

    async def _create_tables(self):
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                phone TEXT,
                balance REAL DEFAULT 0,
                referral_code TEXT UNIQUE,
                referred_by INTEGER,
                joined_at TEXT,
                is_banned INTEGER DEFAULT 0
            )
        """)
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT,
                traffic_gb INTEGER,
                price INTEGER,
                description TEXT,
                is_active INTEGER DEFAULT 1
            )
        """)
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                plan_id INTEGER,
                amount INTEGER,
                status TEXT DEFAULT 'pending',
                payment_proof TEXT,
                config_text TEXT,
                created_at TEXT,
                updated_at TEXT
            )
        """)
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                plan_id INTEGER,
                order_id INTEGER,
                config_text TEXT,
                start_date TEXT,
                end_date TEXT,
                traffic_used REAL DEFAULT 0,
                is_active INTEGER DEFAULT 1
            )
        """)
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                amount REAL,
                type TEXT,
                description TEXT,
                created_at TEXT
            )
        """)
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                subject TEXT,
                message TEXT,
                status TEXT DEFAULT 'open',
                admin_reply TEXT,
                created_at TEXT
            )
        """)
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS ratings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                order_id INTEGER,
                rating INTEGER,
                comment TEXT,
                created_at TEXT
            )
        """)
        await self.conn.execute("""
            CREATE TABLE IF NOT EXISTS extra_admins (
                user_id INTEGER PRIMARY KEY,
                added_by INTEGER,
                added_at TEXT
            )
        """)
        # درج مقادیر پیش‌فرض
        await self.conn.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('card_number', ?)", (CARD_NUMBER,))
        await self.conn.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('card_owner', ?)", (CARD_OWNER,))
        await self.conn.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('bot_active', 'on')")
        await self.conn.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('shop_open', 'on')")
        # پلن‌های پیش‌فرض
        await self.conn.executemany("""
            INSERT OR IGNORE INTO plans 
            (id, name, traffic_gb, price, description)
            VALUES (?, ?, ?, ?, ?)
        """, [
            (1, '🥉 برنزی', 20, 35000, 'مناسب برای استفاده روزانه'),
            (2, '🥈 نقره ای', 50, 65000, 'پرطرفدارترین پلن'),
            (3, '🥇 طلایی', 100, 110000, 'ترافیک بالا'),
            (4, '💎 الماس', 200, 180000, 'ترافیک بسیار بالا'),
            (5, '⚡ آزمایشی', 10, 15000, 'مناسب برای تست')
        ])
        await self.conn.commit()

    async def _create_indexes(self):
        await self.conn.execute("CREATE INDEX IF NOT EXISTS idx_users_user_id ON users(user_id)")
        await self.conn.execute("CREATE INDEX IF NOT EXISTS idx_users_referral_code ON users(referral_code)")
        await self.conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status)")
        await self.conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_user_id ON orders(user_id)")
        await self.conn.execute("CREATE INDEX IF NOT EXISTS idx_subs_user_id ON subscriptions(user_id)")
        await self.conn.execute("CREATE INDEX IF NOT EXISTS idx_subs_is_active ON subscriptions(is_active)")
        await self.conn.execute("CREATE INDEX IF NOT EXISTS idx_subs_end_date ON subscriptions(end_date)")
        await self.conn.commit()

    async def _load_card_settings(self):
        global CARD_NUMBER, CARD_OWNER
        row = await self.fetchone("SELECT value FROM bot_settings WHERE key='card_number'")
        if row:
            CARD_NUMBER = row['value']
        row = await self.fetchone("SELECT value FROM bot_settings WHERE key='card_owner'")
        if row:
            CARD_OWNER = row['value']

    async def _load_bot_status(self):
        row = await self.fetchone("SELECT value FROM bot_settings WHERE key='bot_active'")
        if not row:
            await self.execute("INSERT INTO bot_settings (key, value) VALUES ('bot_active', 'on')")
        row = await self.fetchone("SELECT value FROM bot_settings WHERE key='shop_open'")
        if not row:
            await self.execute("INSERT INTO bot_settings (key, value) VALUES ('shop_open', 'on')")

    async def execute(self, query, params=()):
        async with self._write_lock:
            if not isinstance(params, tuple):
                params = (params,)
            cur = await self.conn.execute(query, params)
            await self.conn.commit()
            return cur

    async def fetchone(self, query, params=()):
        if not isinstance(params, tuple):
            params = (params,)
        cur = await self.conn.execute(query, params)
        return await cur.fetchone()

    async def fetchall(self, query, params=()):
        if not isinstance(params, tuple):
            params = (params,)
        cur = await self.conn.execute(query, params)
        return await cur.fetchall()

    async def close(self):
        if self.conn:
            await self.conn.close()

db = Database()

# ============================================================
# توابع کمکی وضعیت ربات و فروش
# ============================================================
async def is_bot_active() -> bool:
    row = await db.fetchone("SELECT value FROM bot_settings WHERE key='bot_active'")
    if not row:
        await db.execute("INSERT INTO bot_settings (key, value) VALUES ('bot_active', 'on')")
        return True
    return row['value'] == 'on'

async def set_bot_active(active: bool):
    await db.execute("UPDATE bot_settings SET value=? WHERE key='bot_active'", ('on' if active else 'off'))

async def is_shop_open() -> bool:
    row = await db.fetchone("SELECT value FROM bot_settings WHERE key='shop_open'")
    if not row:
        await db.execute("INSERT INTO bot_settings (key, value) VALUES ('shop_open', 'on')")
        return True
    return row['value'] == 'on'

async def set_shop_open(open: bool):
    await db.execute("UPDATE bot_settings SET value=? WHERE key='shop_open'", ('on' if open else 'off'))

# ============================================================
# توابع مدیریت ادمین
# ============================================================
async def get_all_admins() -> list:
    admins = set(PRIMARY_ADMIN_IDS)
    rows = await db.fetchall("SELECT user_id FROM extra_admins")
    for row in rows:
        admins.add(row['user_id'])
    return list(admins)

async def is_admin(user_id: int) -> bool:
    return user_id in await get_all_admins()

async def add_admin(admin_id: int, added_by: int):
    await db.execute("INSERT OR IGNORE INTO extra_admins (user_id, added_by, added_at) VALUES (?, ?, ?)",
                     (admin_id, added_by, datetime.now().isoformat()))

async def remove_admin(admin_id: int):
    await db.execute("DELETE FROM extra_admins WHERE user_id = ?", (admin_id,))

# ============================================================
# کش پلن‌ها و توابع دیتابیس
# ============================================================
_plans_cache = None
_plans_cache_time = 0
_plans_cache_ttl = 60

async def get_all_plans(admin=False):
    global _plans_cache, _plans_cache_time
    now = datetime.now().timestamp()
    if _plans_cache is not None and (now - _plans_cache_time) < _plans_cache_ttl:
        return _plans_cache
    if admin:
        rows = await db.fetchall("SELECT * FROM plans ORDER BY price")
    else:
        rows = await db.fetchall("SELECT * FROM plans WHERE is_active = 1 ORDER BY price")
    _plans_cache = rows
    _plans_cache_time = now
    return rows

async def invalidate_plans_cache():
    global _plans_cache, _plans_cache_time
    _plans_cache = None
    _plans_cache_time = 0

async def get_plan(plan_id: int):
    return await db.fetchone("SELECT * FROM plans WHERE id = ?", (plan_id,))

_user_cache = {}
_user_cache_ttl = 10

async def get_user(user_id: int):
    now = datetime.now().timestamp()
    if user_id in _user_cache and (now - _user_cache[user_id]['time']) < _user_cache_ttl:
        return _user_cache[user_id]['data']
    row = await db.fetchone("SELECT * FROM users WHERE user_id = ?", (user_id,))
    _user_cache[user_id] = {'data': row, 'time': now}
    return row

async def register_user(user_id: int, username: str, full_name: str, referred_by=None):
    ref_code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
    await db.execute("""
        INSERT OR IGNORE INTO users 
        (user_id, username, full_name, referral_code, referred_by, joined_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (user_id, username or "", full_name or "کاربر", ref_code, referred_by, datetime.now().isoformat()))
    # ارسال به کانال ثبت کاربران جدید در پس‌زمینه
    asyncio.create_task(send_to_channel(CHANNEL_NEW_USERS,
        f"🆕 <b>کاربر جدید</b>\n\n👤 نام: {full_name}\n🆔 آیدی: <code>{user_id}</code>\n"
        f"📱 یوزرنیم: @{username if username else 'ندارد'}\n🔗 کد رفرال: {ref_code}\n"
        f"👥 معرف: {referred_by if referred_by else 'ندارد'}\n📅 زمان: {datetime.now().strftime('%Y/%m/%d %H:%M:%S')}"))
    return True

async def create_order(user_id: int, plan_id: int, amount: int):
    cur = await db.execute("""
        INSERT INTO orders (user_id, plan_id, amount, status, created_at, updated_at)
        VALUES (?, ?, ?, 'pending', ?, ?)
    """, (user_id, plan_id, amount, datetime.now().isoformat(), datetime.now().isoformat()))
    return cur.lastrowid

async def get_order(order_id: int):
    return await db.fetchone("SELECT * FROM orders WHERE id = ?", (order_id,))

async def get_user_subscriptions(user_id: int):
    return await db.fetchall("""
        SELECT s.*, p.name as plan_name, p.traffic_gb
        FROM subscriptions s 
        JOIN plans p ON s.plan_id = p.id
        WHERE s.user_id = ? AND s.is_active = 1
    """, (user_id,))

async def get_pending_orders():
    return await db.fetchall("""
        SELECT o.*, u.username, u.full_name, p.name as plan_name
        FROM orders o 
        JOIN users u ON o.user_id = u.user_id
        JOIN plans p ON o.plan_id = p.id
        WHERE o.status = 'waiting_confirm'
        ORDER BY o.created_at ASC
    """)

async def get_all_users(filter_condition=None):
    if filter_condition == "active":
        return await db.fetchall("""
            SELECT DISTINCT u.* FROM users u
            JOIN subscriptions s ON u.user_id = s.user_id
            WHERE s.is_active = 1 AND s.end_date > ?
        """, (datetime.now().isoformat(),))
    elif filter_condition == "inactive":
        return await db.fetchall("""
            SELECT u.* FROM users u
            WHERE u.user_id NOT IN (
                SELECT user_id FROM subscriptions WHERE is_active = 1 AND end_date > ?
            )
        """, (datetime.now().isoformat(),))
    else:
        return await db.fetchall("SELECT * FROM users WHERE is_banned = 0")

async def get_stats():
    stats = {}
    row = await db.fetchone("SELECT COUNT(*) as c FROM users")
    stats['total_users'] = row['c']
    row = await db.fetchone("SELECT COUNT(*) as c FROM orders WHERE status='confirmed'")
    stats['total_orders'] = row['c']
    row = await db.fetchone("SELECT SUM(amount) as s FROM orders WHERE status='confirmed'")
    stats['total_revenue'] = row['s'] or 0
    row = await db.fetchone("SELECT COUNT(*) as c FROM orders WHERE status='waiting_confirm'")
    stats['pending_orders'] = row['c']
    row = await db.fetchone("SELECT COUNT(*) as c FROM subscriptions WHERE is_active=1")
    stats['active_subs'] = row['c']
    return stats

async def update_plan(plan_id: int, name: str, traffic_gb: int, price: int, description: str):
    await db.execute("""
        UPDATE plans SET name=?, traffic_gb=?, price=?, description=?
        WHERE id=?
    """, (name, traffic_gb, price, description, plan_id))
    await invalidate_plans_cache()

async def add_plan(name: str, traffic_gb: int, price: int, description: str):
    cur = await db.execute("""
        INSERT INTO plans (name, traffic_gb, price, description, is_active)
        VALUES (?, ?, ?, ?, 1)
    """, (name, traffic_gb, price, description))
    await invalidate_plans_cache()
    return cur.lastrowid

async def delete_plan(plan_id: int):
    row = await db.fetchone("SELECT COUNT(*) FROM orders WHERE plan_id=?", (plan_id,))
    if row[0] == 0:
        await db.execute("DELETE FROM plans WHERE id=?", (plan_id,))
        await invalidate_plans_cache()
        return True
    else:
        await db.execute("UPDATE plans SET is_active=0 WHERE id=?", (plan_id,))
        await invalidate_plans_cache()
        return False

async def update_card_settings(card_number: str = None, card_owner: str = None):
    global CARD_NUMBER, CARD_OWNER
    if card_number:
        await db.execute("UPDATE bot_settings SET value = ? WHERE key = 'card_number'", (card_number,))
        CARD_NUMBER = card_number
    if card_owner:
        await db.execute("UPDATE bot_settings SET value = ? WHERE key = 'card_owner'", (card_owner,))
        CARD_OWNER = card_owner

# ============================================================
# امتیازدهی به ادمین
# ============================================================
async def ask_rating(user_id: int, order_id: int, context: ContextTypes.DEFAULT_TYPE):
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("⭐ 1", callback_data=f"rate_{order_id}_1"),
         InlineKeyboardButton("⭐⭐ 2", callback_data=f"rate_{order_id}_2"),
         InlineKeyboardButton("⭐⭐⭐ 3", callback_data=f"rate_{order_id}_3"),
         InlineKeyboardButton("⭐⭐⭐⭐ 4", callback_data=f"rate_{order_id}_4"),
         InlineKeyboardButton("⭐⭐⭐⭐⭐ 5", callback_data=f"rate_{order_id}_5")]
    ])
    await context.bot.send_message(user_id, "🙏 از پاسخگویی ادمین چقدر راضی بودید؟ لطفا امتیاز دهید:", reply_markup=keyboard)

async def save_rating(user_id: int, order_id: int, rating: int):
    await db.execute("INSERT INTO ratings (user_id, order_id, rating, created_at) VALUES (?, ?, ?, ?)",
                     (user_id, order_id, rating, datetime.now().isoformat()))

async def get_admin_rating_stats():
    rows = await db.fetchall("SELECT AVG(rating) as avg, COUNT(*) as cnt FROM ratings")
    avg = rows[0]['avg'] if rows[0]['avg'] else 0
    cnt = rows[0]['cnt']
    return round(avg, 2), cnt

# ============================================================
# یادآوری انقضا
# ============================================================
async def expiry_reminder(context: ContextTypes.DEFAULT_TYPE):
    today = datetime.now().date()
    target_date = today + timedelta(days=3)
    rows = await db.fetchall("""
        SELECT s.user_id, s.end_date, p.name as plan_name
        FROM subscriptions s
        JOIN plans p ON s.plan_id = p.id
        WHERE s.is_active = 1 AND DATE(s.end_date) = ?
    """, (target_date.isoformat(),))
    tasks = []
    for row in rows:
        tasks.append(context.bot.send_message(
            row['user_id'],
            f"⏳ یادآوری انقضای اشتراک\n\n📦 پلن: {row['plan_name']}\n"
            f"📅 تاریخ انقضا: {datetime.fromisoformat(row['end_date']).strftime('%Y/%m/%d')}\n\n"
            f"لطفا برای تمدید، از بخش کیف پول اقدام کنید یا با ادمین تماس بگیرید."
        ))
    await asyncio.gather(*tasks, return_exceptions=True)

async def schedule_daily_reminder(app: Application):
    while True:
        now = datetime.now()
        next_run = now.replace(hour=10, minute=0, second=0, microsecond=0)
        if now >= next_run:
            next_run += timedelta(days=1)
        wait_seconds = (next_run - now).total_seconds()
        await asyncio.sleep(wait_seconds)
        await expiry_reminder(app)
        await invalidate_plans_cache()

# ============================================================
# چک عضویت در کانال اصلی (رفع مشکل)
# ============================================================
async def check_membership(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    now = datetime.now().timestamp()
    if 'membership_cache' not in context.bot_data:
        context.bot_data['membership_cache'] = {}
    cache = context.bot_data['membership_cache']
    if user_id in cache and (now - cache[user_id]['time']) < 300:
        return cache[user_id]['status']
    try:
        member = await context.bot.get_chat_member(MAIN_CHANNEL_ID, user_id)
        status = member.status in ['member', 'administrator', 'creator']
        cache[user_id] = {'status': status, 'time': now}
        return status
    except Exception as e:
        logger.error(f"Membership check error: {e}")
        return False

async def membership_required(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user_id = update.effective_user.id
    if await check_membership(user_id, context):
        return True
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 عضویت در کانال", url=f"https://t.me/{MAIN_CHANNEL[1:]}")],
        [InlineKeyboardButton("✅ عضویت یافتم", callback_data="check_membership")]
    ])
    msg = f"🔒 برای استفاده از ربات ابتدا در کانال اصلی ما عضو شوید:\n\n{MAIN_CHANNEL}\n\nپس از عضویت روی دکمه زیر کلیک کنید."
    if update.message:
        await update.message.reply_text(msg, reply_markup=keyboard)
    else:
        await update.callback_query.answer()
        await update.callback_query.message.reply_text(msg, reply_markup=keyboard)
    return False

async def check_membership_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    if await check_membership(user_id, context):
        user = query.from_user
        existing = await get_user(user_id)
        if not existing:
            await register_user(user_id, user.username or "", user.full_name or "کاربر")
        is_admin_user = await is_admin(user_id)
        try:
            await query.message.delete()
        except:
            pass
        await context.bot.send_message(user_id, "✅ عضویت شما تأیید شد!\n\nبه ربات خوش آمدید.",
                                       reply_markup=main_menu_keyboard(is_admin_user))
    else:
        await query.answer("❌ شما هنوز عضو کانال نشده‌اید! لطفاً ابتدا عضو شوید و سپس دکمه را بزنید.", show_alert=True)

# ============================================================
# ارسال به کانال‌ها
# ============================================================
async def send_to_channel(channel_id: int, text: str, parse_mode: str = "HTML", 
                          photo=None, caption=None, reply_markup=None):
    try:
        if photo:
            await bot_instance.bot.send_photo(chat_id=channel_id, photo=photo, caption=caption or text,
                                              parse_mode=parse_mode, reply_markup=reply_markup)
        else:
            await bot_instance.bot.send_message(chat_id=channel_id, text=text, parse_mode=parse_mode,
                                                reply_markup=reply_markup)
    except Exception as e:
        logger.error(f"Error sending to channel {channel_id}: {e}")

# ============================================================
# کیبوردها
# ============================================================
def main_menu_keyboard(is_admin_user=False):
    keyboard = [
        [KeyboardButton("🛍 خرید سرویس"), KeyboardButton("📦 سرویس های من")],
        [KeyboardButton("💳 کیف پول"), KeyboardButton("👤 پروفایل من")],
        [KeyboardButton("🎁 دعوت از دوستان"), KeyboardButton("🎫 پشتیبانی")],
        [KeyboardButton("📖 راهنما"), KeyboardButton("📞 ارتباط با ما")]
    ]
    if is_admin_user:
        keyboard.append([KeyboardButton("⚙️ پنل مدیریت")])
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def plans_keyboard(plans):
    keyboard = [[InlineKeyboardButton(f"{p['name']} | {p['traffic_gb']}GB | {p['price']:,} تومان",
                                      callback_data=f"buy_{p['id']}")] for p in plans]
    keyboard.append([InlineKeyboardButton("🔙 برگشت", callback_data="back_main")])
    return InlineKeyboardMarkup(keyboard)

def payment_keyboard(order_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ پرداخت کردم", callback_data=f"paid_{order_id}")],
        [InlineKeyboardButton("❌ انصراف", callback_data=f"cncl_{order_id}")]
    ])

def admin_order_keyboard(order_id, user_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ تایید", callback_data=f"apprv_{order_id}"),
         InlineKeyboardButton("❌ رد", callback_data=f"reject_{order_id}")],
        [InlineKeyboardButton("📤 ارسال کانفیگ", callback_data=f"sndcfg_{order_id}_{user_id}")]
    ])

def admin_panel_keyboard():
    keyboard = [
        [InlineKeyboardButton("📊 آمار ربات", callback_data="adm_stats")],
        [InlineKeyboardButton("📋 سفارشات در انتظار", callback_data="adm_pending")],
        [InlineKeyboardButton("👥 لیست کاربران", callback_data="adm_users")],
        [InlineKeyboardButton("📢 پیام همگانی", callback_data="adm_broadcast")],
        [InlineKeyboardButton("📦 مدیریت پلن ها", callback_data="adm_plans")],
        [InlineKeyboardButton("⚙️ تنظیمات کارت", callback_data="adm_card_settings")],
        [InlineKeyboardButton("⭐ آمار امتیازات", callback_data="adm_ratings")],
        [InlineKeyboardButton("👥 مدیریت ادمین‌ها", callback_data="adm_manage_admins")],
        [InlineKeyboardButton("🔌 وضعیت ربات", callback_data="adm_bot_status")],
        [InlineKeyboardButton("🛒 وضعیت فروش", callback_data="adm_shop_status")],
    ]
    return InlineKeyboardMarkup(keyboard)

def admin_card_settings_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💳 تغییر شماره کارت", callback_data="edit_card_number")],
        [InlineKeyboardButton("👤 تغییر صاحب حساب", callback_data="edit_card_owner")],
        [InlineKeyboardButton("🔙 برگشت", callback_data="adm_back")]
    ])

def admin_broadcast_filter_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 همه کاربران", callback_data="broadcast_all")],
        [InlineKeyboardButton("✅ کاربران فعال", callback_data="broadcast_active")],
        [InlineKeyboardButton("❌ کاربران غیرفعال", callback_data="broadcast_inactive")],
        [InlineKeyboardButton("🔙 برگشت", callback_data="adm_back")]
    ])

def admin_plans_manage_keyboard(plans):
    keyboard = []
    for plan in plans:
        status = "✅" if plan['is_active'] else "❌"
        keyboard.append([InlineKeyboardButton(f"{status} {plan['name']} - {plan['price']:,} تومان ({plan['traffic_gb']}GB)",
                                              callback_data=f"viewplan_{plan['id']}")])
    keyboard.append([InlineKeyboardButton("➕ افزودن پلن جدید", callback_data="add_new_plan"),
                     InlineKeyboardButton("🔙 برگشت", callback_data="adm_back")])
    return InlineKeyboardMarkup(keyboard)

def plan_edit_keyboard(plan_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️ ویرایش نام", callback_data=f"edit_name_{plan_id}")],
        [InlineKeyboardButton("📊 ویرایش ترافیک", callback_data=f"edit_traffic_{plan_id}")],
        [InlineKeyboardButton("💰 ویرایش قیمت", callback_data=f"edit_price_{plan_id}")],
        [InlineKeyboardButton("📝 ویرایش توضیحات", callback_data=f"edit_desc_{plan_id}")],
        [InlineKeyboardButton("🔄 فعال/غیرفعال", callback_data=f"toggle_plan_{plan_id}")],
        [InlineKeyboardButton("🗑 حذف پلن", callback_data=f"delete_plan_{plan_id}")],
        [InlineKeyboardButton("🔙 برگشت به لیست", callback_data="adm_plans")]
    ])

def admin_manage_admins_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ افزودن ادمین", callback_data="add_admin")],
        [InlineKeyboardButton("➖ حذف ادمین", callback_data="remove_admin")],
        [InlineKeyboardButton("📋 لیست ادمین‌ها", callback_data="list_admins")],
        [InlineKeyboardButton("🔙 برگشت", callback_data="adm_back")]
    ])

def admin_bot_status_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🟢 فعال کردن ربات", callback_data="bot_on")],
        [InlineKeyboardButton("🔴 غیرفعال کردن ربات", callback_data="bot_off")],
        [InlineKeyboardButton("🔙 برگشت", callback_data="adm_back")]
    ])

def admin_shop_status_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🟢 باز کردن فروش", callback_data="shop_on")],
        [InlineKeyboardButton("🔴 بستن فروش", callback_data="shop_off")],
        [InlineKeyboardButton("🔙 برگشت", callback_data="adm_back")]
    ])

# ============================================================
# هندلر استارت
# ============================================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    args = context.args
    if not await is_admin(user.id):
        if not await is_bot_active():
            await update.message.reply_text("🔴 ربات در حال بروزرسانی است. لطفاً چند دقیقه دیگر مراجعه کنید.")
            return
    if not await membership_required(update, context):
        return

    referred_by = None
    if args:
        ref_code = args[0]
        row = await db.fetchone("SELECT user_id FROM users WHERE referral_code = ?", (ref_code,))
        if row and row[0] != user.id:
            referred_by = row[0]

    existing = await get_user(user.id)
    if not existing:
        await register_user(user.id, user.username or "", user.full_name or "کاربر", referred_by)
        if referred_by:
            await db.execute("UPDATE users SET balance = balance + 5000 WHERE user_id = ?", (referred_by,))
            await db.execute("INSERT INTO transactions (user_id, amount, type, description, created_at) VALUES (?, 5000, 'referral', 'پاداش دعوت دوست', ?)",
                             (referred_by, datetime.now().isoformat()))
            try:
                await context.bot.send_message(referred_by, "🎉 یک نفر با لینک دعوت شما وارد ربات شد!\n💰 5,000 تومان به کیف پول شما اضافه شد.")
            except:
                pass

    is_admin_user = await is_admin(user.id)
    welcome_text = f"🌟 به ربات فروش فیلترشکن خوش آمدید!\n\nسلام {user.first_name} عزیز 👋\n\n🚀 با ما از هر جای دنیا به اینترنت آزاد دسترسی داشته باشید!\n\n✨ مزایای ما:\n• سرعت بسیار بالا\n• سرورهای اختصاصی\n• پشتیبانی 24 ساعته\n• اتصال همزمان چند دستگاه\n\nاز منوی زیر استفاده کنید 👇"
    await update.message.reply_text(welcome_text, reply_markup=main_menu_keyboard(is_admin_user))

# ============================================================
# هندلر متن اصلی
# ============================================================
async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    is_admin_user = await is_admin(user_id)
    if not is_admin_user and not await is_bot_active():
        await update.message.reply_text("🔴 ربات در حال بروزرسانی است. لطفاً چند دقیقه دیگر مراجعه کنید.")
        return
    if not await membership_required(update, context):
        return
    context.user_data['membership_passed'] = True

    text = update.message.text
    state = context.user_data.get('state')

    # هندلرهای state
    if state == 'waiting_payment_proof':
        await handle_payment_proof(update, context)
        return
    elif state == 'waiting_charge_proof':
        await handle_charge_proof(update, context)
        return
    elif state == 'waiting_ticket':
        await handle_ticket_message(update, context)
        return
    elif state == 'adm_waiting_config' and is_admin_user:
        await admin_handle_config(update, context)
        return
    elif state == 'adm_broadcast' and is_admin_user:
        await admin_handle_broadcast(update, context)
        return
    elif state == 'adm_reply_ticket' and is_admin_user:
        await handle_admin_reply(update, context)
        return
    elif state and state.startswith('edit_plan_') and is_admin_user:
        await handle_plan_edit_input(update, context)
        return
    elif state == 'adding_new_plan' and is_admin_user:
        await handle_add_new_plan(update, context)
        return
    elif state == 'adm_edit_card_number' and is_admin_user:
        await update_card_settings(card_number=text)
        await update.message.reply_text(f"✅ شماره کارت به {text} تغییر کرد.", reply_markup=admin_panel_keyboard())
        context.user_data['state'] = None
        return
    elif state == 'adm_edit_card_owner' and is_admin_user:
        await update_card_settings(card_owner=text)
        await update.message.reply_text(f"✅ صاحب حساب به {text} تغییر کرد.", reply_markup=admin_panel_keyboard())
        context.user_data['state'] = None
        return
    elif state == 'adm_add_admin' and is_admin_user:
        try:
            new_id = int(text.strip())
            await add_admin(new_id, user_id)
            await update.message.reply_text(f"✅ کاربر {new_id} به ادمین‌ها اضافه شد.")
        except:
            await update.message.reply_text("❌ لطفاً یک آیدی عددی معتبر وارد کنید.")
        context.user_data['state'] = None
        return
    elif state == 'adm_remove_admin' and is_admin_user:
        try:
            rem_id = int(text.strip())
            if rem_id in PRIMARY_ADMIN_IDS:
                await update.message.reply_text("❌ نمی‌توانید ادمین اصلی را حذف کنید.")
            else:
                await remove_admin(rem_id)
                await update.message.reply_text(f"✅ ادمین {rem_id} حذف شد.")
        except:
            await update.message.reply_text("❌ لطفاً یک آیدی عددی معتبر وارد کنید.")
        context.user_data['state'] = None
        return
    elif state == 'waiting_custom_amount':
        await handle_custom_amount(update, context)
        return
    elif state == 'adm_manual_charge_user' and is_admin_user:
        await handle_manual_charge_amount(update, context)
        return

    # منوی اصلی
    menu_handlers = {
        "🛍 خرید سرویس": show_plans,
        "📦 سرویس های من": show_my_services,
        "💳 کیف پول": show_wallet,
        "👤 پروفایل من": show_profile,
        "🎁 دعوت از دوستان": show_referral,
        "🎫 پشتیبانی": show_support,
        "📖 راهنما": show_guide,
        "📞 ارتباط با ما": show_contact,
        "⚙️ پنل مدیریت": admin_panel,
    }
    handler = menu_handlers.get(text)
    if handler:
        await handler(update, context)

# ============================================================
# خرید سرویس
# ============================================================
async def show_plans(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not await is_admin(user_id) and not await is_shop_open():
        await update.message.reply_text("🛑 فروش فروشگاه موقتاً متوقف شده است. لطفاً بعداً اقدام کنید.")
        return
    plans = await get_all_plans()
    await update.message.reply_text("🛍 پلن های موجود\n\nیکی از پلن های زیر را انتخاب کنید:", reply_markup=plans_keyboard(plans))

async def cb_plan_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    if not await is_admin(user_id) and not await is_shop_open():
        await query.edit_message_text("🛑 فروش فروشگاه موقتاً متوقف شده است.")
        return
    plan_id = int(query.data.split('_')[1])
    plan = await get_plan(plan_id)
    if not plan:
        await query.edit_message_text("❌ پلن یافت نشد!")
        return
    text = f"📦 {plan['name']}\n\n📊 ترافیک: {plan['traffic_gb']} گیگابایت\n💰 قیمت: {plan['price']:,} تومان\n\n📝 {plan['description']}\n\nروش پرداخت را انتخاب کنید:"
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("💳 پرداخت کارت", callback_data=f"cbuy_{plan_id}")],
        [InlineKeyboardButton("👛 پرداخت از کیف پول", callback_data=f"wbuy_{plan_id}")],
        [InlineKeyboardButton("🔙 برگشت", callback_data="back_plans")]
    ])
    await query.edit_message_text(text, reply_markup=keyboard)

async def cb_confirm_buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    if not await is_admin(user_id) and not await is_shop_open():
        await query.edit_message_text("🛑 فروش فروشگاه موقتاً متوقف شده است.")
        return
    plan_id = int(query.data.split('_')[1])
    plan = await get_plan(plan_id)
    order_id = await create_order(user_id, plan_id, plan['price'])
    text = (f"💳 اطلاعات پرداخت\n\n📦 پلن: {plan['name']}\n💰 مبلغ: {plan['price']:,} تومان\n🔖 شماره سفارش: #{order_id}\n\n"
            f"💳 شماره کارت:\n{CARD_NUMBER}\n\n👤 به نام: {CARD_OWNER}\n\n━━━━━━━━━━━━━━━━\n"
            f"📌 مراحل پرداخت:\n1 - مبلغ را به کارت بالا واریز کنید\n2 - روی پرداخت کردم بزنید\n"
            f"3 - عکس رسید را ارسال کنید\n4 - تا تایید ادمین صبر کنید\n━━━━━━━━━━━━━━━━\n\n⚠️ توجه: دقیقا همین مبلغ را واریز کنید")
    await query.edit_message_text(text, reply_markup=payment_keyboard(order_id))

async def cb_wallet_buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    if not await is_admin(user_id) and not await is_shop_open():
        await query.edit_message_text("🛑 فروش فروشگاه موقتاً متوقف شده است.")
        return
    plan_id = int(query.data.split('_')[1])
    plan = await get_plan(plan_id)
    user = await get_user(user_id)
    if user['balance'] < plan['price']:
        shortage = plan['price'] - user['balance']
        await query.answer(f"موجودی کافی نیست! کسری: {shortage:,} تومان", show_alert=True)
        return
    order_id = await create_order(user_id, plan_id, plan['price'])
    await db.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (plan['price'], user_id))
    await db.execute("UPDATE orders SET status = 'waiting_confirm' WHERE id = ?", (order_id,))
    await db.execute("INSERT INTO transactions (user_id, amount, type, description, created_at) VALUES (?, ?, 'purchase', ?, ?)",
                     (user_id, -plan['price'], f"خرید پلن {plan['name']}", datetime.now().isoformat()))
    await query.edit_message_text(f"✅ پرداخت از کیف پول موفق!\n\n🔖 سفارش #{order_id} ثبت شد.\n⏳ کانفیگ به زودی ارسال می شود.")
    admins = await get_all_admins()
    tasks = []
    for admin_id in admins:
        tasks.append(context.bot.send_message(admin_id,
            f"🔔 سفارش جدید (کیف پول)\n\n👤 کاربر: {query.from_user.full_name}\n🆔 آیدی: {user_id}\n"
            f"📦 پلن: {plan['name']}\n💰 مبلغ: {plan['price']:,} تومان\n🔖 سفارش: #{order_id}",
            reply_markup=admin_order_keyboard(order_id, user_id)))
    await asyncio.gather(*tasks, return_exceptions=True)

async def cb_paid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    order_id = int(query.data.split('_')[1])
    order = await get_order(order_id)
    if not order or order['user_id'] != query.from_user.id:
        await query.answer("خطا!", show_alert=True)
        return
    context.user_data['pending_order_id'] = order_id
    context.user_data['state'] = 'waiting_payment_proof'
    await query.edit_message_text("📸 ارسال رسید پرداخت\n\nلطفا عکس رسید پرداخت یا شناسه تراکنش را ارسال کنید:")

async def handle_payment_proof(update: Update, context: ContextTypes.DEFAULT_TYPE):
    order_id = context.user_data.get('pending_order_id')
    user_id = update.effective_user.id
    if not order_id:
        context.user_data['state'] = None
        return
    order = await get_order(order_id)
    if not order or order['user_id'] != user_id:
        context.user_data['state'] = None
        return
    plan = await get_plan(order['plan_id'])
    proof_text = ""
    is_photo = False
    photo_file_id = None
    if update.message.photo:
        photo = update.message.photo[-1]
        photo_file_id = photo.file_id
        proof_text = f"photo:{photo_file_id}"
        is_photo = True
    elif update.message.text:
        proof_text = update.message.text
    elif update.message.document:
        proof_text = f"doc:{update.message.document.file_id}"
    await db.execute("UPDATE orders SET status='waiting_confirm', payment_proof=?, updated_at=? WHERE id=?",
                     (proof_text, datetime.now().isoformat(), order_id))
    context.user_data['state'] = None
    context.user_data['pending_order_id'] = None
    is_admin_user = await is_admin(user_id)
    await update.message.reply_text(
        f"✅ رسید شما دریافت شد!\n\n🔖 شماره سفارش: #{order_id}\n📦 پلن: {plan['name']}\n⏳ در حال بررسی توسط ادمین...\n\n📲 کانفیگ پس از تایید ارسال می شود.",
        reply_markup=main_menu_keyboard(is_admin_user)
    )
    msg_text = (f"🔔 سفارش جدید در انتظار تایید\n\n👤 کاربر: {update.effective_user.full_name}\n🆔 آیدی: {user_id}\n"
                f"📦 پلن: {plan['name']}\n💰 مبلغ: {order['amount']:,} تومان\n🔖 سفارش: #{order_id}")
    tasks = []
    if is_photo:
        tasks.append(send_to_channel(CHANNEL_RECEIPTS, msg_text, photo=photo_file_id, caption=msg_text))
    else:
        tasks.append(send_to_channel(CHANNEL_RECEIPTS, msg_text + f"\n\n📝 رسید: {proof_text}"))
    admins = await get_all_admins()
    for admin_id in admins:
        if is_photo:
            tasks.append(context.bot.send_photo(admin_id, photo_file_id, caption=msg_text,
                                                reply_markup=admin_order_keyboard(order_id, user_id)))
        else:
            tasks.append(context.bot.send_message(admin_id, msg_text + f"\n\n📝 رسید: {proof_text}",
                                                  reply_markup=admin_order_keyboard(order_id, user_id)))
    await asyncio.gather(*tasks, return_exceptions=True)

async def cb_cancel_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    order_id = int(query.data.split('_')[1])
    await db.execute("UPDATE orders SET status='cancelled' WHERE id=?", (order_id,))
    context.user_data['state'] = None
    context.user_data['pending_order_id'] = None
    await query.edit_message_text("❌ سفارش لغو شد.")

# ============================================================
# سرویس های من و دریافت کانفیگ
# ============================================================
async def show_my_services(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    subs = await get_user_subscriptions(user_id)
    if not subs:
        await update.message.reply_text("📦 سرویس های من\n\nشما هنوز سرویس فعالی ندارید.\nبرای خرید روی 🛍 خرید سرویس بزنید.")
        return
    text = "📦 سرویس های فعال شما:\n\n"
    keyboard = []
    for i, sub in enumerate(subs, 1):
        end_date = datetime.fromisoformat(sub['end_date'])
        remaining = max(0, (end_date - datetime.now()).days)
        text += f"━━━━━━━━━━━━━━━\n{i}. {sub['plan_name']}\n📅 انقضا: {end_date.strftime('%Y/%m/%d')}\n⏳ {remaining} روز مانده\n📊 ترافیک: {sub['traffic_gb']}GB\n{'✅ کانفیگ فعال' if sub['config_text'] else '⏳ در انتظار کانفیگ'}\n\n"
        if sub['config_text']:
            keyboard.append([InlineKeyboardButton(f"📋 دریافت کانفیگ - {sub['plan_name']}", callback_data=f"gcfg_{sub['id']}")])
    await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None)

async def cb_get_config(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    sub_id = int(query.data.split('_')[1])
    user_id = query.from_user.id
    sub = await db.fetchone("SELECT * FROM subscriptions WHERE id = ? AND user_id = ?", (sub_id, user_id))
    if not sub:
        await query.answer("سرویس یافت نشد!", show_alert=True)
        return
    if sub['config_text']:
        await query.message.reply_text(f"📋 کانفیگ سرویس شما:\n\n`{sub['config_text']}`\n\n📲 این متن را کپی کرده و در اپلیکیشن وارد کنید.", parse_mode='Markdown')
    else:
        await query.answer("کانفیگ هنوز ارسال نشده!", show_alert=True)

# ============================================================
# کیف پول و شارژ
# ============================================================
async def show_wallet(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = await get_user(user_id)
    trans = await db.fetchall("SELECT * FROM transactions WHERE user_id=? ORDER BY created_at DESC LIMIT 5", (user_id,))
    text = f"💳 کیف پول من\n\n💰 موجودی: {user['balance']:,.0f} تومان\n\n━━━━━━━━━━━━━━━\n📋 آخرین تراکنش ها:\n"
    if trans:
        for t in trans:
            sign = "+" if t['amount'] > 0 else ""
            text += f"\n{sign}{t['amount']:,.0f} تومان - {t['description']}"
    else:
        text += "\nتراکنشی یافت نشد."
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("➕ افزایش موجودی", callback_data="add_balance")]])
    await update.message.reply_text(text, reply_markup=keyboard)

async def cb_add_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    plans = await get_all_plans()
    amounts = [10000, 25000, 50000, 100000, 200000]
    keyboard = [[InlineKeyboardButton(f"{amount:,} تومان", callback_data=f"chrg_{amount}")] for amount in amounts]
    for plan in plans[:4]:
        keyboard.append([InlineKeyboardButton(f"💰 {plan['name']} - {plan['price']:,} تومان", callback_data=f"chrg_{plan['price']}")])
    keyboard.append([InlineKeyboardButton("✏️ مبلغ دلخواه", callback_data="custom_amount")])
    keyboard.append([InlineKeyboardButton("🔙 برگشت", callback_data="back_wallet")])
    await query.edit_message_text(
        "💳 افزایش موجودی\n\nمبلغ مورد نظر را انتخاب کنید یا دکمه مبلغ دلخواه را بزنید:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def cb_custom_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data['state'] = 'waiting_custom_amount'
    await query.edit_message_text(
        "💰 شارژ با مبلغ دلخواه\n\nلطفاً مبلغ مورد نظر (به تومان) را وارد کنید:\n\n"
        "مثال: 75000\n\nبرای لغو /cancel را بزنید."
    )

async def handle_custom_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.strip()
    if text.lower() == '/cancel':
        context.user_data['state'] = None
        await update.message.reply_text("❌ عملیات شارژ لغو شد.")
        return
    try:
        amount = int(text)
        if amount < 1000:
            await update.message.reply_text("❌ حداقل مبلغ شارژ 1,000 تومان است.")
            return
        if amount > 5000000:
            await update.message.reply_text("❌ حداکثر مبلغ شارژ 5,000,000 تومان است.")
            return
    except ValueError:
        await update.message.reply_text("❌ لطفاً یک عدد معتبر وارد کنید.")
        return
    order_id = await create_order(user_id, 0, amount)
    await db.execute("UPDATE orders SET status='charge_pending' WHERE id=?", (order_id,))
    context.user_data['pending_order_id'] = order_id
    context.user_data['charge_amount'] = amount
    context.user_data['state'] = 'waiting_charge_proof'
    await update.message.reply_text(
        f"💳 شارژ کیف پول\n\n💰 مبلغ: {amount:,} تومان\n\n"
        f"شماره کارت:\n{CARD_NUMBER}\nبه نام: {CARD_OWNER}\n\n"
        f"بعد از پرداخت، عکس رسید یا شناسه تراکنش را ارسال کنید."
    )

async def cb_charge_wallet(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    amount = int(query.data.split('_')[1])
    user_id = query.from_user.id
    order_id = await create_order(user_id, 0, amount)
    await db.execute("UPDATE orders SET status='charge_pending' WHERE id=?", (order_id,))
    context.user_data['pending_order_id'] = order_id
    context.user_data['charge_amount'] = amount
    context.user_data['state'] = 'waiting_charge_proof'
    await query.edit_message_text(
        f"💳 شارژ کیف پول\n\n💰 مبلغ: {amount:,} تومان\n\nشماره کارت:\n{CARD_NUMBER}\nبه نام: {CARD_OWNER}\n\n"
        f"بعد از پرداخت، عکس رسید یا شناسه تراکنش را ارسال کنید."
    )

async def handle_charge_proof(update: Update, context: ContextTypes.DEFAULT_TYPE):
    order_id = context.user_data.get('pending_order_id')
    amount = context.user_data.get('charge_amount', 0)
    user_id = update.effective_user.id
    proof_text = ""
    is_photo = False
    photo_file_id = None
    if update.message.photo:
        photo = update.message.photo[-1]
        photo_file_id = photo.file_id
        proof_text = f"photo:{photo_file_id}"
        is_photo = True
    elif update.message.text:
        proof_text = update.message.text
    await db.execute("UPDATE orders SET payment_proof=?, status='charge_confirm', updated_at=? WHERE id=?",
                     (proof_text, datetime.now().isoformat(), order_id))
    context.user_data['state'] = None
    context.user_data['pending_order_id'] = None
    is_admin_user = await is_admin(user_id)
    await update.message.reply_text(
        f"✅ رسید شارژ دریافت شد!\n\n💰 مبلغ: {amount:,} تومان\n🔖 شماره درخواست: #{order_id}\n⏳ پس از تایید ادمین موجودی شما شارژ می شود.",
        reply_markup=main_menu_keyboard(is_admin_user)
    )
    msg = f"💳 درخواست شارژ کیف پول\n\n👤 کاربر: {update.effective_user.full_name}\n🆔 آیدی: {user_id}\n💰 مبلغ: {amount:,} تومان\n🔖 #{order_id}"
    tasks = []
    if is_photo:
        tasks.append(send_to_channel(CHANNEL_RECEIPTS, msg, photo=photo_file_id, caption=msg))
    else:
        tasks.append(send_to_channel(CHANNEL_RECEIPTS, msg + f"\n📝 رسید: {proof_text}"))
    charge_kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ تایید شارژ", callback_data=f"apprv_chrg_{order_id}_{user_id}_{amount}"),
         InlineKeyboardButton("❌ رد", callback_data=f"reject_chrg_{order_id}_{user_id}")]
    ])
    msg_admin = f"💳 درخواست شارژ کیف پول\n\n👤 کاربر: {update.effective_user.full_name}\n🆔 آیدی: {user_id}\n💰 مبلغ: {amount:,} تومان\n🔖 #{order_id}"
    admins = await get_all_admins()
    for admin_id in admins:
        if is_photo:
            tasks.append(context.bot.send_photo(admin_id, photo_file_id, caption=msg_admin, reply_markup=charge_kb))
        else:
            tasks.append(context.bot.send_message(admin_id, msg_admin + f"\n📝 رسید: {proof_text}", reply_markup=charge_kb))
    await asyncio.gather(*tasks, return_exceptions=True)

# ============================================================
# پروفایل
# ============================================================
async def show_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    tg_user = update.effective_user
    user = await get_user(user_id)
    if not user:
        await register_user(user_id, tg_user.username or "", tg_user.full_name or "کاربر")
        user = await get_user(user_id)
    ref_count = (await db.fetchone("SELECT COUNT(*) FROM users WHERE referred_by = ?", (user_id,)))[0]
    order_count = (await db.fetchone("SELECT COUNT(*) FROM orders WHERE user_id=? AND status='confirmed'", (user_id,)))[0]
    joined_str = datetime.fromisoformat(user['joined_at']).strftime('%Y/%m/%d') if user['joined_at'] else "نامشخص"
    username_display = f"@{tg_user.username}" if tg_user.username else "ندارد"
    text = (f"👤 پروفایل من\n\n🆔 آیدی: {user_id}\n👤 نام: {tg_user.full_name}\n📱 یوزرنیم: {username_display}\n\n"
            f"💰 موجودی: {user['balance']:,.0f} تومان\n📦 تعداد خریدها: {order_count} عدد\n👥 دعوت شدگان: {ref_count} نفر\n"
            f"📅 تاریخ عضویت: {joined_str}\n\n🔗 کد دعوت: {user['referral_code']}")
    await update.message.reply_text(text)

# ============================================================
# دعوت از دوستان
# ============================================================
async def show_referral(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = await get_user(user_id)
    if not user:
        await register_user(user_id, update.effective_user.username or "", update.effective_user.full_name or "کاربر")
        user = await get_user(user_id)
    bot_me = await context.bot.get_me()
    ref_link = f"https://t.me/{bot_me.username}?start={user['referral_code']}"
    ref_count = (await db.fetchone("SELECT COUNT(*) FROM users WHERE referred_by = ?", (user_id,)))[0]
    text = (f"🎁 برنامه دعوت از دوستان\n\n💰 به ازای هر دوستی که دعوت کنید:\n5,000 تومان به کیف پول شما اضافه می شود!\n\n"
            f"👥 دوستان دعوت شده: {ref_count} نفر\n💵 درآمد رفرال: {ref_count * 5000:,} تومان\n\n"
            f"🔗 لینک اختصاصی شما:\n{ref_link}\n\n📤 این لینک را برای دوستانتان بفرستید!")
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("📤 اشتراک گذاری لینک", url=f"https://t.me/share/url?url={ref_link}")]])
    await update.message.reply_text(text, reply_markup=keyboard)

# ============================================================
# پشتیبانی
# ============================================================
async def show_support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📝 ارسال تیکت", callback_data="new_ticket")],
        [InlineKeyboardButton("📋 تیکت های من", callback_data="my_tickets")]
    ])
    if update.message:
        await update.message.reply_text("🎫 پشتیبانی\n\nچطور می توانیم کمکتان کنیم؟", reply_markup=keyboard)
    else:
        await update.callback_query.edit_message_text("🎫 پشتیبانی\n\nچطور می توانیم کمکتان کنیم؟", reply_markup=keyboard)

async def cb_new_ticket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data['state'] = 'waiting_ticket'
    await query.edit_message_text("📝 تیکت جدید\n\nمشکل یا سوال خود را بنویسید.\nسعی کنید کامل و واضح توضیح دهید:")

async def cb_my_tickets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    tickets = await db.fetchall("SELECT * FROM tickets WHERE user_id=? ORDER BY created_at DESC LIMIT 5", (user_id,))
    if not tickets:
        await query.edit_message_text("📋 تیکت های من\n\nهیچ تیکتی ندارید.",
                                      reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 برگشت", callback_data="back_support")]]))
        return
    text = "📋 تیکت های من:\n\n"
    for t in tickets:
        status_emoji = {"open": "🟡", "answered": "✅", "closed": "🔴"}.get(t['status'], "⚪")
        text += f"{status_emoji} تیکت #{t['id']}\n📝 {t['message'][:50]}...\n"
        if t['admin_reply']:
            text += f"💬 پاسخ: {t['admin_reply'][:50]}...\n"
        text += "\n"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 برگشت", callback_data="back_support")]]))

async def handle_ticket_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    message = update.message.text
    cur = await db.execute("INSERT INTO tickets (user_id, subject, message, created_at) VALUES (?, ?, ?, ?)",
                           (user_id, "سوال عمومی", message, datetime.now().isoformat()))
    ticket_id = cur.lastrowid
    context.user_data['state'] = None
    is_admin_user = await is_admin(user_id)
    await update.message.reply_text(f"✅ تیکت شما ارسال شد!\n\n🔖 شماره تیکت: #{ticket_id}\n⏳ پاسخ به زودی ارسال می شود.",
                                    reply_markup=main_menu_keyboard(is_admin_user))
    admins = await get_all_admins()
    tasks = []
    for admin_id in admins:
        tasks.append(context.bot.send_message(admin_id,
            f"🎫 تیکت جدید #{ticket_id}\n\n👤 کاربر: {update.effective_user.full_name}\n🆔 آیدی: {user_id}\n\n💬 پیام:\n{message}",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(f"✏️ پاسخ به تیکت #{ticket_id}", callback_data=f"reptkt_{ticket_id}_{user_id}")]])))
    await asyncio.gather(*tasks, return_exceptions=True)

# ============================================================
# راهنما و ارتباط با ما
# ============================================================
async def show_guide(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = ("📖 راهنمای استفاده\n\n━━━━━━━━━━━━━━━\n📱 اپلیکیشن های پیشنهادی:\n\n"
            "🤖 اندروید:\n• V2rayNG\n• Hiddify\n• NekoBox\n\n🍎 iOS:\n• Streisand\n• Shadowrocket\n• V2Box\n\n"
            "💻 ویندوز:\n• V2rayN\n• Hiddify\n\n━━━━━━━━━━━━━━━\n🔧 نحوه اتصال:\n\n"
            "1 - اپلیکیشن را نصب کنید\n2 - کانفیگ دریافتی را کپی کنید\n3 - در اپ روی + بزنید\n"
            "4 - گزینه Import را انتخاب کنید\n5 - کانفیگ را Paste کنید\n6 - Connect کنید\n\n"
            "━━━━━━━━━━━━━━━\nمشکل دارید؟ از بخش 🎫 پشتیبانی کمک بگیرید.")
    await update.message.reply_text(text)

async def show_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = ("📞 ارتباط با ما\n\n👨‍💼 ادمین: @Nademi_85\n📢 کانال: @kodisavpn\n\n⏰ ساعات پاسخگویی:\nشنبه تا پنجشنبه: 10 صبح تا 11 شب")
    await update.message.reply_text(text)

# ============================================================
# پنل ادمین
# ============================================================
async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not await is_admin(user_id):
        await update.message.reply_text("❌ دسترسی ندارید!")
        return
    await update.message.reply_text("⚙️ پنل مدیریت", reply_markup=admin_panel_keyboard())

async def cb_admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    stats = await get_stats()
    avg_rating, rating_count = await get_admin_rating_stats()
    bot_active = "🟢 فعال" if await is_bot_active() else "🔴 غیرفعال"
    shop_open = "🟢 باز" if await is_shop_open() else "🔴 بسته"
    text = (f"📊 آمار ربات\n\n👥 کل کاربران: {stats['total_users']:,}\n✅ سفارشات تایید شده: {stats['total_orders']:,}\n"
            f"⏳ در انتظار تایید: {stats['pending_orders']}\n💚 اشتراک های فعال: {stats['active_subs']}\n"
            f"💰 درآمد کل: {stats['total_revenue']:,.0f} تومان\n⭐ میانگین امتیاز: {avg_rating} از {rating_count} نظر\n\n"
            f"🔌 وضعیت ربات: {bot_active}\n🛒 وضعیت فروش: {shop_open}")
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 بروزرسانی", callback_data="adm_stats")],
        [InlineKeyboardButton("🔙 برگشت", callback_data="adm_back")]
    ]))
    asyncio.create_task(send_to_channel(CHANNEL_MANAGEMENT, f"📊 <b>گزارش آماری</b>\n\n👥 کل کاربران: {stats['total_users']:,}\n💰 درآمد کل: {stats['total_revenue']:,.0f} تومان\n⏳ سفارشات در انتظار: {stats['pending_orders']}\n📅 {datetime.now().strftime('%Y/%m/%d %H:%M:%S')}"))

async def cb_admin_pending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    orders = await get_pending_orders()
    if not orders:
        await query.edit_message_text("✅ هیچ سفارش در انتظاری وجود ندارد!",
                                      reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 برگشت", callback_data="adm_back")]]))
        return
    await query.edit_message_text(f"📋 {len(orders)} سفارش در انتظار تایید:")
    for order in orders:
        uname = order['username'] or "ندارد"
        text = (f"🔖 سفارش #{order['id']}\n👤 {order['full_name']} | @{uname}\n📦 {order['plan_name']}\n💰 {order['amount']:,} تومان\n📅 {str(order['created_at'])[:10]}")
        await query.message.reply_text(text, reply_markup=admin_order_keyboard(order['id'], order['user_id']))

async def cb_admin_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    users = await get_all_users()
    if not users:
        await query.edit_message_text("❌ هیچ کاربری یافت نشد.")
        return
    keyboard = []
    for user in users[:30]:
        uname = user['username'] or "ندارد"
        keyboard.append([InlineKeyboardButton(f"👤 {user['full_name']} | @{uname} | {user['user_id']}",
                                              callback_data=f"manual_charge_{user['user_id']}")])
    keyboard.append([InlineKeyboardButton("🔙 برگشت", callback_data="adm_back")])
    await query.edit_message_text(f"👥 لیست کاربران (کلیک روی هر کاربر برای شارژ دستی):\n\n{len(users)} کاربر در کل",
                                  reply_markup=InlineKeyboardMarkup(keyboard))

async def cb_manual_charge_select(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    user_id = int(query.data.split('_')[2])
    context.user_data['manual_charge_user_id'] = user_id
    context.user_data['state'] = 'adm_manual_charge_user'
    await query.edit_message_text(
        f"💰 شارژ دستی کاربر {user_id}\n\nلطفاً مبلغ مورد نظر را به تومان وارد کنید:\n"
        f"مثال: 50000\n\nبرای لغو /cancel را بزنید."
    )

async def handle_manual_charge_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not await is_admin(user_id): return
    target_user_id = context.user_data.get('manual_charge_user_id')
    if not target_user_id:
        await update.message.reply_text("❌ خطا! دوباره از لیست کاربران اقدام کنید.")
        context.user_data['state'] = None
        return
    text = update.message.text.strip()
    if text.lower() == '/cancel':
        context.user_data['state'] = None
        context.user_data.pop('manual_charge_user_id', None)
        await update.message.reply_text("❌ عملیات شارژ لغو شد.")
        return
    try:
        amount = int(text)
        if amount <= 0:
            await update.message.reply_text("❌ مبلغ باید مثبت باشد.")
            return
        if amount > 10000000:
            await update.message.reply_text("❌ حداکثر مبلغ 10,000,000 تومان است.")
            return
    except ValueError:
        await update.message.reply_text("❌ لطفاً یک عدد معتبر وارد کنید.")
        return
    # افزایش موجودی کاربر
    await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, target_user_id))
    await db.execute("INSERT INTO transactions (user_id, amount, type, description, created_at) VALUES (?, ?, 'manual_deposit', ?, ?)",
                     (target_user_id, amount, f"شارژ دستی توسط ادمین {user_id}", datetime.now().isoformat()))
    await update.message.reply_text(f"✅ مبلغ {amount:,} تومان با موفقیت به کیف پول کاربر {target_user_id} اضافه شد.",
                                    reply_markup=admin_panel_keyboard())
    # اطلاع به کاربر
    try:
        new_balance = (await get_user(target_user_id))['balance']
        await context.bot.send_message(target_user_id,
            f"💰 کیف پول شما توسط ادمین شارژ شد!\n\nمبلغ: {amount:,} تومان\nموجودی جدید: {new_balance:,} تومان")
    except:
        pass
    context.user_data['state'] = None
    context.user_data.pop('manual_charge_user_id', None)

# ============================================================
# مدیریت پلن‌ها
# ============================================================
async def cb_admin_plans(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    plans = await get_all_plans(admin=True)
    await query.edit_message_text("📦 مدیریت پلن ها\n\nروی هر پلن برای ویرایش یا حذف کلیک کنید:",
                                  reply_markup=admin_plans_manage_keyboard(plans))

async def cb_view_plan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    plan_id = int(query.data.split('_')[1])
    plan = await get_plan(plan_id)
    if not plan:
        await query.edit_message_text("❌ پلن یافت نشد!")
        return
    status_text = "فعال ✅" if plan['is_active'] else "غیرفعال ❌"
    text = (f"📦 <b>{plan['name']}</b>\n\n📊 ترافیک: {plan['traffic_gb']} گیگابایت\n💰 قیمت: {plan['price']:,} تومان\n"
            f"📝 توضیحات: {plan['description']}\n🔘 وضعیت: {status_text}\n\nاز دکمه‌های زیر برای ویرایش استفاده کنید:")
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=plan_edit_keyboard(plan_id))

async def cb_edit_plan_field(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    parts = query.data.split('_')
    field = parts[1]
    plan_id = int(parts[2])
    context.user_data[f'edit_plan_{field}'] = plan_id
    context.user_data['state'] = f'edit_plan_{field}_{plan_id}'
    field_names = {'name': 'نام جدید پلن را وارد کنید:', 'traffic': 'ترافیک جدید را به گیگابایت وارد کنید (فقط عدد):',
                   'price': 'قیمت جدید را به تومان وارد کنید (فقط عدد):', 'desc': 'توضیحات جدید را وارد کنید:'}
    await query.edit_message_text(f"✏️ {field_names.get(field, 'مقدار جدید را وارد کنید:')}\n\nبرای لغو /cancel را بزنید.")

async def handle_plan_edit_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update.effective_user.id): return
    text = update.message.text.strip()
    if text.lower() == '/cancel':
        context.user_data['state'] = None
        await update.message.reply_text("❌ عملیات لغو شد.")
        return
    state = context.user_data.get('state', '')
    if 'edit_plan_name' in state:
        plan_id = int(state.split('_')[3])
        plan = await get_plan(plan_id)
        if plan:
            await update_plan(plan_id, text, plan['traffic_gb'], plan['price'], plan['description'])
            await update.message.reply_text(f"✅ نام پلن به «{text}» تغییر کرد.")
    elif 'edit_plan_traffic' in state:
        plan_id = int(state.split('_')[3])
        try:
            traffic = int(text)
            plan = await get_plan(plan_id)
            if plan:
                await update_plan(plan_id, plan['name'], traffic, plan['price'], plan['description'])
                await update.message.reply_text(f"✅ ترافیک پلن به {traffic} گیگابایت تغییر کرد.")
        except ValueError:
            await update.message.reply_text("❌ لطفاً یک عدد معتبر وارد کنید!")
            return
    elif 'edit_plan_price' in state:
        plan_id = int(state.split('_')[3])
        try:
            price = int(text)
            plan = await get_plan(plan_id)
            if plan:
                await update_plan(plan_id, plan['name'], plan['traffic_gb'], price, plan['description'])
                await update.message.reply_text(f"✅ قیمت پلن به {price:,} تومان تغییر کرد.")
        except ValueError:
            await update.message.reply_text("❌ لطفاً یک عدد معتبر وارد کنید!")
            return
    elif 'edit_plan_desc' in state:
        plan_id = int(state.split('_')[3])
        plan = await get_plan(plan_id)
        if plan:
            await update_plan(plan_id, plan['name'], plan['traffic_gb'], plan['price'], text)
            await update.message.reply_text(f"✅ توضیحات پلن با موفقیت به‌روزرسانی شد.")
    context.user_data['state'] = None
    plans = await get_all_plans(admin=True)
    await update.message.reply_text("📦 مدیریت پلن ها", reply_markup=admin_plans_manage_keyboard(plans))

async def cb_toggle_plan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    plan_id = int(query.data.split('_')[2])
    await db.execute("UPDATE plans SET is_active = 1 - is_active WHERE id = ?", (plan_id,))
    await invalidate_plans_cache()
    plan = await get_plan(plan_id)
    status = "فعال" if plan['is_active'] else "غیرفعال"
    await query.answer(f"پلن {status} شد!")
    plans = await get_all_plans(admin=True)
    await query.edit_message_text("📦 مدیریت پلن ها\n\nروی هر پلن برای ویرایش یا حذف کلیک کنید:",
                                  reply_markup=admin_plans_manage_keyboard(plans))

async def cb_delete_plan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    plan_id = int(query.data.split('_')[2])
    plan = await get_plan(plan_id)
    if not plan:
        await query.edit_message_text("❌ پلن یافت نشد!")
        return
    result = await delete_plan(plan_id)
    if result:
        await query.answer(f"پلن {plan['name']} حذف شد!")
    else:
        await query.answer(f"پلن {plan['name']} غیرفعال شد (دلیل: وجود سفارش)", show_alert=True)
    plans = await get_all_plans(admin=True)
    await query.edit_message_text("📦 مدیریت پلن ها\n\nروی هر پلن برای ویرایش یا حذف کلیک کنید:",
                                  reply_markup=admin_plans_manage_keyboard(plans))

async def cb_add_new_plan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    context.user_data['state'] = 'adding_new_plan'
    context.user_data['new_plan'] = {}
    await query.edit_message_text("➕ افزودن پلن جدید\n\nلطفاً نام پلن را وارد کنید (مثال: پلن ویژه):\n\nبرای لغو /cancel را بزنید.")

async def handle_add_new_plan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update.effective_user.id): return
    text = update.message.text.strip()
    if text.lower() == '/cancel':
        context.user_data['state'] = None
        context.user_data.pop('new_plan', None)
        await update.message.reply_text("❌ افزودن پلن لغو شد.")
        return
    state = context.user_data.get('state', '')
    new_plan = context.user_data.get('new_plan', {})
    if state == 'adding_new_plan':
        new_plan['name'] = text
        context.user_data['new_plan'] = new_plan
        context.user_data['state'] = 'adding_new_plan_traffic'
        await update.message.reply_text(f"✅ نام: {text}\n\n📊 مقدار ترافیک را به گیگابایت وارد کنید (فقط عدد):")
    elif state == 'adding_new_plan_traffic':
        try:
            traffic = int(text)
            new_plan['traffic_gb'] = traffic
            context.user_data['new_plan'] = new_plan
            context.user_data['state'] = 'adding_new_plan_price'
            await update.message.reply_text(f"✅ ترافیک: {traffic} گیگابایت\n\n💰 قیمت را به تومان وارد کنید (فقط عدد):")
        except ValueError:
            await update.message.reply_text("❌ لطفاً یک عدد معتبر وارد کنید!")
    elif state == 'adding_new_plan_price':
        try:
            price = int(text)
            new_plan['price'] = price
            context.user_data['new_plan'] = new_plan
            context.user_data['state'] = 'adding_new_plan_desc'
            await update.message.reply_text(f"✅ قیمت: {price:,} تومان\n\n📝 توضیحات پلن را وارد کنید:")
        except ValueError:
            await update.message.reply_text("❌ لطفاً یک عدد معتبر وارد کنید!")
    elif state == 'adding_new_plan_desc':
        new_plan['description'] = text
        plan_id = await add_plan(new_plan['name'], new_plan['traffic_gb'], new_plan['price'], new_plan['description'])
        await update.message.reply_text(
            f"✅ پلن «{new_plan['name']}» با موفقیت اضافه شد!\n\n📊 ترافیک: {new_plan['traffic_gb']} GB\n"
            f"💰 قیمت: {new_plan['price']:,} تومان\n📝 توضیحات: {new_plan['description']}\n🆔 شناسه: #{plan_id}")
        context.user_data['state'] = None
        context.user_data.pop('new_plan', None)
        plans = await get_all_plans(admin=True)
        await update.message.reply_text("📦 مدیریت پلن ها", reply_markup=admin_plans_manage_keyboard(plans))

# ============================================================
# تنظیمات کارت
# ============================================================
async def cb_admin_card_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    await query.edit_message_text(
        f"⚙️ تنظیمات کارت\n\nشماره کارت فعلی: {CARD_NUMBER}\nصاحب حساب فعلی: {CARD_OWNER}\n\nچه چیزی را تغییر می‌دهید؟",
        reply_markup=admin_card_settings_keyboard()
    )

async def cb_edit_card_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    context.user_data['state'] = 'adm_edit_card_number'
    await query.edit_message_text("لطفاً شماره کارت جدید را وارد کنید (فقط اعداد):")

async def cb_edit_card_owner(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    context.user_data['state'] = 'adm_edit_card_owner'
    await query.edit_message_text("لطفاً نام صاحب حساب جدید را وارد کنید:")

# ============================================================
# ارسال انبوه با فیلتر
# ============================================================
async def cb_admin_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    await query.edit_message_text("📢 ارسال پیام همگانی\n\nلطفاً گروه کاربران هدف را انتخاب کنید:",
                                  reply_markup=admin_broadcast_filter_keyboard())

async def cb_broadcast_filter(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    filter_type = query.data.split('_')[1]
    context.user_data['broadcast_filter'] = filter_type
    context.user_data['state'] = 'adm_broadcast'
    await query.edit_message_text("حالا پیام خود را ارسال کنید (متن، عکس، ویدیو، فایل):")

async def admin_handle_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update.effective_user.id): return
    filter_type = context.user_data.get('broadcast_filter', 'all')
    users = await get_all_users(filter_condition=filter_type)
    if not users:
        await update.message.reply_text("❌ هیچ کاربری با این فیلتر یافت نشد.")
        context.user_data['state'] = None
        return
    success = 0
    failed = 0
    msg = await update.message.reply_text(f"⏳ در حال ارسال به {len(users)} کاربر (فیلتر: {filter_type})...")
    semaphore = asyncio.Semaphore(20)
    async def send_one(user):
        nonlocal success, failed
        async with semaphore:
            try:
                if update.message.text:
                    await context.bot.send_message(chat_id=user['user_id'], text=update.message.text)
                elif update.message.photo:
                    await context.bot.send_photo(chat_id=user['user_id'], photo=update.message.photo[-1].file_id, caption=update.message.caption)
                elif update.message.video:
                    await context.bot.send_video(chat_id=user['user_id'], video=update.message.video.file_id, caption=update.message.caption)
                elif update.message.document:
                    await context.bot.send_document(chat_id=user['user_id'], document=update.message.document.file_id, caption=update.message.caption)
                else:
                    await context.bot.copy_message(chat_id=user['user_id'], from_chat_id=update.effective_chat.id, message_id=update.message.message_id)
                success += 1
            except:
                failed += 1
            await asyncio.sleep(0.01)
    await asyncio.gather(*[send_one(u) for u in users])
    await msg.edit_text(f"✅ ارسال تمام شد!\n\n✅ موفق: {success}\n❌ ناموفق: {failed}")
    context.user_data['state'] = None

# ============================================================
# مدیریت ادمین‌ها
# ============================================================
async def cb_admin_manage_admins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    await query.edit_message_text("👥 مدیریت ادمین‌ها\n\nیکی از گزینه‌ها را انتخاب کنید:",
                                  reply_markup=admin_manage_admins_keyboard())

async def cb_add_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    context.user_data['state'] = 'adm_add_admin'
    await query.edit_message_text("لطفاً آیدی عددی کاربر جدید را وارد کنید:")

async def cb_remove_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    context.user_data['state'] = 'adm_remove_admin'
    await query.edit_message_text("لطفاً آیدی عددی ادمینی که می‌خواهید حذف کنید را وارد کنید:")

async def cb_list_admins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    admins = await get_all_admins()
    primary = PRIMARY_ADMIN_IDS
    extra = await db.fetchall("SELECT user_id FROM extra_admins")
    text = f"👥 لیست ادمین‌ها:\n\n👑 ادمین‌های اصلی: {', '.join(str(i) for i in primary)}\n\n"
    if extra:
        text += f"➕ ادمین‌های اضافی: {', '.join(str(row['user_id']) for row in extra)}"
    else:
        text += "➕ ادمین اضافی وجود ندارد."
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 برگشت", callback_data="adm_manage_admins")]]))

# ============================================================
# دکمه‌های وضعیت ربات و فروش
# ============================================================
async def cb_admin_bot_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    status_text = "🟢 فعال" if await is_bot_active() else "🔴 غیرفعال"
    await query.edit_message_text(f"🔌 وضعیت فعلی ربات: {status_text}\n\nچه تغییری می‌دهید؟",
                                  reply_markup=admin_bot_status_keyboard())

async def cb_bot_on(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    await set_bot_active(True)
    await query.edit_message_text("✅ ربات اکنون فعال است.", reply_markup=admin_panel_keyboard())

async def cb_bot_off(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    await set_bot_active(False)
    await query.edit_message_text("🔴 ربات غیرفعال شد. فقط ادمین‌ها دسترسی دارند.", reply_markup=admin_panel_keyboard())

async def cb_admin_shop_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    status_text = "🟢 باز" if await is_shop_open() else "🔴 بسته"
    await query.edit_message_text(f"🛒 وضعیت فعلی فروش: {status_text}\n\nچه تغییری می‌دهید؟",
                                  reply_markup=admin_shop_status_keyboard())

async def cb_shop_on(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    await set_shop_open(True)
    await query.edit_message_text("✅ فروشگاه باز شد. کاربران می‌توانند خرید کنند.", reply_markup=admin_panel_keyboard())

async def cb_shop_off(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    await set_shop_open(False)
    await query.edit_message_text("🔴 فروشگاه بسته شد. کاربران نمی‌توانند سفارش ثبت کنند.", reply_markup=admin_panel_keyboard())

# ============================================================
# امتیازات ادمین
# ============================================================
async def cb_admin_ratings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    avg, cnt = await get_admin_rating_stats()
    rows = await db.fetchall("SELECT rating, COUNT(*) as c FROM ratings GROUP BY rating ORDER BY rating")
    breakdown = "\n".join([f"⭐ {r['rating']}: {r['c']} نظر" for r in rows])
    await query.edit_message_text(
        f"⭐ آمار امتیازات به ادمین\n\nمیانگین: {avg} از 5\nتعداد نظرات: {cnt}\n\nجزئیات:\n{breakdown}",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 برگشت", callback_data="adm_back")]])
    )

# ============================================================
# تایید/رد/ارسال کانفیگ
# ============================================================
async def cb_approve_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    order_id = int(query.data.split('_')[1])
    order = await get_order(order_id)
    if not order:
        await query.answer("سفارش یافت نشد!", show_alert=True)
        return
    plan = await get_plan(order['plan_id'])
    await db.execute("UPDATE orders SET status='confirmed', updated_at=? WHERE id=?", (datetime.now().isoformat(), order_id))
    try:
        await query.message.delete()
    except:
        pass
    await context.bot.send_message(query.message.chat_id,
        f"✅ سفارش #{order_id} تایید شد!\n\nبرای ارسال کانفیگ دکمه زیر را بزنید.",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📤 ارسال کانفیگ", callback_data=f"sndcfg_{order_id}_{order['user_id']}")]]))
    asyncio.create_task(send_to_channel(CHANNEL_INCOME,
        f"💰 <b>درآمد جدید</b>\n\nسفارش #{order_id}\n👤 کاربر: {order['user_id']}\n📦 پلن: {plan['name']}\n💰 مبلغ: {order['amount']:,} تومان\n📅 {datetime.now().strftime('%Y/%m/%d %H:%M:%S')}"))
    try:
        await context.bot.send_message(order['user_id'],
            f"✅ سفارش شما تایید شد!\n\n🔖 سفارش #{order_id}\n📦 پلن: {plan['name']}\n\n⏳ کانفیگ به زودی برای شما ارسال می شود...")
    except:
        pass

async def cb_reject_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    order_id = int(query.data.split('_')[1])
    order = await get_order(order_id)
    if not order:
        await query.answer("سفارش یافت نشد!", show_alert=True)
        return
    await db.execute("UPDATE orders SET status='rejected', updated_at=? WHERE id=?", (datetime.now().isoformat(), order_id))
    try:
        await query.message.delete()
    except:
        pass
    await context.bot.send_message(query.message.chat_id, f"❌ سفارش #{order_id} رد شد.")
    try:
        await context.bot.send_message(order['user_id'], f"❌ سفارش شما رد شد!\n\n🔖 سفارش #{order_id}\n\nبرای اطلاعات بیشتر با پشتیبانی تماس بگیرید.")
    except:
        pass

async def cb_reject_charge(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    parts = query.data.split('_')
    order_id = int(parts[2])
    user_id = int(parts[3])
    await db.execute("UPDATE orders SET status='rejected' WHERE id=?", (order_id,))
    try:
        await query.message.delete()
    except:
        pass
    await context.bot.send_message(query.message.chat_id, f"❌ درخواست شارژ #{order_id} رد شد.")
    try:
        await context.bot.send_message(user_id, f"❌ درخواست شارژ شما رد شد!\n🔖 #{order_id}\n\nبا پشتیبانی تماس بگیرید.")
    except:
        pass

async def cb_send_config_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    parts = query.data.split('_')
    order_id = int(parts[1])
    user_id = int(parts[2])
    context.user_data['send_config_order_id'] = order_id
    context.user_data['send_config_user_id'] = user_id
    context.user_data['state'] = 'adm_waiting_config'
    try:
        await query.message.delete()
    except:
        pass
    await context.bot.send_message(query.message.chat_id,
        f"📤 ارسال کانفیگ برای سفارش #{order_id}\n\nکانفیگ (vmess/vless/trojan) را اینجا بفرستید:")

async def admin_handle_config(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update.effective_user.id): return
    order_id = context.user_data.get('send_config_order_id')
    target_user_id = context.user_data.get('send_config_user_id')
    config_text = update.message.text
    if not order_id or not target_user_id or not config_text:
        await update.message.reply_text("❌ خطا! دوباره از پنل ادمین شروع کنید.")
        context.user_data['state'] = None
        return
    order = await get_order(order_id)
    if not order:
        await update.message.reply_text("❌ سفارش یافت نشد!")
        context.user_data['state'] = None
        return
    plan = await get_plan(order['plan_id'])
    start_date = datetime.now()
    end_date = start_date + timedelta(days=30)
    await db.execute("UPDATE orders SET config_text=?, status='confirmed', updated_at=? WHERE id=?", (config_text, datetime.now().isoformat(), order_id))
    existing = await db.fetchone("SELECT id FROM subscriptions WHERE order_id=?", (order_id,))
    if not existing:
        await db.execute("""
            INSERT INTO subscriptions (user_id, plan_id, order_id, config_text, start_date, end_date, is_active)
            VALUES (?, ?, ?, ?, ?, ?, 1)
        """, (target_user_id, order['plan_id'], order_id, config_text, start_date.isoformat(), end_date.isoformat()))
    else:
        await db.execute("UPDATE subscriptions SET config_text=? WHERE order_id=?", (config_text, order_id))
    context.user_data['state'] = None
    context.user_data['send_config_order_id'] = None
    context.user_data['send_config_user_id'] = None
    await update.message.reply_text(f"✅ کانفیگ برای سفارش #{order_id} ذخیره و ارسال شد.", reply_markup=admin_panel_keyboard())
    config_preview = config_text[:200] + "..." if len(config_text) > 200 else config_text
    asyncio.create_task(send_to_channel(CHANNEL_CONFIGS,
        f"📤 <b>کانفیگ ارسال شد</b>\n\n🔖 سفارش #{order_id}\n👤 کاربر: {target_user_id}\n📦 پلن: {plan['name']}\n"
        f"📅 انقضا: {end_date.strftime('%Y/%m/%d')}\n\n<code>{config_preview}</code>\n\n📅 {datetime.now().strftime('%Y/%m/%d %H:%M:%S')}"))
    try:
        await context.bot.send_message(target_user_id,
            f"🎉 کانفیگ شما آماده است!\n\n📦 پلن: {plan['name']}\n📅 انقضا: {end_date.strftime('%Y/%m/%d')}\n"
            f"📊 ترافیک: {plan['traffic_gb']} GB\n\n📋 کانفیگ:\n`{config_text}`\n\n"
            f"این کانفیگ را کپی کرده و در اپلیکیشن وارد کنید.\nبرای راهنمای نصب از 📖 راهنما استفاده کنید.",
            parse_mode='Markdown')
    except Exception as e:
        await update.message.reply_text(f"⚠️ خطا در ارسال به کاربر: {e}")
    await ask_rating(target_user_id, order_id, context)

async def cb_approve_charge(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    parts = query.data.split('_')
    order_id = int(parts[2])
    user_id = int(parts[3])
    amount = int(parts[4])
    await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
    await db.execute("UPDATE orders SET status='confirmed' WHERE id=?", (order_id,))
    await db.execute("INSERT INTO transactions (user_id, amount, type, description, created_at) VALUES (?, ?, 'deposit', ?, ?)",
                     (user_id, amount, f"شارژ کیف پول #{order_id}", datetime.now().isoformat()))
    try:
        await query.message.delete()
    except:
        pass
    await context.bot.send_message(query.message.chat_id, f"✅ شارژ {amount:,} تومان برای کاربر {user_id} تایید شد.")
    try:
        await context.bot.send_message(user_id, f"✅ کیف پول شما شارژ شد!\n\n💰 مبلغ: {amount:,} تومان\n🔖 شماره درخواست: #{order_id}")
    except:
        pass

async def cb_reply_ticket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_admin(query.from_user.id): return
    parts = query.data.split('_')
    ticket_id = int(parts[1])
    user_id = int(parts[2])
    context.user_data['state'] = 'adm_reply_ticket'
    context.user_data['reply_ticket_id'] = ticket_id
    context.user_data['reply_ticket_user'] = user_id
    await query.edit_message_text(f"✏️ پاسخ به تیکت #{ticket_id}\n\nپاسخ خود را بنویسید:")

async def handle_admin_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update.effective_user.id): return
    ticket_id = context.user_data.get('reply_ticket_id')
    user_id = context.user_data.get('reply_ticket_user')
    reply_text = update.message.text
    await db.execute("UPDATE tickets SET status='answered', admin_reply=? WHERE id=?", (reply_text, ticket_id))
    context.user_data['state'] = None
    await update.message.reply_text(f"✅ پاسخ به تیکت #{ticket_id} ارسال شد.", reply_markup=admin_panel_keyboard())
    try:
        await context.bot.send_message(user_id, f"📬 پاسخ تیکت #{ticket_id}\n\n💬 پاسخ پشتیبانی:\n{reply_text}")
    except:
        pass

async def cb_rate_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    parts = query.data.split('_')
    order_id = int(parts[1])
    rating = int(parts[2])
    user_id = query.from_user.id
    await save_rating(user_id, order_id, rating)
    await query.edit_message_text(f"🙏 از امتیاز شما سپاسگزاریم! (امتیاز {rating} از 5)")

async def cb_admin_back(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("⚙️ پنل مدیریت", reply_markup=admin_panel_keyboard())

async def cb_back_plans(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    plans = await get_all_plans()
    await query.edit_message_text("🛍 پلن های موجود\n\nیکی از پلن های زیر را انتخاب کنید:", reply_markup=plans_keyboard(plans))

async def cb_back_support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📝 ارسال تیکت", callback_data="new_ticket")],
        [InlineKeyboardButton("📋 تیکت های من", callback_data="my_tickets")]
    ])
    await query.edit_message_text("🎫 پشتیبانی\n\nچطور می توانیم کمکتان کنیم؟", reply_markup=keyboard)

async def cb_back_wallet(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await cb_add_balance(update, context)

# ============================================================
# روتر نهایی
# ============================================================
async def callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data

    exact_routes = {
        "check_membership": check_membership_callback,
        "add_balance": cb_add_balance,
        "new_ticket": cb_new_ticket,
        "my_tickets": cb_my_tickets,
        "back_support": cb_back_support,
        "adm_stats": cb_admin_stats,
        "adm_pending": cb_admin_pending,
        "adm_users": cb_admin_users,
        "adm_broadcast": cb_admin_broadcast,
        "adm_plans": cb_admin_plans,
        "adm_back": cb_admin_back,
        "back_plans": cb_back_plans,
        "back_main": cb_back_plans,
        "back_wallet": cb_back_wallet,
        "add_new_plan": cb_add_new_plan,
        "adm_card_settings": cb_admin_card_settings,
        "edit_card_number": cb_edit_card_number,
        "edit_card_owner": cb_edit_card_owner,
        "broadcast_all": cb_broadcast_filter,
        "broadcast_active": cb_broadcast_filter,
        "broadcast_inactive": cb_broadcast_filter,
        "adm_ratings": cb_admin_ratings,
        "adm_manage_admins": cb_admin_manage_admins,
        "add_admin": cb_add_admin,
        "remove_admin": cb_remove_admin,
        "list_admins": cb_list_admins,
        "adm_bot_status": cb_admin_bot_status,
        "bot_on": cb_bot_on,
        "bot_off": cb_bot_off,
        "adm_shop_status": cb_admin_shop_status,
        "shop_on": cb_shop_on,
        "shop_off": cb_shop_off,
        "custom_amount": cb_custom_amount,
    }
    if data in exact_routes:
        await exact_routes[data](update, context)
        return

    prefix_routes = [
        ("cbuy_", cb_confirm_buy), ("wbuy_", cb_wallet_buy), ("buy_", cb_plan_selected),
        ("paid_", cb_paid), ("cncl_", cb_cancel_order), ("chrg_", cb_charge_wallet),
        ("gcfg_", cb_get_config), ("apprv_chrg_", cb_approve_charge), ("reject_chrg_", cb_reject_charge),
        ("apprv_", cb_approve_order), ("reject_", cb_reject_order), ("sndcfg_", cb_send_config_prompt),
        ("reptkt_", cb_reply_ticket), ("viewplan_", cb_view_plan), ("edit_name_", cb_edit_plan_field),
        ("edit_traffic_", cb_edit_plan_field), ("edit_price_", cb_edit_plan_field), ("edit_desc_", cb_edit_plan_field),
        ("toggle_plan_", cb_toggle_plan), ("delete_plan_", cb_delete_plan), ("rate_", cb_rate_admin),
        ("manual_charge_", cb_manual_charge_select),
    ]
    for prefix, handler in prefix_routes:
        if data.startswith(prefix):
            await handler(update, context)
            return

    logger.warning(f"Unhandled callback: {data}")

# ============================================================
# اجرا
# ============================================================
bot_instance = None

def main():
    global bot_instance
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(db.init())
    app = Application.builder().token(BOT_TOKEN).build()
    bot_instance = app
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(callback_router))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, handle_text_message))
    loop.create_task(schedule_daily_reminder(app))
    print("✅ ربات با موفقیت و با سرعت بالا راه‌اندازی شد!")
    print("   - مشکل دکمه عضویت یافتم برطرف شد.")
    print("   - شارژ مبلغ دلخواه و قیمت پلن‌ها در افزایش موجودی اضافه شد.")
    print("   - شارژ دستی کاربران توسط ادمین از لیست کاربران امکان‌پذیر شد.")
    print("   - تمام دکمه‌های رد/تایید و وضعیت ربات و فروش فعال است.")
    app.run_polling(drop_pending_updates=True, allowed_updates=["message", "callback_query"], poll_interval=0.2)

if __name__ == "__main__":
    main()