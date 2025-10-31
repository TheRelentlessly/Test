import sqlite3
import time
import re
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
import telegram
from telegram.ext import Application, CommandHandler, MessageHandler, filters, CallbackQueryHandler, ContextTypes, ConversationHandler

# Конфигурация - ЗАМЕНИТЕ НА РЕАЛЬНЫЙ ТОКЕН!
TOKEN = "8390499764:AAHkpQxZQAKYPq9xTTFN4KliaQG0IIaXhNc"
DB_NAME = "database.db"
ADMINS_FILE = "admins.cfg"
COOLDOWN_BASE = 10.0  # Базовый кулдаун в секундах

# Состояния для ConversationHandler
SET_NAME = 1

# Предопределенные причины и времена
BAN_REASONS = [
    "Спам",
    "Оскорбления",
    "Мат",
    "Реклама",
    "Флуд",
    "Нарушение правил"
]
MUTE_REASONS = [
    "Спам",
    "Оскорбления",
    "Мат",
    "Флуд",
    "Нарушение правил",
    "Троллинг"
]
BAN_TIMES = [
    ("1 час", 1),
    ("6 часов", 6),
    ("12 часов", 12),
    ("1 день", 24),
    ("3 дня", 72),
    ("1 неделя", 168),
    ("Навсегда", 0)
]
MUTE_TIMES = [
    ("30 минут", 0.5),
    ("1 час", 1),
    ("3 часа", 3),
    ("6 часов", 6),
    ("12 часов", 12),
    ("1 день", 24),
    ("Навсегда", 0)
]

# Инициализация базы данных
def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            tg_id INTEGER UNIQUE,
            username TEXT,
            custom_name TEXT,
            messages INTEGER DEFAULT 0,
            level INTEGER DEFAULT 1,
            last_message REAL DEFAULT 0
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            tg_id INTEGER UNIQUE,
            level INTEGER
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bans (
            id INTEGER PRIMARY KEY,
            tg_id INTEGER UNIQUE,
            admin_id INTEGER,
            reason TEXT,
            ban_time REAL,
            unban_time REAL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS mutes (
            id INTEGER PRIMARY KEY,
            tg_id INTEGER UNIQUE,
            admin_id INTEGER,
            reason TEXT,
            mute_time REAL,
            unmute_time REAL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS message_links (
            id INTEGER PRIMARY KEY,
            original_message_id INTEGER,
            echo_message_id INTEGER,
            user_tg_id INTEGER,
            chat_tg_id INTEGER
        )
    """)
    # Создание таблицы для игнор-листа
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ignore_list (
            id INTEGER PRIMARY KEY,
            user_tg_id INTEGER,
            ignored_user_tg_id INTEGER,
            UNIQUE(user_tg_id, ignored_user_tg_id)
        )
    """)
    conn.commit()
    conn.close()

# Загрузка админов из файла
def load_admins():
    try:
        with open(ADMINS_FILE, 'r') as f:
            admins = {}
            for line in f:
                line = line.strip()
                if line:
                    try:
                        tg_id, level = line.split(':')
                        admins[int(tg_id)] = int(level)
                    except ValueError:
                        continue
            return admins
    except FileNotFoundError:
        return {}

# Получение пользователя
def get_user(tg_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,))
    row = cursor.fetchone()
    conn.close()
    return row

# Добавление или обновление пользователя
def update_user(tg_id, username, message_time):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO users (tg_id, username, messages, level, last_message)
        VALUES (?, ?, 1, 1, ?)
        ON CONFLICT(tg_id) DO UPDATE SET
        messages = messages + 1,
        last_message = ?
    """, (tg_id, username, message_time, message_time))
    conn.commit()
    conn.close()

# Получение уровня пользователя
def get_user_level(tg_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT level FROM users WHERE tg_id=?", (tg_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else 1

# Получение кулдауна пользователя
def get_user_cooldown(tg_id):
    level = get_user_level(tg_id)
    return max(1.0, get_cooldown_base() - (level - 1) * 0.5)

# Установка кастомного имени
def set_custom_name(tg_id, name):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET custom_name=? WHERE tg_id=?", (name, tg_id))
    conn.commit()
    conn.close()

# Удаление кастомного имени
def delete_custom_name(tg_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET custom_name=NULL WHERE tg_id=?", (tg_id,))
    conn.commit()
    conn.close()

# Получение имени пользователя
def get_display_name(tg_id, first_name=None):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT custom_name, username FROM users WHERE tg_id=?", (tg_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        custom_name, username = row
        if custom_name and custom_name.strip():
            return custom_name
        elif username and username.strip():
            return username
        else:
            return first_name if first_name else "Аноним"
    return first_name if first_name else "Аноним"

# Получение админов
def get_admins():
    return load_admins()

# Проверка, является ли пользователь админом
def is_admin(tg_id):
    admins = get_admins()
    return tg_id in admins

# Получение уровня администратора
def get_admin_level(tg_id):
    admins = get_admins()
    return admins.get(tg_id, 0)

# Установка тихого режима
def set_silent_mode(value):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('silent_mode', ?)", (str(value),))
    conn.commit()
    conn.close()

# Получение тихого режима
def get_silent_mode():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT value FROM settings WHERE key='silent_mode'")
    row = cursor.fetchone()
    conn.close()
    return row and row[0] == "True"

# Бан пользователя
def ban_user(tg_id, admin_id, reason, duration_hours=0):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    ban_time = time.time()
    unban_time = ban_time + (duration_hours * 3600) if duration_hours > 0 else 0
    cursor.execute("""
        INSERT OR REPLACE INTO bans (tg_id, admin_id, reason, ban_time, unban_time)
        VALUES (?, ?, ?, ?, ?)
    """, (tg_id, admin_id, reason, ban_time, unban_time))
    conn.commit()
    conn.close()

# Мут пользователя
def mute_user(tg_id, admin_id, reason, duration_hours=0):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    mute_time = time.time()
    unmute_time = mute_time + (duration_hours * 3600) if duration_hours > 0 else 0
    cursor.execute("""
        INSERT OR REPLACE INTO mutes (tg_id, admin_id, reason, mute_time, unmute_time)
        VALUES (?, ?, ?, ?, ?)
    """, (tg_id, admin_id, reason, mute_time, unmute_time))
    conn.commit()
    conn.close()

# Проверка, забанен ли пользователь
def is_banned(tg_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    current_time = time.time()
    cursor.execute("""
        SELECT reason, unban_time FROM bans 
        WHERE tg_id=? AND (unban_time=0 OR unban_time>?)
    """, (tg_id, current_time))
    row = cursor.fetchone()
    conn.close()
    return row

# Проверка, замучен ли пользователь
def is_muted(tg_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    current_time = time.time()
    cursor.execute("""
        SELECT reason, unmute_time FROM mutes 
        WHERE tg_id=? AND (unmute_time=0 OR unmute_time>?)
    """, (tg_id, current_time))
    row = cursor.fetchone()
    conn.close()
    return row

# Разбан пользователя
def unban_user(tg_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM bans WHERE tg_id=?", (tg_id,))
    conn.commit()
    conn.close()

# Размут пользователя
def unmute_user(tg_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM mutes WHERE tg_id=?", (tg_id,))
    conn.commit()
    conn.close()

# Получение списка забаненных пользователей
def get_banned_users():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    current_time = time.time()
    cursor.execute("""
        SELECT tg_id, reason, unban_time, ban_time FROM bans 
        WHERE unban_time=0 OR unban_time>?
    """, (current_time,))
    rows = cursor.fetchall()
    conn.close()
    return rows

# Получение списка замученных пользователей
def get_muted_users():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    current_time = time.time()
    cursor.execute("""
        SELECT tg_id, reason, unmute_time, mute_time FROM mutes 
        WHERE unmute_time=0 OR unmute_time>?
    """, (current_time,))
    rows = cursor.fetchall()
    conn.close()
    return rows

# Получение базового кулдауна из базы данных
def get_cooldown_base():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT value FROM settings WHERE key='cooldown_base'")
    row = cursor.fetchone()
    conn.close()
    if row is None:
        set_cooldown_base(COOLDOWN_BASE)
        return COOLDOWN_BASE
    try:
        return float(row[0])
    except ValueError:
        return COOLDOWN_BASE

# Установка базового кулдауна в базе данных
def set_cooldown_base(value):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('cooldown_base', ?)", (str(value),))
    conn.commit()
    conn.close()

# === ФУНКЦИИ ДЛЯ РАБОТЫ С ИГНОР-ЛИСТОМ ===
def add_to_ignore_list(user_tg_id, ignored_user_tg_id):
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO ignore_list (user_tg_id, ignored_user_tg_id)
            VALUES (?, ?)
            ON CONFLICT(user_tg_id, ignored_user_tg_id) DO NOTHING
        """, (user_tg_id, ignored_user_tg_id))
        conn.commit()
        result = cursor.rowcount > 0
        conn.close()
        return result
    except sqlite3.OperationalError as e:
        print(f"Ошибка БД при добавлении в игнор-лист: {e}")
        return False

def remove_from_ignore_list(user_tg_id, ignored_user_tg_id):
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("""
            DELETE FROM ignore_list
            WHERE user_tg_id=? AND ignored_user_tg_id=?
        """, (user_tg_id, ignored_user_tg_id))
        conn.commit()
        result = cursor.rowcount > 0
        conn.close()
        return result
    except sqlite3.OperationalError as e:
        print(f"Ошибка БД при удалении из игнор-листа: {e}")
        return False

def get_ignored_users(user_tg_id):
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT ignored_user_tg_id FROM ignore_list
            WHERE user_tg_id=?
        """, (user_tg_id,))
        rows = cursor.fetchall()
        conn.close()
        return [row[0] for row in rows]
    except sqlite3.OperationalError as e:
        print(f"Ошибка БД при получении игнор-листа: {e}")
        return []

def get_ignored_users_with_names(user_tg_id):
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT i.ignored_user_tg_id, u.custom_name, u.username
            FROM ignore_list i
            LEFT JOIN users u ON i.ignored_user_tg_id = u.tg_id
            WHERE i.user_tg_id=?
        """, (user_tg_id,))
        rows = cursor.fetchall()
        conn.close()
        result = []
        for row in rows:
            ignored_user_tg_id, custom_name, username = row
            if custom_name and custom_name.strip():
                display_name = custom_name
            elif username and username.strip():
                display_name = username
            else:
                display_name = f"ID: {ignored_user_tg_id}"
            result.append((ignored_user_tg_id, display_name))
        return result
    except sqlite3.OperationalError as e:
        print(f"Ошибка БД при получении игнор-листа с именами: {e}")
        return []

def is_ignored(user_tg_id, ignored_user_tg_id):
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 1 FROM ignore_list
            WHERE user_tg_id=? AND ignored_user_tg_id=?
        """, (user_tg_id, ignored_user_tg_id))
        row = cursor.fetchone()
        conn.close()
        return row is not None
    except sqlite3.OperationalError as e:
        print(f"Ошибка БД при проверке игнор-листа: {e}")
        return False

# Сохранение связи между сообщениями
def save_message_link(original_message_id, echo_message_id, user_tg_id, chat_tg_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO message_links (original_message_id, echo_message_id, user_tg_id, chat_tg_id)
        VALUES (?, ?, ?, ?)
    """, (original_message_id, echo_message_id, user_tg_id, chat_tg_id))
    conn.commit()
    conn.close()

def get_echo_message_id(original_message_id, chat_tg_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT echo_message_id 
        FROM message_links 
        WHERE original_message_id=? AND chat_tg_id=?
    """, (original_message_id, chat_tg_id))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None

def get_original_message_and_user(echo_message_id, chat_tg_id):
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT original_message_id, user_tg_id 
            FROM message_links 
            WHERE echo_message_id=? AND chat_tg_id=?
        """, (echo_message_id, chat_tg_id))
        row = cursor.fetchone()
        conn.close()
        return row if row else (None, None)
    except sqlite3.OperationalError as e:
        print(f"Ошибка БД при поиске оригинального сообщения: {e}")
        return (None, None)

def get_original_message_id(echo_message_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT original_message_id 
        FROM message_links 
        WHERE echo_message_id=?
    """, (echo_message_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None

# Отправка уведомления всем пользователям
async def broadcast(context: ContextTypes.DEFAULT_TYPE, text, reply_markup=None):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT tg_id FROM users")
    users = cursor.fetchall()
    conn.close()
    for (user_id,) in users:
        try:
            await context.bot.send_message(chat_id=user_id, text=text, reply_markup=reply_markup)
        except Exception:
            pass

# Получение клавиатуры
def get_main_keyboard(user_id):
    keyboard = [
        ["👤 Профиль", "⚙️ Настройки", "🔇 Игнорируемые"]
    ]
    if is_admin(user_id):
        keyboard[0].append("🛡️ Админ панель")
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

# Команда /start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE tg_id=?", (user.id,))
    exists = cursor.fetchone()
    conn.close()
    if not exists:
        welcome_text = f"🎉 Новый пользователь: [{user.first_name}](tg://user?id={user.id})"
        await broadcast(context, welcome_text, None)
    keyboard = get_main_keyboard(user.id)
    await update.message.reply_text("👋 Добро пожаловать в эхочат!", reply_markup=keyboard)

# === НОВАЯ КОМАНДА /ignore ===
async def ignore_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.message
    if not message.reply_to_message:
        await message.reply_text("⚠️ Команду /ignore нужно использовать в ответ на сообщение пользователя, которого вы хотите игнорировать.")
        return
    echo_message_id = message.reply_to_message.message_id
    chat_tg_id = message.chat_id
    original_message_id, target_user_id = get_original_message_and_user(echo_message_id, chat_tg_id)
    if not original_message_id or not target_user_id:
        await message.reply_text("⚠️ Невозможно определить пользователя для игнорирования. Возможно, это сообщение слишком старое.")
        return
    if user.id == target_user_id:
        await message.reply_text("🚫 Вы не можете игнорировать сами себя.")
        return
    is_new = add_to_ignore_list(user.id, target_user_id)
    try:
        target_user_info = await context.bot.get_chat(target_user_id)
        target_user_name = getattr(target_user_info, 'first_name', f'Пользователь {target_user_id}')
    except:
        target_user_name = f'Пользователь {target_user_id}'
    target_display_name = get_display_name(target_user_id, target_user_name)
    if is_new:
        await message.reply_text(f"✅ Вы начали игнорировать пользователя {target_display_name}.")
    else:
        await message.reply_text(f"ℹ️ Вы уже игнорируете пользователя {target_display_name}.")

# === НОВАЯ КОМАНДА /unignore ===
async def unignore_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.message
    if not message.reply_to_message:
        await message.reply_text("⚠️ Команду /unignore нужно использовать в ответ на сообщение пользователя, которого вы хотите перестать игнорировать.")
        return
    echo_message_id = message.reply_to_message.message_id
    chat_tg_id = message.chat_id
    original_message_id, target_user_id = get_original_message_and_user(echo_message_id, chat_tg_id)
    if not original_message_id or not target_user_id:
        await message.reply_text("⚠️ Невозможно определить пользователя для снятия игнорирования. Возможно, это сообщение слишком старое.")
        return
    is_removed = remove_from_ignore_list(user.id, target_user_id)
    try:
        target_user_info = await context.bot.get_chat(target_user_id)
        target_user_name = getattr(target_user_info, 'first_name', f'Пользователь {target_user_id}')
    except:
        target_user_name = f'Пользователь {target_user_id}'
    target_display_name = get_display_name(target_user_id, target_user_name)
    if is_removed:
        await message.reply_text(f"✅ Вы перестали игнорировать пользователя {target_display_name}.")
    else:
        await message.reply_text(f"ℹ️ Вы не игнорируете пользователя {target_display_name}.")

# Обработка сообщений с клавиатуры
async def handle_keyboard_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    text = update.message.text
    if text == "👤 Профиль":
        await show_profile_menu(update, context)
    elif text == "⚙️ Настройки":
        await show_settings_menu(update, context)
    elif text == "🔇 Игнорируемые":
        await show_ignore_list_menu(update, context)
    elif text == "🛡️ Админ панель":
        if is_admin(user.id):
            await show_admin_menu(update, context)
        else:
            await update.message.reply_text("🚫 У вас нет прав администратора!")
    else:
        await handle_chat_message(update, context)

# Меню профиля
async def show_profile_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update.effective_user.id)
    if user:
        name = user[3] or user[2] or update.effective_user.first_name or "Не указано"
        level = user[5]
        messages = user[4]
        profile_text = f"""👤 Ваш профиль:
Имя: {name}
Сообщений: {messages}
Уровень: {level}"""
    else:
        profile_text = "❌ Профиль не найден"
    inline_keyboard = [
        [InlineKeyboardButton("✏️ Сменить ник", callback_data="change_nickname")],
        [InlineKeyboardButton("❌ Удалить ник", callback_data="delete_nickname")]
    ]
    reply_markup = InlineKeyboardMarkup(inline_keyboard)
    await update.message.reply_text(profile_text, reply_markup=reply_markup)

# Меню настроек
async def show_settings_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    silent_mode = get_silent_mode()
    silent_status = "включен" if silent_mode else "выключен"
    settings_text = f"""⚙️ Настройки:
🔇 Тихий режим: {silent_status}"""
    if is_admin(update.effective_user.id):
        inline_keyboard = [
            [InlineKeyboardButton("🔇 Переключить тихий режим", callback_data="toggle_silent")]
        ]
        reply_markup = InlineKeyboardMarkup(inline_keyboard)
    else:
        reply_markup = None
    await update.message.reply_text(settings_text, reply_markup=reply_markup)

# Меню игнорируемых пользователей
async def show_ignore_list_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    ignored_users = get_ignored_users_with_names(user_id)
    if not ignored_users:
        await update.message.reply_text("📋 Список игнорируемых пользователей пуст.")
        return
    text = "🔇 Игнорируемые пользователи:\n"
    inline_keyboard = []
    for ignored_user_tg_id, display_name in ignored_users:
        text += f"• {display_name} (ID: {ignored_user_tg_id})\n"
        inline_keyboard.append([InlineKeyboardButton(f"🚫 Перестать игнорировать {display_name}", callback_data=f"unignore_{ignored_user_tg_id}")])
    reply_markup = InlineKeyboardMarkup(inline_keyboard)
    await update.message.reply_text(text, reply_markup=reply_markup)

# Админ панель
async def show_admin_menu(update_or_query, context: ContextTypes.DEFAULT_TYPE):
    if hasattr(update_or_query, 'effective_user'):
        user_id = update_or_query.effective_user.id
    elif hasattr(update_or_query, 'from_user'):
        user_id = update_or_query.from_user.id
    else:
        return
    if not is_admin(user_id):
        if hasattr(update_or_query, 'message') and update_or_query.message:
            await update_or_query.message.reply_text("🚫 У вас нет прав администратора!")
        elif hasattr(update_or_query, 'answer'):
            await update_or_query.answer("🚫 У вас нет прав администратора!", show_alert=True)
        return
    admin_level = get_admin_level(user_id)
    silent_mode = get_silent_mode()
    silent_status = "включен" if silent_mode else "выключен"
    cooldown_base = get_cooldown_base()
    admin_text = f"""🛡️ Админ панель:
🔇 Тихий режим: {silent_status}
⏱ Базовый кулдаун: {cooldown_base:.1f} секунд"""
    inline_keyboard = [
        [InlineKeyboardButton("🔇 Переключить тихий режим", callback_data="admin_toggle_silent")],
        [InlineKeyboardButton("🚫 Забаненные", callback_data="admin_show_banned")],
        [InlineKeyboardButton("🔇 Замученные", callback_data="admin_show_muted")]
    ]
    if admin_level >= 3:
        inline_keyboard.append([InlineKeyboardButton("⏱ Изменить кулдаун", callback_data="admin_change_cooldown")])
    reply_markup = InlineKeyboardMarkup(inline_keyboard)
    try:
        if hasattr(update_or_query, 'message') and update_or_query.message:
            await update_or_query.message.reply_text(admin_text, reply_markup=reply_markup)
        elif hasattr(update_or_query, 'edit_text'):
            await update_or_query.edit_text(admin_text, reply_markup=reply_markup)
            if hasattr(update_or_query, 'answer'):
                await update_or_query.answer()
    except Exception as e:
        print(f"Ошибка при отправке админ меню: {e}")

# Показ забаненных пользователей
async def show_banned_users(query, context: ContextTypes.DEFAULT_TYPE):
    await query.answer()
    banned_users = get_banned_users()
    if not banned_users:
        await query.message.edit_text("Список забаненных пользователей пуст.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Назад", callback_data="back_to_admin_panel")]]))
        return
    text = "🚫 Забаненные пользователи:\n"
    inline_keyboard = []
    for tg_id, reason, unban_time, ban_time in banned_users:
        try:
            user_info = await context.bot.get_chat(tg_id)
            user_name = getattr(user_info, 'first_name', f'Пользователь {tg_id}')
        except:
            user_name = f'Пользователь {tg_id}'
        display_name = get_display_name(tg_id, user_name)
        ban_time_str = time.strftime("%d.%m.%Y %H:%M", time.localtime(ban_time))
        if unban_time == 0:
            text += f"• {display_name} (ID: {tg_id})\n  Причина: {reason}\n  Забанен: {ban_time_str}\n  Статус: Навсегда\n"
        else:
            unban_time_str = time.strftime("%d.%m.%Y %H:%M", time.localtime(unban_time))
            text += f"• {display_name} (ID: {tg_id})\n  Причина: {reason}\n  Забанен: {ban_time_str}\n  Разбан: {unban_time_str}\n"
        inline_keyboard.append([InlineKeyboardButton(f"Разбанить {display_name}", callback_data=f"admin_unban_{tg_id}")])
    inline_keyboard.append([InlineKeyboardButton("Назад", callback_data="back_to_admin_panel")])
    reply_markup = InlineKeyboardMarkup(inline_keyboard)
    await query.message.edit_text(text, reply_markup=reply_markup)

# Показ замученных пользователей
async def show_muted_users(query, context: ContextTypes.DEFAULT_TYPE):
    await query.answer()
    muted_users = get_muted_users()
    if not muted_users:
        await query.message.edit_text("Список замученных пользователей пуст.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Назад", callback_data="back_to_admin_panel")]]))
        return
    text = "🔇 Замученные пользователи:\n"
    inline_keyboard = []
    for tg_id, reason, unmute_time, mute_time in muted_users:
        try:
            user_info = await context.bot.get_chat(tg_id)
            user_name = getattr(user_info, 'first_name', f'Пользователь {tg_id}')
        except:
            user_name = f'Пользователь {tg_id}'
        display_name = get_display_name(tg_id, user_name)
        mute_time_str = time.strftime("%d.%m.%Y %H:%M", time.localtime(mute_time))
        if unmute_time == 0:
            text += f"• {display_name} (ID: {tg_id})\n  Причина: {reason}\n  Замучен: {mute_time_str}\n  Статус: Навсегда\n"
        else:
            unmute_time_str = time.strftime("%d.%m.%Y %H:%M", time.localtime(unmute_time))
            text += f"• {display_name} (ID: {tg_id})\n  Причина: {reason}\n  Замучен: {mute_time_str}\n  Размут: {unmute_time_str}\n"
        inline_keyboard.append([InlineKeyboardButton(f"Размутить {display_name}", callback_data=f"admin_unmute_{tg_id}")])
    inline_keyboard.append([InlineKeyboardButton("Назад", callback_data="back_to_admin_panel")])
    reply_markup = InlineKeyboardMarkup(inline_keyboard)
    await query.message.edit_text(text, reply_markup=reply_markup)

# Обработка сообщений для чата - с поддержкой настоящего reply
async def handle_chat_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.message
    ban_info = is_banned(user.id)
    if ban_info:
        reason, unban_time = ban_info
        if unban_time == 0:
            await message.reply_text(f"🚫 Вы забанены навсегда!\nПричина: {reason}")
        else:
            remaining = unban_time - time.time()
            hours = int(remaining // 3600)
            minutes = int((remaining % 3600) // 60)
            await message.reply_text(f"🚫 Вы забанены!\nПричина: {reason}\nРазбан через: {hours}ч {minutes}м")
        return
    mute_info = is_muted(user.id)
    if mute_info:
        reason, unmute_time = mute_info
        if is_banned(user.id):
             await message.reply_text("🚫 Нельзя замутить забаненного пользователя!")
             return
        if unmute_time == 0:
            await message.reply_text(f"🔇 Вы замучены навсегда!\nПричина: {reason}")
        else:
            remaining = unmute_time - time.time()
            hours = int(remaining // 3600)
            minutes = int((remaining % 3600) // 60)
            await message.reply_text(f"🔇 Вы замучены!\nПричина: {reason}\nРазмут через: {hours}ч {minutes}м")
        return
    if get_silent_mode() and not is_admin(user.id):
        await message.reply_text("🤫 Сейчас включен режим тишины. Только администраторы могут писать.")
        return
    user_data = get_user(user.id)
    last_message = user_data[6] if user_data else 0
    cooldown = get_user_cooldown(user.id)
    current_time = time.time()
    if current_time - last_message < cooldown:
        remaining = cooldown - (current_time - last_message)
        await message.reply_text(f"⏳ Вы сможете писать в чат только через {remaining:.2f} секунд!")
        return
    update_user(user.id, user.username, current_time)
    messages = user_data[4] + 1 if user_data else 1
    new_level = min(10, max(1, (messages // 50) + 1))
    if user_data and new_level > user_data[5]:
        await message.reply_text(f"🎉 Поздравляем! Вы достигли уровня {new_level}!")
    display_name = f"{get_display_name(user.id, user.first_name)} [{get_user_level(user.id)} LVL]"
    try:
        sent_message_to_sender = None
        reply_to_message_id_for_sender = None
        if message.reply_to_message:
            temp_original_id = get_original_message_id(message.reply_to_message.message_id)
            if temp_original_id:
                reply_to_message_id_for_sender = get_echo_message_id(temp_original_id, user.id)
        sender_inline_buttons = [
            [InlineKeyboardButton(display_name, callback_data=f"profile_{user.id}")],
            [InlineKeyboardButton("🗑 Удалить сообщение", callback_data=f"delete_{message.message_id}")]
        ]
        sender_inline_reply_markup = InlineKeyboardMarkup(sender_inline_buttons)
        if message.text:
            if reply_to_message_id_for_sender:
                try:
                    sent_message_to_sender = await message.reply_text(
                        message.text,
                        reply_markup=sender_inline_reply_markup,
                        reply_to_message_id=reply_to_message_id_for_sender
                    )
                except telegram.error.BadRequest as e:
                    if "Message to be replied not found" in str(e):
                        sent_message_to_sender = await message.reply_text(
                            message.text,
                            reply_markup=sender_inline_reply_markup
                        )
                        if sent_message_to_sender:
                            save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
                    else:
                        raise e
            else:
                sent_message_to_sender = await message.reply_text(
                    message.text,
                    reply_markup=sender_inline_reply_markup
                )
            if sent_message_to_sender:
                save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
        elif message.photo:
            if reply_to_message_id_for_sender:
                try:
                    sent_message_to_sender = await message.reply_photo(
                        message.photo[-1].file_id,
                        caption=message.caption,
                        reply_markup=sender_inline_reply_markup,
                        reply_to_message_id=reply_to_message_id_for_sender
                    )
                except telegram.error.BadRequest as e:
                    if "Message to be replied not found" in str(e):
                        sent_message_to_sender = await message.reply_photo(
                            message.photo[-1].file_id,
                            caption=message.caption,
                            reply_markup=sender_inline_reply_markup
                        )
                        if sent_message_to_sender:
                            save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
                    else:
                        raise e
            else:
                sent_message_to_sender = await message.reply_photo(
                    message.photo[-1].file_id,
                    caption=message.caption,
                    reply_markup=sender_inline_reply_markup
                )
            if sent_message_to_sender:
                save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
        elif message.video:
            if reply_to_message_id_for_sender:
                try:
                    sent_message_to_sender = await message.reply_video(
                        message.video.file_id,
                        caption=message.caption,
                        reply_markup=sender_inline_reply_markup,
                        reply_to_message_id=reply_to_message_id_for_sender
                    )
                except telegram.error.BadRequest as e:
                    if "Message to be replied not found" in str(e):
                        sent_message_to_sender = await message.reply_video(
                            message.video.file_id,
                            caption=message.caption,
                            reply_markup=sender_inline_reply_markup
                        )
                        if sent_message_to_sender:
                            save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
                    else:
                        raise e
            else:
                sent_message_to_sender = await message.reply_video(
                    message.video.file_id,
                    caption=message.caption,
                    reply_markup=sender_inline_reply_markup
                )
            if sent_message_to_sender:
                save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
        elif message.audio:
            if reply_to_message_id_for_sender:
                try:
                    sent_message_to_sender = await message.reply_audio(
                        message.audio.file_id,
                        caption=message.caption,
                        reply_markup=sender_inline_reply_markup,
                        reply_to_message_id=reply_to_message_id_for_sender
                    )
                except telegram.error.BadRequest as e:
                    if "Message to be replied not found" in str(e):
                        sent_message_to_sender = await message.reply_audio(
                            message.audio.file_id,
                            caption=message.caption,
                            reply_markup=sender_inline_reply_markup
                        )
                        if sent_message_to_sender:
                            save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
                    else:
                        raise e
            else:
                sent_message_to_sender = await message.reply_audio(
                    message.audio.file_id,
                    caption=message.caption,
                    reply_markup=sender_inline_reply_markup
                )
            if sent_message_to_sender:
                save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
        elif message.sticker:
            if reply_to_message_id_for_sender:
                try:
                    sent_message_to_sender = await message.reply_sticker(
                        message.sticker.file_id,
                        reply_markup=sender_inline_reply_markup,
                        reply_to_message_id=reply_to_message_id_for_sender
                    )
                except telegram.error.BadRequest as e:
                    if "Message to be replied not found" in str(e):
                        sent_message_to_sender = await message.reply_sticker(
                            message.sticker.file_id,
                            reply_markup=sender_inline_reply_markup
                        )
                        if sent_message_to_sender:
                            save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
                    else:
                        raise e
            else:
                sent_message_to_sender = await message.reply_sticker(
                    message.sticker.file_id,
                    reply_markup=sender_inline_reply_markup
                )
            if sent_message_to_sender:
                save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
        elif message.document:
            if reply_to_message_id_for_sender:
                try:
                    sent_message_to_sender = await message.reply_document(
                        message.document.file_id,
                        caption=message.caption,
                        reply_markup=sender_inline_reply_markup,
                        reply_to_message_id=reply_to_message_id_for_sender
                    )
                except telegram.error.BadRequest as e:
                    if "Message to be replied not found" in str(e):
                        sent_message_to_sender = await message.reply_document(
                            message.document.file_id,
                            caption=message.caption,
                            reply_markup=sender_inline_reply_markup
                        )
                        if sent_message_to_sender:
                            save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
                    else:
                        raise e
            else:
                sent_message_to_sender = await message.reply_document(
                    message.document.file_id,
                    caption=message.caption,
                    reply_markup=sender_inline_reply_markup
                )
            if sent_message_to_sender:
                save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
        elif message.voice:
            if reply_to_message_id_for_sender:
                try:
                    sent_message_to_sender = await message.reply_voice(
                        message.voice.file_id,
                        caption=message.caption,
                        reply_markup=sender_inline_reply_markup,
                        reply_to_message_id=reply_to_message_id_for_sender
                    )
                except telegram.error.BadRequest as e:
                    if "Message to be replied not found" in str(e):
                        sent_message_to_sender = await message.reply_voice(
                            message.voice.file_id,
                            caption=message.caption,
                            reply_markup=sender_inline_reply_markup
                        )
                        if sent_message_to_sender:
                            save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
                    else:
                        raise e
            else:
                sent_message_to_sender = await message.reply_voice(
                    message.voice.file_id,
                    caption=message.caption,
                    reply_markup=sender_inline_reply_markup
                )
            if sent_message_to_sender:
                save_message_link(message.message_id, sent_message_to_sender.message_id, user.id, user.id)
    except Exception as e:
        print(f"Ошибка отправки echo-сообщения отправителю {user.id}: {e}")
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT tg_id FROM users WHERE tg_id != ?", (user.id,))
    users = cursor.fetchall()
    conn.close()
    for (receiver_tg_id,) in users:
        if is_banned(receiver_tg_id):
            continue
        if is_ignored(receiver_tg_id, user.id):
            continue
        try:
            receiver_buttons = [
                [InlineKeyboardButton("Профиль", callback_data=f"profile_{user.id}")]
            ]
            if user.username:
                receiver_buttons.insert(0, [InlineKeyboardButton(display_name, url=f"tg://user?id={user.id}")])
            else:
                receiver_buttons.insert(0, [InlineKeyboardButton(display_name, callback_data=f"profile_{user.id}")])
            if is_admin(receiver_tg_id):
                receiver_buttons.append([
                    InlineKeyboardButton("🚫 Забанить", callback_data=f"show_ban_{user.id}"),
                    InlineKeyboardButton("🔇 Замутить", callback_data=f"show_mute_{user.id}")
                ])
            receiver_reply_markup = InlineKeyboardMarkup(receiver_buttons)
            sent_message_to_receiver = None
            if message.text:
                if message.reply_to_message:
                    original_reply_id = get_original_message_id(message.reply_to_message.message_id)
                    reply_to_message_id_in_receiver_chat = None
                    if original_reply_id:
                        reply_to_message_id_in_receiver_chat = get_echo_message_id(original_reply_id, receiver_tg_id)
                    if reply_to_message_id_in_receiver_chat:
                        try:
                            sent_message_to_receiver = await context.bot.send_message(
                                chat_id=receiver_tg_id,
                                text=message.text,
                                reply_markup=receiver_reply_markup,
                                reply_to_message_id=reply_to_message_id_in_receiver_chat
                            )
                        except telegram.error.BadRequest as e:
                            if "Message to be replied not found" in str(e):
                                sent_message_to_receiver = await context.bot.send_message(
                                    chat_id=receiver_tg_id,
                                    text=message.text,
                                    reply_markup=receiver_reply_markup
                                )
                                save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                            else:
                                raise e
                    else:
                        sent_message_to_receiver = await context.bot.send_message(
                            chat_id=receiver_tg_id,
                            text=message.text,
                            reply_markup=receiver_reply_markup
                        )
                        save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                else:
                    sent_message_to_receiver = await context.bot.send_message(
                        chat_id=receiver_tg_id,
                        text=message.text,
                        reply_markup=receiver_reply_markup
                    )
                    save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
            elif message.photo:
                if message.reply_to_message:
                    original_reply_id = get_original_message_id(message.reply_to_message.message_id)
                    reply_to_message_id_in_receiver_chat = None
                    if original_reply_id:
                        reply_to_message_id_in_receiver_chat = get_echo_message_id(original_reply_id, receiver_tg_id)
                    if reply_to_message_id_in_receiver_chat:
                        try:
                            sent_message_to_receiver = await context.bot.send_photo(
                                chat_id=receiver_tg_id,
                                photo=message.photo[-1].file_id,
                                caption=message.caption,
                                reply_markup=receiver_reply_markup,
                                reply_to_message_id=reply_to_message_id_in_receiver_chat
                            )
                        except telegram.error.BadRequest as e:
                            if "Message to be replied not found" in str(e):
                                sent_message_to_receiver = await context.bot.send_photo(
                                    chat_id=receiver_tg_id,
                                    photo=message.photo[-1].file_id,
                                    caption=message.caption,
                                    reply_markup=receiver_reply_markup
                                )
                                save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                            else:
                                raise e
                    else:
                        sent_message_to_receiver = await context.bot.send_photo(
                            chat_id=receiver_tg_id,
                            photo=message.photo[-1].file_id,
                            caption=message.caption,
                            reply_markup=receiver_reply_markup
                        )
                        save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                else:
                    sent_message_to_receiver = await context.bot.send_photo(
                        chat_id=receiver_tg_id,
                        photo=message.photo[-1].file_id,
                        caption=message.caption,
                        reply_markup=receiver_reply_markup
                    )
                    save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
            elif message.video:
                if message.reply_to_message:
                    original_reply_id = get_original_message_id(message.reply_to_message.message_id)
                    reply_to_message_id_in_receiver_chat = None
                    if original_reply_id:
                        reply_to_message_id_in_receiver_chat = get_echo_message_id(original_reply_id, receiver_tg_id)
                    if reply_to_message_id_in_receiver_chat:
                        try:
                            sent_message_to_receiver = await context.bot.send_video(
                                chat_id=receiver_tg_id,
                                video=message.video.file_id,
                                caption=message.caption,
                                reply_markup=receiver_reply_markup,
                                reply_to_message_id=reply_to_message_id_in_receiver_chat
                            )
                        except telegram.error.BadRequest as e:
                            if "Message to be replied not found" in str(e):
                                sent_message_to_receiver = await context.bot.send_video(
                                    chat_id=receiver_tg_id,
                                    video=message.video.file_id,
                                    caption=message.caption,
                                    reply_markup=receiver_reply_markup
                                )
                                save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                            else:
                                raise e
                    else:
                        sent_message_to_receiver = await context.bot.send_video(
                            chat_id=receiver_tg_id,
                            video=message.video.file_id,
                            caption=message.caption,
                            reply_markup=receiver_reply_markup
                        )
                        save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                else:
                    sent_message_to_receiver = await context.bot.send_video(
                        chat_id=receiver_tg_id,
                        video=message.video.file_id,
                        caption=message.caption,
                        reply_markup=receiver_reply_markup
                    )
                    save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
            elif message.audio:
                if message.reply_to_message:
                    original_reply_id = get_original_message_id(message.reply_to_message.message_id)
                    reply_to_message_id_in_receiver_chat = None
                    if original_reply_id:
                        reply_to_message_id_in_receiver_chat = get_echo_message_id(original_reply_id, receiver_tg_id)
                    if reply_to_message_id_in_receiver_chat:
                        try:
                            sent_message_to_receiver = await context.bot.send_audio(
                                chat_id=receiver_tg_id,
                                audio=message.audio.file_id,
                                caption=message.caption,
                                reply_markup=receiver_reply_markup,
                                reply_to_message_id=reply_to_message_id_in_receiver_chat
                            )
                        except telegram.error.BadRequest as e:
                            if "Message to be replied not found" in str(e):
                                sent_message_to_receiver = await context.bot.send_audio(
                                    chat_id=receiver_tg_id,
                                    audio=message.audio.file_id,
                                    caption=message.caption,
                                    reply_markup=receiver_reply_markup
                                )
                                save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                            else:
                                raise e
                    else:
                        sent_message_to_receiver = await context.bot.send_audio(
                            chat_id=receiver_tg_id,
                            audio=message.audio.file_id,
                            caption=message.caption,
                            reply_markup=receiver_reply_markup
                        )
                        save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                else:
                    sent_message_to_receiver = await context.bot.send_audio(
                        chat_id=receiver_tg_id,
                        audio=message.audio.file_id,
                        caption=message.caption,
                        reply_markup=receiver_reply_markup
                    )
                    save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
            elif message.sticker:
                if message.reply_to_message:
                    original_reply_id = get_original_message_id(message.reply_to_message.message_id)
                    reply_to_message_id_in_receiver_chat = None
                    if original_reply_id:
                        reply_to_message_id_in_receiver_chat = get_echo_message_id(original_reply_id, receiver_tg_id)
                    if reply_to_message_id_in_receiver_chat:
                        try:
                            sent_message_to_receiver = await context.bot.send_sticker(
                                chat_id=receiver_tg_id,
                                sticker=message.sticker.file_id,
                                reply_markup=receiver_reply_markup,
                                reply_to_message_id=reply_to_message_id_in_receiver_chat
                            )
                        except telegram.error.BadRequest as e:
                            if "Message to be replied not found" in str(e):
                                sent_message_to_receiver = await context.bot.send_sticker(
                                    chat_id=receiver_tg_id,
                                    sticker=message.sticker.file_id,
                                    reply_markup=receiver_reply_markup
                                )
                                save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                            else:
                                raise e
                    else:
                        sent_message_to_receiver = await context.bot.send_sticker(
                            chat_id=receiver_tg_id,
                            sticker=message.sticker.file_id,
                            reply_markup=receiver_reply_markup
                        )
                        save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                else:
                    sent_message_to_receiver = await context.bot.send_sticker(
                        chat_id=receiver_tg_id,
                        sticker=message.sticker.file_id,
                        reply_markup=receiver_reply_markup
                    )
                    save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
            elif message.document:
                if message.reply_to_message:
                    original_reply_id = get_original_message_id(message.reply_to_message.message_id)
                    reply_to_message_id_in_receiver_chat = None
                    if original_reply_id:
                        reply_to_message_id_in_receiver_chat = get_echo_message_id(original_reply_id, receiver_tg_id)
                    if reply_to_message_id_in_receiver_chat:
                        try:
                            sent_message_to_receiver = await context.bot.send_document(
                                chat_id=receiver_tg_id,
                                document=message.document.file_id,
                                caption=message.caption,
                                reply_markup=receiver_reply_markup,
                                reply_to_message_id=reply_to_message_id_in_receiver_chat
                            )
                        except telegram.error.BadRequest as e:
                            if "Message to be replied not found" in str(e):
                                sent_message_to_receiver = await context.bot.send_document(
                                    chat_id=receiver_tg_id,
                                    document=message.document.file_id,
                                    caption=message.caption,
                                    reply_markup=receiver_reply_markup
                                )
                                save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                            else:
                                raise e
                    else:
                        sent_message_to_receiver = await context.bot.send_document(
                            chat_id=receiver_tg_id,
                            document=message.document.file_id,
                            caption=message.caption,
                            reply_markup=receiver_reply_markup
                        )
                        save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                else:
                    sent_message_to_receiver = await context.bot.send_document(
                        chat_id=receiver_tg_id,
                        document=message.document.file_id,
                        caption=message.caption,
                        reply_markup=receiver_reply_markup
                    )
                    save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
            elif message.voice:
                if message.reply_to_message:
                    original_reply_id = get_original_message_id(message.reply_to_message.message_id)
                    reply_to_message_id_in_receiver_chat = None
                    if original_reply_id:
                        reply_to_message_id_in_receiver_chat = get_echo_message_id(original_reply_id, receiver_tg_id)
                    if reply_to_message_id_in_receiver_chat:
                        try:
                            sent_message_to_receiver = await context.bot.send_voice(
                                chat_id=receiver_tg_id,
                                voice=message.voice.file_id,
                                caption=message.caption,
                                reply_markup=receiver_reply_markup,
                                reply_to_message_id=reply_to_message_id_in_receiver_chat
                            )
                        except telegram.error.BadRequest as e:
                            if "Message to be replied not found" in str(e):
                                sent_message_to_receiver = await context.bot.send_voice(
                                    chat_id=receiver_tg_id,
                                    voice=message.voice.file_id,
                                    caption=message.caption,
                                    reply_markup=receiver_reply_markup
                                )
                                save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                            else:
                                raise e
                    else:
                        sent_message_to_receiver = await context.bot.send_voice(
                            chat_id=receiver_tg_id,
                            voice=message.voice.file_id,
                            caption=message.caption,
                            reply_markup=receiver_reply_markup
                        )
                        save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
                else:
                    sent_message_to_receiver = await context.bot.send_voice(
                        chat_id=receiver_tg_id,
                        voice=message.voice.file_id,
                        caption=message.caption,
                        reply_markup=receiver_reply_markup
                    )
                    save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
            if sent_message_to_receiver:
                save_message_link(message.message_id, sent_message_to_receiver.message_id, user.id, receiver_tg_id)
        except Exception as e:
            if "Button_user_privacy_restricted" not in str(e):
                print(f"Ошибка отправки сообщения пользователю {receiver_tg_id}: {e}")

# Обработка callback кнопок
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    data_parts = data.split('_')
    action = data_parts[0] if data_parts else None
    if data == "back_to_admin_panel":
        await show_admin_menu(query, context)
        return
    if data == "admin_show_banned":
        await show_banned_users(query, context)
        return
    if data == "admin_show_muted":
        await show_muted_users(query, context)
        return
    if action == "admin" and len(data_parts) >= 3 and data_parts[1] == "unban":
        try:
            target_user_id = int(data_parts[2])
            try:
                user_info = await context.bot.get_chat(target_user_id)
                user_name = getattr(user_info, 'first_name', 'Пользователь')
                user_display_name = get_display_name(target_user_id, user_name)
            except:
                user_name = "Пользователь"
                user_display_name = "Пользователь"
            unban_user(target_user_id)
            try:
                await context.bot.send_message(chat_id=target_user_id, text="✅ Вы были разбанены!")
            except Exception as e:
                print(f"Не удалось отправить уведомление разбаненному пользователю {target_user_id}: {e}")
            unban_notification_text = f"✅ Пользователь {user_display_name} (ID: {target_user_id}) был разбанен!"
            await broadcast(context, unban_notification_text)
            await query.message.edit_text(f"✅ Пользователь {user_name} (ID: {target_user_id}) разбанен!")
        except (ValueError, IndexError):
            await query.answer("❌ Ошибка: неверный ID пользователя")
        return
    if action == "admin" and len(data_parts) >= 3 and data_parts[1] == "unmute":
        try:
            target_user_id = int(data_parts[2])
            try:
                user_info = await context.bot.get_chat(target_user_id)
                user_name = getattr(user_info, 'first_name', 'Пользователь')
                user_display_name = get_display_name(target_user_id, user_name)
            except:
                user_name = "Пользователь"
                user_display_name = "Пользователь"
            unmute_user(target_user_id)
            try:
                await context.bot.send_message(chat_id=target_user_id, text="✅ Вы были размучены!")
            except Exception as e:
                print(f"Не удалось отправить уведомление размученному пользователю {target_user_id}: {e}")
            unmute_notification_text = f"✅ Пользователь {user_display_name} (ID: {target_user_id}) был размучен!"
            await broadcast(context, unmute_notification_text)
            await query.message.edit_text(f"✅ Пользователь {user_name} (ID: {target_user_id}) размучен!")
        except (ValueError, IndexError):
            await query.answer("❌ Ошибка: неверный ID пользователя")
        return
    elif data == "admin_change_cooldown":
        if get_admin_level(query.from_user.id) < 3:
            await query.answer("🚫 У вас нет прав для изменения кулдауна!")
            return
        keyboard = [
            [InlineKeyboardButton("1 сек", callback_data="set_cooldown_1"), InlineKeyboardButton("5 сек", callback_data="set_cooldown_5"), InlineKeyboardButton("10 сек", callback_data="set_cooldown_10")],
            [InlineKeyboardButton("30 сек", callback_data="set_cooldown_30"), InlineKeyboardButton("60 сек", callback_data="set_cooldown_60")],
            [InlineKeyboardButton("Отключить", callback_data="set_cooldown_0")],
            [InlineKeyboardButton("Назад", callback_data="back_to_admin_panel")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.message.edit_text("Выберите новое значение кулдауна (в секундах):", reply_markup=reply_markup)
    elif action == "set" and len(data_parts) >= 3 and data_parts[1] == "cooldown":
        if get_admin_level(query.from_user.id) < 3:
            await query.answer("🚫 У вас нет прав для изменения кулдауна!")
            return
        try:
            seconds = int(data_parts[2])
            set_cooldown_base(seconds)
            old_cooldown = get_cooldown_base()
            if old_cooldown == seconds:
                notification_text = f"ℹ️ Базовый кулдаун остался прежним: {seconds} секунд"
            else:
                notification_text = f"⏱ Базовый кулдаун изменен с {old_cooldown} секунд на {seconds} секунд"
            await broadcast(context, notification_text)
            await query.message.edit_text(f"✅ {notification_text}")
        except (ValueError, IndexError):
            await query.answer("❌ Ошибка: неверное значение кулдауна")
    if action == "show" and len(data_parts) >= 3:
        sub_action = data_parts[1]
        try:
            target_id = int(data_parts[2])
        except (ValueError, IndexError):
            target_id = None
        if sub_action == "ban":
            if is_banned(target_id):
                await query.answer("🚫 Пользователь уже забанен!")
                return
            if is_admin(query.from_user.id) and target_id:
                context.user_data['banning_user_id'] = target_id
                keyboard = []
                for reason in BAN_REASONS:
                    keyboard.append([InlineKeyboardButton(reason, callback_data=f"ban_reason_{reason}")])
                keyboard.append([InlineKeyboardButton("📝 Другая причина", callback_data="ban_other_reason")])
                keyboard.append([InlineKeyboardButton("❌ Отмена", callback_data="cancel_action")])
                reply_markup = InlineKeyboardMarkup(keyboard)
                await query.message.reply_text("Выберите причину бана:", reply_markup=reply_markup)
            else:
                await query.answer("🚫 У вас нет прав администратора!")
        elif sub_action == "mute":
            if is_admin(query.from_user.id) and target_id:
                if is_banned(target_id):
                     await query.answer("🚫 Нельзя замутить забаненного пользователя!")
                     return
                context.user_data['muting_user_id'] = target_id
                keyboard = []
                for reason in MUTE_REASONS:
                    keyboard.append([InlineKeyboardButton(reason, callback_data=f"mute_reason_{reason}")])
                keyboard.append([InlineKeyboardButton("📝 Другая причина", callback_data="mute_other_reason")])
                keyboard.append([InlineKeyboardButton("❌ Отмена", callback_data="cancel_action")])
                reply_markup = InlineKeyboardMarkup(keyboard)
                await query.message.reply_text("Выберите причину мута:", reply_markup=reply_markup)
            else:
                await query.answer("🚫 У вас нет прав администратора!")
    elif action == "ban" and len(data_parts) >= 2 and data_parts[1] == "reason":
        if 'banning_user_id' in context.user_data:
            reason = "_".join(data_parts[2:])
            context.user_data['ban_reason'] = reason
            keyboard = []
            for time_text, hours in BAN_TIMES:
                callback_data = f"ban_time_{hours}" if hours > 0 else "ban_time_forever"
                keyboard.append([InlineKeyboardButton(time_text, callback_data=callback_data)])
            keyboard.append([InlineKeyboardButton("❌ Отмена", callback_data="cancel_action")])
            reply_markup = InlineKeyboardMarkup(keyboard)
            await query.message.edit_text("Выберите время бана:", reply_markup=reply_markup)
        else:
            await query.answer("❌ Ошибка: пользователь не выбран")
    elif action == "mute" and len(data_parts) >= 2 and data_parts[1] == "reason":
        if 'muting_user_id' in context.user_data:
            reason = "_".join(data_parts[2:])
            context.user_data['mute_reason'] = reason
            keyboard = []
            for time_text, hours in MUTE_TIMES:
                callback_data = f"mute_time_{hours}" if hours > 0 else "mute_time_forever"
                keyboard.append([InlineKeyboardButton(time_text, callback_data=callback_data)])
            keyboard.append([InlineKeyboardButton("❌ Отмена", callback_data="cancel_action")])
            reply_markup = InlineKeyboardMarkup(keyboard)
            await query.message.edit_text("Выберите время мута:", reply_markup=reply_markup)
        else:
            await query.answer("❌ Ошибка: пользователь не выбран")
    elif data == "ban_other_reason":
        if 'banning_user_id' in context.user_data:
            context.user_data['waiting_for_ban_reason'] = True
            await query.message.edit_text("Введите причину бана:")
        else:
            await query.answer("❌ Ошибка: пользователь не выбран")
    elif data == "mute_other_reason":
        if 'muting_user_id' in context.user_data:
            context.user_data['waiting_for_mute_reason'] = True
            await query.message.edit_text("Введите причину мута:")
        else:
            await query.answer("❌ Ошибка: пользователь не выбран")
    elif action == "ban" and len(data_parts) >= 2 and data_parts[1] == "time":
        if 'banning_user_id' in context.user_data and 'ban_reason' in context.user_data:
            target_user_id = context.user_data['banning_user_id']
            reason = context.user_data['ban_reason']
            admin_user = query.from_user
            if data_parts[2] == "forever":
                duration = 0
                time_text = "навсегда"
            else:
                try:
                    duration = float(data_parts[2])
                except ValueError:
                    duration = 0
                if duration >= 24:
                    time_text = f"на {int(duration/24)} дней"
                else:
                    time_text = f"на {duration} часов"
            try:
                user_info = await context.bot.get_chat(target_user_id)
                user_name = getattr(user_info, 'first_name', 'Пользователь')
                user_display_name = get_display_name(target_user_id, user_name)
            except:
                user_name = "Пользователь"
                user_display_name = "Пользователь"
            if duration == 0:
                ban_notification_text = f"🚫 Пользователю {user_display_name} (ID: {target_user_id}) выдан бан навсегда!\nПричина: {reason}"
            else:
                ban_notification_text = f"🚫 Пользователю {user_display_name} (ID: {target_user_id}) выдан бан {time_text}!\nПричина: {reason}"
            ban_user(target_user_id, admin_user.id, reason, duration)
            try:
                if duration == 0:
                    await context.bot.send_message(chat_id=target_user_id, text=f"🚫 Вы были забанены навсегда!\nПричина: {reason}")
                else:
                    await context.bot.send_message(chat_id=target_user_id, text=f"🚫 Вы были забанены {time_text}!\nПричина: {reason}")
            except Exception as e:
                print(f"Не удалось отправить уведомление забаненному пользователю {target_user_id}: {e}")
            await broadcast(context, ban_notification_text)
            if duration == 0:
                await query.message.edit_text(f"🚫 Пользователь {user_name} (ID: {target_user_id}) забанен навсегда!\nПричина: {reason}")
            else:
                await query.message.edit_text(f"🚫 Пользователь {user_name} (ID: {target_user_id}) забанен {time_text}!\nПричина: {reason}")
            if 'banning_user_id' in context.user_data:
                del context.user_data['banning_user_id']
            if 'ban_reason' in context.user_data:
                del context.user_data['ban_reason']
        else:
            await query.answer("❌ Ошибка: недостаточно данных")
    elif action == "mute" and len(data_parts) >= 2 and data_parts[1] == "time":
        if 'muting_user_id' in context.user_data and 'mute_reason' in context.user_data:
            target_user_id = context.user_data['muting_user_id']
            reason = context.user_data['mute_reason']
            admin_user = query.from_user
            if data_parts[2] == "forever":
                duration = 0
                time_text = "навсегда"
            else:
                try:
                    duration = float(data_parts[2])
                except ValueError:
                    duration = 0
                if duration >= 24:
                    time_text = f"на {int(duration/24)} дней"
                elif duration >= 1:
                    time_text = f"на {duration} часов"
                else:
                    time_text = f"на {int(duration*60)} минут"
            try:
                user_info = await context.bot.get_chat(target_user_id)
                user_name = getattr(user_info, 'first_name', 'Пользователь')
                user_display_name = get_display_name(target_user_id, user_name)
            except:
                user_name = "Пользователь"
                user_display_name = "Пользователь"
            if duration == 0:
                mute_notification_text = f"🔇 Пользователю {user_display_name} (ID: {target_user_id}) выдан мут навсегда!\nПричина: {reason}"
            else:
                mute_notification_text = f"🔇 Пользователю {user_display_name} (ID: {target_user_id}) выдан мут {time_text}!\nПричина: {reason}"
            mute_user(target_user_id, admin_user.id, reason, duration)
            try:
                if duration == 0:
                    await context.bot.send_message(chat_id=target_user_id, text=f"🔇 Вы были замучены навсегда!\nПричина: {reason}")
                else:
                    await context.bot.send_message(chat_id=target_user_id, text=f"🔇 Вы были замучены {time_text}!\nПричина: {reason}")
            except Exception as e:
                print(f"Не удалось отправить уведомление замученному пользователю {target_user_id}: {e}")
            await broadcast(context, mute_notification_text)
            if duration == 0:
                await query.message.edit_text(f"🔇 Пользователь {user_name} (ID: {target_user_id}) замучен навсегда!\nПричина: {reason}")
            else:
                await query.message.edit_text(f"🔇 Пользователь {user_name} (ID: {target_user_id}) замучен {time_text}!\nПричина: {reason}")
            if 'muting_user_id' in context.user_data:
                del context.user_data['muting_user_id']
            if 'mute_reason' in context.user_data:
                del context.user_data['mute_reason']
        else:
            await query.answer("❌ Ошибка: недостаточно данных")
    elif data == "cancel_action":
        await query.message.delete()
        keys_to_delete = ['banning_user_id', 'muting_user_id', 'ban_reason', 'mute_reason',
                         'waiting_for_ban_reason', 'waiting_for_mute_reason']
        for key in keys_to_delete:
            if key in context.user_data:
                del context.user_data[key]
    elif data == "toggle_silent":
        if is_admin(query.from_user.id):
            silent_mode = get_silent_mode()
            set_silent_mode(not silent_mode)
            silent_status = "выключен" if silent_mode else "включен"
            await query.message.edit_text(f"""⚙️ Настройки:
🔇 Тихий режим: {silent_status}""")
        else:
            await query.answer("🚫 У вас нет прав администратора!")
    elif data == "admin_toggle_silent":
        silent_mode = get_silent_mode()
        set_silent_mode(not silent_mode)
        silent_status = "выключен" if silent_mode else "включен"
        await query.message.edit_text(f"""🛡️ Админ панель:
🔇 Тихий режим: {silent_status}""")
    elif action == "profile":
        if len(data_parts) > 1:
            try:
                target_id = int(data_parts[1])
                user = get_user(target_id)
                if user:
                    name = user[3] or user[2] or "Не указано"
                    await query.message.reply_text(f"""👤 Профиль:
Имя: {name}
Сообщений: {user[4]}
Уровень: {user[5]}""")
            except (ValueError, IndexError):
                pass
    elif action == "delete":
        if len(data_parts) > 1:
            try:
                message_id = int(data_parts[1])
                await query.message.delete()
                await query.answer("🗑 Сообщение удалено")
            except (ValueError, IndexError):
                await query.answer("❌ Ошибка удаления")
    elif data == "change_nickname":
         context.user_data['awaiting_nickname_change'] = True
         await query.message.reply_text("Введите ваш новый никнейм (без символов @#$%^):")
    elif data == "delete_nickname":
        delete_custom_name(query.from_user.id)
        await query.message.reply_text("✅ Кастомный никнейм удален. Теперь используется имя из Telegram.")
        await show_profile_menu(update, context)
    elif action == "unignore" and len(data_parts) > 1:
        try:
            ignored_user_id = int(data_parts[1])
            user_id = query.from_user.id
            if remove_from_ignore_list(user_id, ignored_user_id):
                ignored_user = get_user(ignored_user_id)
                if ignored_user:
                    ignored_name = ignored_user[3] or ignored_user[2] or f"ID: {ignored_user_id}"
                else:
                    ignored_name = f"ID: {ignored_user_id}"
                await query.message.reply_text(f"✅ Вы перестали игнорировать пользователя {ignored_name}.")
                await show_ignore_list_menu(query, context)
            else:
                await query.answer("❌ Ошибка: пользователь не найден в списке игнорируемых")
        except (ValueError, IndexError):
            await query.answer("❌ Ошибка: неверный ID пользователя")

# Обработка ввода текста
async def handle_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text

    # Сначала проверяем, является ли сообщение нажатием кнопки меню
    if text in ["👤 Профиль", "⚙️ Настройки", "🔇 Игнорируемые", "🛡️ Админ панель"]:
        await handle_keyboard_message(update, context)
        return

    # Обработка ввода причины бана
    if context.user_data.get('waiting_for_ban_reason'):
        reason = update.message.text
        context.user_data['ban_reason'] = reason
        del context.user_data['waiting_for_ban_reason']
        keyboard = []
        for time_text, hours in BAN_TIMES:
            callback_data = f"ban_time_{hours}" if hours > 0 else "ban_time_forever"
            keyboard.append([InlineKeyboardButton(time_text, callback_data=callback_data)])
        keyboard.append([InlineKeyboardButton("❌ Отмена", callback_data="cancel_action")])
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text("Выберите время бана:", reply_markup=reply_markup)
        return

    # Обработка ввода причины мута
    elif context.user_data.get('waiting_for_mute_reason'):
        reason = update.message.text
        context.user_data['mute_reason'] = reason
        del context.user_data['waiting_for_mute_reason']
        keyboard = []
        for time_text, hours in MUTE_TIMES:
            callback_data = f"mute_time_{hours}" if hours > 0 else "mute_time_forever"
            keyboard.append([InlineKeyboardButton(time_text, callback_data=callback_data)])
        keyboard.append([InlineKeyboardButton("❌ Отмена", callback_data="cancel_action")])
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text("Выберите время мута:", reply_markup=reply_markup)
        return

    # Обработка ввода нового никнейма
    elif context.user_data.get('awaiting_nickname_change'):
        name = update.message.text.strip()
        if re.search(r'[@#$%^&*]', name):
            await update.message.reply_text("🚫 Имя содержит запрещённые символы!")
        else:
            set_custom_name(update.effective_user.id, name)
            await update.message.reply_text("✅ Никнейм успешно установлен!")
        if 'awaiting_nickname_change' in context.user_data:
            del context.user_data['awaiting_nickname_change']
        return

    # Если не кнопка и не ввод — отправляем как сообщение в чат
    await handle_chat_message(update, context)

# Установка кастомного имени (устаревший метод)
async def set_name_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Введите ваше новое имя (без символов @#$%^):")
    return SET_NAME

async def set_name_process(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if re.search(r'[@#$%^&*]', name):
        await update.message.reply_text("🚫 Имя содержит запрещённые символы!")
        return ConversationHandler.END
    set_custom_name(update.effective_user.id, name)
    await update.message.reply_text("✅ Имя успешно установлено!")
    keyboard = get_main_keyboard(update.effective_user.id)
    await update.message.reply_text("Имя установлено!", reply_markup=keyboard)
    return ConversationHandler.END

async def set_name_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отменено.")
    keyboard = get_main_keyboard(update.effective_user.id)
    await update.message.reply_text("Отменено", reply_markup=keyboard)
    return ConversationHandler.END

# Команды для разбана/размута
async def unban_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("🚫 У вас нет прав администратора!")
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("⚠️ Ответьте на сообщение пользователя, которого хотите разбанить!")
        return
    original_message = update.message.reply_to_message
    if hasattr(original_message, 'from_user'):
        target_user_id = original_message.from_user.id
        target_user_name = original_message.from_user.first_name
        target_user_display_name = get_display_name(target_user_id, target_user_name)
    else:
        target_user_id = update.effective_user.id
        target_user_name = "Пользователь"
        target_user_display_name = "Пользователь"
    unban_user(target_user_id)
    try:
        await context.bot.send_message(chat_id=target_user_id, text="✅ Вы были разбанены!")
    except Exception as e:
        print(f"Не удалось отправить уведомление разбаненному пользователю {target_user_id}: {e}")
    unban_notification_text = f"✅ Пользователь {target_user_display_name} (ID: {target_user_id}) был разбанен!"
    await broadcast(context, unban_notification_text)
    await update.message.reply_text(f"✅ Пользователь {target_user_name} (ID: {target_user_id}) разбанен!")

async def unmute_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("🚫 У вас нет прав администратора!")
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("⚠️ Ответьте на сообщение пользователя, которого хотите размутить!")
        return
    original_message = update.message.reply_to_message
    if hasattr(original_message, 'from_user'):
        target_user_id = original_message.from_user.id
        target_user_name = original_message.from_user.first_name
        target_user_display_name = get_display_name(target_user_id, target_user_name)
    else:
        target_user_id = update.effective_user.id
        target_user_name = "Пользователь"
        target_user_display_name = "Пользователь"
    unmute_user(target_user_id)
    try:
        await context.bot.send_message(chat_id=target_user_id, text="✅ Вы были размучены!")
    except Exception as e:
        print(f"Не удалось отправить уведомление размученному пользователю {target_user_id}: {e}")
    unmute_notification_text = f"✅ Пользователь {target_user_display_name} (ID: {target_user_id}) был размучен!"
    await broadcast(context, unmute_notification_text)
    await update.message.reply_text(f"✅ Пользователь {target_user_name} (ID: {target_user_id}) размучен!")

# Основная функция
def main():
    init_db()
    if TOKEN == "ВАШ_РЕАЛЬНЫЙ_ТОКЕН_ЗДЕСЬ" or not TOKEN:
        print("⚠️ Пожалуйста, вставьте ваш реальный токен бота в переменную TOKEN!")
        return
    app = Application.builder().token(TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[CommandHandler('setname', set_name_start)],
        states={SET_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, set_name_process)]},
        fallbacks=[CommandHandler('cancel', set_name_cancel)]
    )

    # Команды — ДОЛЖНЫ БЫТЬ ДО ОБЩЕГО ТЕКСТОВОГО ОБРАБОТЧИКА
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("ignore", ignore_command))
    app.add_handler(CommandHandler("unignore", unignore_command))
    app.add_handler(CommandHandler("unban", unban_command))
    app.add_handler(CommandHandler("unmute", unmute_command))
    app.add_handler(conv_handler)

    # Callback-кнопки
    app.add_handler(CallbackQueryHandler(button_handler))

    # ЕДИНСТВЕННЫЙ обработчик текста (без команд!)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_input))

    # Медиа
    app.add_handler(MessageHandler(filters.PHOTO, handle_chat_message))
    app.add_handler(MessageHandler(filters.VIDEO, handle_chat_message))
    app.add_handler(MessageHandler(filters.AUDIO, handle_chat_message))
    app.add_handler(MessageHandler(filters.Sticker.ALL, handle_chat_message))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_chat_message))
    app.add_handler(MessageHandler(filters.VOICE, handle_chat_message))

    print("🚀 Бот запущен!")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()