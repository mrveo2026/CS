import os
import asyncio
import html
import time
import sys
import aiohttp
import json
import importlib
from telebot.async_telebot import AsyncTeleBot
from telebot import types
import agate
from agate import Tele

from bins import bin_result, load_bin_data

load_bin_data()

# --- CONFIGURATION ---
TOKEN = '8732633493:AAH9KqxUhUvbZ5Zo0qw5EcdOWhjFtpk0wq0'
bot = AsyncTeleBot(TOKEN, parse_mode="HTML")

OWNER_ID = '5831292144'
OWNER_TAG = '@yaegyi_69'
ADMIN_URL = 'https://t.me/yaegyi_69'
CONCURRENT_LIMIT = 4
DB_FILE = "users_db.json"

# Global states for tracking
user_processing = {}  
user_stop_events = {} 

# --- Proxy Reload State ---
pending_reload = False

# --- DATABASE HELPERS (JSON) ---
def load_db():
    """Loads user data from JSON file."""
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, "r") as f: return json.load(f)
        except: return {}
    return {}

def save_db(data):
    """Saves user data to JSON file."""
    with open(DB_FILE, "w") as f:
        json.dump(data, f, indent=4)

def get_user_data(user_id):
    """Retrieves specific user data."""
    db = load_db()
    return db.get(str(user_id))

def sync_user_data(user):
    """
    Synchronizes Telegram username with the database.
    Updates the DB if the username has changed since last use.
    """
    db = load_db()
    uid = str(user.id)
    display_tag = f"@{user.username}" if user.username else f"@user_{user.id}"
    
    if uid in db:
        if db[uid].get("username") != display_tag:
            db[uid]["username"] = display_tag
            save_db(db)
    else:
        # Register new user if not in DB
        db[uid] = {"id": user.id, "username": display_tag, "credits": 0}
        save_db(db)
    return display_tag

def update_credits(user_id, amount):
    """Updates user credits (addition or deduction)."""
    db = load_db()
    uid = str(user_id)
    if uid in db:
        db[uid]["credits"] += amount
        if db[uid]["credits"] < 0: db[uid]["credits"] = 0
        save_db(db)
        return db[uid]["credits"]
    return None

# --- UI HELPERS ---
def get_progress_bar(percent):
    """Generates a visual progress bar string."""
    done = int(percent / 10)
    remain = 10 - done
    bar = "▰" * done + "▱" * remain
    return f"{bar} {percent:.1f}%"

async def send_error_log(chat_id, user_id):
    """Sends the error log file to the user if it exists."""
    filename = f"error-{user_id}.txt"
    if os.path.exists(filename):
        try:
            with open(filename, "rb") as f:
                await bot.send_document(chat_id, f, caption=f"⚠️ Unknown/Error Log (ID: {user_id})")
            os.remove(filename)
        except: pass

# --- KEYBOARDS ---
def get_start_keyboard():
    """Generates the main interactive keyboard for /start."""
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("💰 Pricing", callback_data="user_pricing"),
        types.InlineKeyboardButton("👤 My Info", callback_data="user_info")
    )
    kb.add(types.InlineKeyboardButton("👨‍💻 Admin", url=ADMIN_URL))
    return kb

# --- GATEWAY MANAGEMENT ---
adding_gw_users = [] 
gw_msg_ids = {} 

def load_gw_list():
    try:
        if os.path.exists("gateways.json"):
            with open("gateways.json", "r") as f: return json.load(f)
    except: pass
    return []

def save_gw_list(gw_list):
    with open("gateways.json", "w") as f:
        json.dump(gw_list, f, indent=4)

def gen_gw_keyboard():
    gw_list = load_gw_list()
    kb = types.InlineKeyboardMarkup(row_width=2)
    btns = [types.InlineKeyboardButton(f"⚙️ {name}", callback_data=f"manage_{name}") for name in gw_list]
    kb.add(*btns)
    kb.row(
        types.InlineKeyboardButton("➕ Add New", callback_data="add_gw"),
        types.InlineKeyboardButton("⬅️ Back", callback_data="back_to_admin_help")
    )
    kb.row(types.InlineKeyboardButton("❌ Close", callback_data="close_gw"))
    return kb

# ========== RELOAD HANDLERS ==========

@bot.message_handler(commands=["reload"])
async def reload_with_choice(message):
    """Reload with options: agate module or proxies only"""
    if str(message.from_user.id) != OWNER_ID:
        await bot.reply_to(message, "❌ Admin only command.")
        return
    
    # Create inline keyboard for reload options
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("🔄 Full Reload (agate)", callback_data="reload_full"),
        types.InlineKeyboardButton("🌐 Reload Proxies Only", callback_data="reload_proxies"),
        types.InlineKeyboardButton("❌ Cancel", callback_data="reload_cancel")
    )
    
    # Check if there are active processes
    active_count = sum(1 for active in user_processing.values() if active)
    
    status_text = (
        f"🛠 **Reload Options**\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🟢 Active processes: {active_count}\n"
        f"━━━━━━━━━━━━━━━━━━\n\n"
        f"🔹 <b>Full Reload</b> - Reload entire agate module\n"
        f"   (Gateways, proxies, all functions)\n\n"
        f"🔹 <b>Proxies Only</b> - Reset proxy pool only\n"
        f"   (Faster, no gateway changes)\n\n"
        f"⚠️ Active processes will continue normally"
    )
    
    await bot.reply_to(message, status_text, reply_markup=kb, parse_mode="HTML")


@bot.message_handler(commands=["proxy_status"])
async def proxy_status_cmd(message):
    """Check current proxy status in agate"""
    if str(message.from_user.id) != OWNER_ID:
        return
    
    status_lines = []
    
    # Check agate proxy state
    if hasattr(agate, '_proxy_pool'):
        status_lines.append(f"🌐 _proxy_pool: {'Loaded' if agate._proxy_pool else 'Empty'}")
    else:
        status_lines.append(f"🌐 _proxy_pool: Not found")
    
    if hasattr(agate, '_proxy_last_loaded'):
        status_lines.append(f"🕐 Last loaded: {agate._proxy_last_loaded}")
    
    # Check proxies.txt exists
    proxy_file = os.path.exists("proxies.txt")
    status_lines.append(f"📁 proxies.txt: {'Found' if proxy_file else 'Missing'}")
    
    # Count proxies if file exists
    if proxy_file:
        try:
            with open("proxies.txt", "r") as f:
                proxy_count = len([ln for ln in f if ln.strip() and not ln.startswith("#")])
            status_lines.append(f"📊 Proxy count: {proxy_count}")
        except:
            pass
    
    status_text = (
        f"🔍 **Proxy Status**\n"
        f"━━━━━━━━━━━━━━━━━━\n" +
        "\n".join(status_lines) +
        f"\n━━━━━━━━━━━━━━━━━━\n"
        f"💡 Use /reload to reload proxies"
    )
    
    await bot.reply_to(message, status_text, parse_mode="HTML")


async def perform_proxy_reload(call, chat_id, msg_id, active_count=0):
    """Reload proxies only - reset agate's proxy pool"""
    
    await bot.edit_message_text(
        f"🌐 **Reloading Proxies...**\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🟢 Active processes: {active_count}\n"
        f"⏳ Clearing proxy cache...",
        chat_id, msg_id
    )
    
    try:
        # Reset proxy pool in agate
        if hasattr(agate, '_proxy_pool'):
            agate._proxy_pool = None
            print("✅ agate._proxy_pool cleared")
        
        # Reset proxy_last_loaded if exists
        if hasattr(agate, '_proxy_last_loaded'):
            agate._proxy_last_loaded = 0
            print("✅ agate._proxy_last_loaded reset")
        
        # Verify proxies.txt exists
        proxy_file_exists = os.path.exists("proxies.txt")
        
        await bot.edit_message_text(
            f"✅ **Proxies Reloaded!**\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"📁 proxies.txt: {'Found' if proxy_file_exists else 'Not found'}\n"
            f"🔄 Proxy cache: Cleared\n"
            f"💡 Next check will load fresh proxies\n"
            f"━━━━━━━━━━━━━━━━━━",
            chat_id, msg_id, parse_mode="HTML"
        )
        
    except Exception as e:
        await bot.edit_message_text(
            f"❌ **Proxy reload failed!**\n`{str(e)}`",
            chat_id, msg_id, parse_mode="HTML"
        )


async def perform_full_reload(call, chat_id, msg_id, force=False):
    """Full agate module reload"""
    
    await bot.edit_message_text(
        f"🔄 **Reloading agate module...**\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"⏳ Please wait...",
        chat_id, msg_id
    )
    
    try:
        # Reload agate module
        importlib.reload(agate)
        
        # Re-import Tele function after reload
        from agate import Tele
        
        # Update the global Tele reference
        globals()['Tele'] = Tele
        
        # Reset proxy pool
        if hasattr(agate, '_proxy_pool'):
            agate._proxy_pool = None
        
        await bot.edit_message_text(
            f"✅ **Full Reload Completed!**\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"📦 agate.py: Reloaded\n"
            f"🌐 Proxy pool: Reset\n"
            f"🔌 Gateways: Ready\n"
            f"━━━━━━━━━━━━━━━━━━",
            chat_id, msg_id, parse_mode="HTML"
        )
        
    except Exception as e:
        await bot.edit_message_text(
            f"❌ **Full reload failed!**\n`{str(e)}`",
            chat_id, msg_id, parse_mode="HTML"
        )


async def perform_wait_reload(call, chat_id, msg_id):
    """Wait for active processes to finish, then reload"""
    global pending_reload
    
    pending_reload = True
    start_time = asyncio.get_event_loop().time()
    MAX_WAIT_SECONDS = 300  # 5 minutes max
    
    active_count = sum(1 for active in user_processing.values() if active)
    
    await bot.edit_message_text(
        f"⏳ **Waiting for active processes...**\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Active: {active_count} process(es)\n"
        f"Timeout: {MAX_WAIT_SECONDS // 60} minutes\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Will reload automatically when done or timeout.",
        chat_id, msg_id, parse_mode="HTML"
    )
    
    # Wait in background
    asyncio.create_task(wait_and_reload_with_timeout(chat_id, msg_id, start_time, MAX_WAIT_SECONDS))


async def wait_and_reload_with_timeout(chat_id, msg_id, start_time, max_wait):
    """Background task with timeout"""
    global pending_reload
    
    while any(user_processing.values()):
        elapsed = asyncio.get_event_loop().time() - start_time
        if elapsed >= max_wait:
            # Timeout reached - force reload anyway
            await bot.send_message(
                chat_id,
                f"⚠️ **Timeout reached ({max_wait // 60} minutes)!**\n"
                f"Forcing reload...\n"
                f"(Some processes may be affected)",
                parse_mode="HTML"
            )
            break
        await asyncio.sleep(2)
    
    pending_reload = False
    
    # Perform reload
    try:
        importlib.reload(agate)
        
        if hasattr(agate, '_proxy_pool'):
            agate._proxy_pool = None
        
        await bot.send_message(
            chat_id,
            f"✅ **Auto-Reload Completed!**\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"📦 agate.py: Reloaded\n"
            f"🌐 Proxy pool: Reset\n"
            f"━━━━━━━━━━━━━━━━━━",
            parse_mode="HTML"
        )
    except Exception as e:
        await bot.send_message(
            chat_id,
            f"❌ **Auto-Reload failed!**\n`{str(e)}`",
            parse_mode="HTML"
        )


# ========== GATEWAY CALLBACKS ==========

@bot.callback_query_handler(func=lambda call: call.data.startswith(('manage_', 'confirm_del_', 'add_gw', 'close_gw', 'back_to_list_', 'back_to_admin_help', 'reload_', 'wait_reload_')))
async def handle_gw_callbacks(call):
    if str(call.from_user.id) != OWNER_ID: 
        return
    
    data = call.data
    chat_id = call.message.chat.id
    mid = call.message.message_id
    
    # Handle reload callbacks
    if data.startswith(('reload_', 'wait_reload_')):
        await handle_reload_choice(call)
        return
    
    # Gateway management
    if data.startswith("manage_"):
        gw_name = data.split("_")[1]
        kb = types.InlineKeyboardMarkup()
        kb.row(
            types.InlineKeyboardButton(f"🗑 Delete {gw_name}", callback_data=f"confirm_del_{gw_name}"),
            types.InlineKeyboardButton("⬅️ Back", callback_data="back_to_list_")
        )
        await bot.edit_message_text(f"❓ Gateway **{gw_name}** ကို ဘာလုပ်ချင်သလဲ?", 
                                   chat_id, mid, reply_markup=kb, parse_mode="Markdown")

    elif data.startswith("confirm_del_"):
        gw_name = data.split("_")[2]
        gw_list = load_gw_list()
        if gw_name in gw_list:
            gw_list.remove(gw_name)
            save_gw_list(gw_list)
            await bot.answer_callback_query(call.id, f"✅ {gw_name} Deleted!")
            await bot.edit_message_text("🚀 **Gateway Management System**", 
                                       chat_id, mid, reply_markup=gen_gw_keyboard())

    elif data == "back_to_list_":
        await bot.edit_message_text("🚀 **Gateway Management System**", 
                                   chat_id, mid, reply_markup=gen_gw_keyboard())

    elif data == "back_to_admin_help":
        text = "<b>🛠 𝗔𝗱𝗺𝗶𝗻 𝗖𝗼𝗻𝘁𝗿𝗼𝗹 𝗣𝗮𝗻𝗲𝗹</b>\n━━━━━━━━━━━━━━━━━\n\n/add » Add credits to users\n/removecredit » Remove credits from users\n/checkcredit » Check credits of users\n/setcredit » Set credits for users\n\n━━━━━━━━━━━━━━━━━\n<i><b>Select a tool to manage:</b></i>"
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(types.InlineKeyboardButton("📊 Stats", callback_data="admin_stats_0"),
               types.InlineKeyboardButton("⚡ Live Users", callback_data="admin_live"))
        kb.add(types.InlineKeyboardButton("⚙️ Edit Gateways", callback_data="back_to_list_"))
        kb.add(types.InlineKeyboardButton("❌ Close", callback_data="menu_close_full"))
        await bot.edit_message_text(text, chat_id, mid, reply_markup=kb, parse_mode="HTML")

    elif data == "add_gw":
        if call.from_user.id not in adding_gw_users:
            adding_gw_users.append(call.from_user.id)
        
        sent_msg = await bot.send_message(chat_id, "⌨️ ထည့်သွင်းလိုသော **Gateway Name** ကို ပို့ပေးပါ။")
        gw_msg_ids[call.from_user.id] = sent_msg.message_id
        await bot.answer_callback_query(call.id)

    elif data == "close_gw":
        try:
            await bot.delete_message(chat_id, mid)
            if call.message.reply_to_message:
                await bot.delete_message(chat_id, call.message.reply_to_message.message_id)
        except: pass
        await bot.answer_callback_query(call.id)


async def handle_reload_choice(call):
    """Handle reload callback choices"""
    if str(call.from_user.id) != OWNER_ID:
        await bot.answer_callback_query(call.id, "❌ Admin only")
        return
    
    chat_id = call.message.chat.id
    msg_id = call.message.message_id
    data = call.data
    
    if data == "reload_cancel":
        await bot.edit_message_text("✅ Reload cancelled.", chat_id, msg_id)
        await bot.answer_callback_query(call.id)
        return
    
    # Check active processes
    active_count = sum(1 for active in user_processing.values() if active)
    
    if data == "reload_proxies":
        await perform_proxy_reload(call, chat_id, msg_id, active_count)
        
    elif data == "reload_full":
        if active_count > 0:
            # Ask for confirmation
            kb = types.InlineKeyboardMarkup()
            kb.row(
                types.InlineKeyboardButton("✅ Force Reload Now", callback_data="reload_full_force"),
                types.InlineKeyboardButton("⏳ Wait & Reload", callback_data="wait_reload"),
                types.InlineKeyboardButton("❌ Cancel", callback_data="reload_cancel")
            )
            
            await bot.edit_message_text(
                f"⚠️ **{active_count} active process(es) running!**\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"🔹 <b>Force Reload Now</b> - Reload immediately\n"
                f"   (May cause errors in running processes)\n\n"
                f"🔹 <b>Wait & Reload</b> - Reload after all complete\n"
                f"   (Safe, but may take time)\n\n"
                f"Choose an option:",
                chat_id, msg_id, reply_markup=kb, parse_mode="HTML"
            )
        else:
            await perform_full_reload(call, chat_id, msg_id, force=False)
            
    elif data == "wait_reload":
        await perform_wait_reload(call, chat_id, msg_id)
        
    elif data == "reload_full_force":
        await perform_full_reload(call, chat_id, msg_id, force=True)
    
    await bot.answer_callback_query(call.id)


@bot.message_handler(func=lambda message: message.from_user.id in adding_gw_users)
async def process_add_gw_async(message):
    if str(message.from_user.id) != OWNER_ID: 
        return
    
    user_id = message.from_user.id
    chat_id = message.chat.id

    # Delete user message
    try: 
        await bot.delete_message(chat_id, message.message_id)
    except: 
        pass

    # Delete bot's prompt message
    if user_id in gw_msg_ids:
        try: 
            await bot.delete_message(chat_id, gw_msg_ids[user_id])
        except: 
            pass
        del gw_msg_ids[user_id]

    new_gw = message.text.strip()
    
    # Cancel if command
    if new_gw.startswith('/'):
        if user_id in adding_gw_users:
            adding_gw_users.remove(user_id)
        return

    gw_list = load_gw_list()
    
    if new_gw in gw_list:
        await bot.send_message(chat_id, f"⚠️ `{new_gw}` က ရှိပြီးသားဖြစ်ပါတယ်။", parse_mode="Markdown")
    else:
        gw_list.append(new_gw)
        save_gw_list(gw_list)
        
        await bot.send_message(
            chat_id, 
            f"✅ Gateway `{new_gw}` ကို ထည့်သွင်းပြီးပါပြီ။\n🚀 **Gateway Management System**", 
            reply_markup=gen_gw_keyboard(), 
            parse_mode="Markdown"
        )
    
    if user_id in adding_gw_users:
        adding_gw_users.remove(user_id)


# ========== START COMMAND ==========

@bot.message_handler(commands=["start"])
async def start(message):
    """Handles the /start command with a welcome menu."""
    display_tag = sync_user_data(message.from_user)
    welcome = (
        f"👋 <b>Hello, {display_tag}!</b>\n\n"
        f"🤖 <b>Welcome to Mass Check Bot</b>\n"
    )
    await bot.reply_to(message, welcome, reply_markup=get_start_keyboard())


# ========== HELP COMMAND ==========

@bot.message_handler(commands=["help"])
async def help_command(message):
    user_id = message.from_user.id
    is_admin = str(user_id) == OWNER_ID

    if is_admin:
        text = "<b>🛠 𝗔𝗱𝗺𝗶𝗻 𝗖𝗼𝗻𝘁𝗿𝗼𝗹 𝗣𝗮𝗻𝗲𝗹</b>\n━━━━━━━━━━━━━━━━━\n\n/add » Add credits to users\n/removecredit » Remove credits from users\n/checkcredit » Check credits of users\n/setcredit » Set credits for users\n/reload » Reload agate or proxies\n/proxy_status » Check proxy status\n\n━━━━━━━━━━━━━━━━━\n<i><b>Select a tool to manage:</b></i>"
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(types.InlineKeyboardButton("📊 Stats", callback_data="admin_stats_0"),
               types.InlineKeyboardButton("⚡ Live Users", callback_data="admin_live"))
        kb.add(types.InlineKeyboardButton("⚙️ Edit Gateways", callback_data="back_to_list_"))
        kb.add(types.InlineKeyboardButton("❌ Close", callback_data="menu_close_full"))
        await bot.reply_to(message, text, reply_markup=kb)
    else:
        user_help_text = (
            "📖 <b>How to use the Bot</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "To start checking, please upload a TXT file containing cards in <code>cc|mm|yy|cvc</code> format.\n\n"
            "💡 <b>Rules & Information:</b>\n"
            "• <b>Cost:</b> 1 CC = 1 Credit.\n"
            "• <b>Auto-Refund:</b> Credits are automatically refunded for <b>Gate Errors</b>.\n"
            "• <b>Strict Policy:</b> Please avoid checking <b>Generated CCs</b>.\n"
            "━━━━━━━━━━━━━━━━━━"
        )
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("❌ Close", callback_data="close_simple"))
        await bot.reply_to(message, user_help_text, reply_markup=kb, parse_mode="HTML")


# ========== CORE CHECKER ==========

@bot.message_handler(content_types=["document"])
async def handle_doc(message):
    """Handle CC file upload with CREDIT PRE-CHECK"""
    
    display_tag = sync_user_data(message.from_user)
    user_id = message.from_user.id
    user_data = get_user_data(user_id)
    
    if user_processing.get(user_id):
        await bot.reply_to(message, "⏳ <b>You already have an active check!</b>", parse_mode="HTML")
        return

    is_admin = str(user_id) == OWNER_ID
    
    # Download and count CCs
    file_info = await bot.get_file(message.document.file_id)
    downloaded = await bot.download_file(file_info.file_path)
    lines = [l.strip() for l in downloaded.decode(errors='ignore').splitlines() if l.strip()]
    total_ccs = len(lines)
    
    if total_ccs == 0:
        await bot.reply_to(message, "❌ File is empty!")
        return
    
    # Credit Pre-Check
    if not is_admin:
        current_credits = user_data.get('credits', 0) if user_data else 0
        
        if current_credits < total_ccs:
            shortage = total_ccs - current_credits
            await bot.reply_to(
                message,
                f"❌ <b>Insufficient Credits!</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"📄 Required: <code>{total_ccs}</code>\n"
                f"💰 Your Balance: <code>{current_credits}</code>\n"
                f"⚠️ Shortage: <code>{shortage}</code>\n"
                f"━━━━━━━━━━━━━━━━━━",
                parse_mode="HTML"
            )
            return
        
        # DEDUCT UPFRONT
        new_balance = update_credits(user_id, -total_ccs)
        if new_balance is None or new_balance < 0:
            update_credits(user_id, total_ccs)
            await bot.reply_to(message, "❌ Credit deduction failed!", parse_mode="HTML")
            return
        
        deducted_credits = total_ccs
    else:
        deducted_credits = 0
    
    # Start processing
    user_processing[user_id] = True
    stop_event = asyncio.Event()
    user_stop_events[user_id] = stop_event
    
    start_ts = time.time()
    stats = {
        'ch': 0, 'cvv': 0, 'ccn': 0, 'tds': 0, 
        'lowfund': 0, 'dd': 0, 'err': 0, 
        'processed': 0,
        'refunded': 0,
    }
    
    ko_msg = await bot.reply_to(message, "⌛ Preparing...")
    ko_id = ko_msg.message_id
    
    try:
        semaphore = asyncio.Semaphore(CONCURRENT_LIMIT)
        
        async with aiohttp.ClientSession() as session:
            tasks = [asyncio.create_task(
                check_single_cc_new(
                    cc, stats, total_ccs, message, ko_id, semaphore, session, 
                    stop_event, user_id, display_tag, is_admin
                )
            ) for cc in lines]
            
            pending = tasks
            while pending and not stop_event.is_set():
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            
            if stop_event.is_set():
                for t in pending:
                    t.cancel()
                    
    finally:
        user_processing[user_id] = False
        
        # REFUND UNUSED CREDITS
        if not is_admin:
            processed_count = stats['processed']
            unused_ccs = total_ccs - processed_count
            
            if unused_ccs > 0:
                update_credits(user_id, unused_ccs)
                stats['refunded'] = unused_ccs
        
        # Get final balance
        final_db = get_user_data(user_id)
        final_bal = final_db.get('credits', 0) if not is_admin else "Unlimited"
        
        m, s = divmod(int(time.time() - start_ts), 60)
        status_text = "🛑 STOPPED" if stop_event.is_set() else "✅ COMPLETED"
        
        final_ui = (
            f"```\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"{status_text}\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 PROGRESS : {get_progress_bar(stats['processed']/total_ccs*100 if total_ccs > 0 else 0)}\n"
            f"💳 TOTAL    : {stats['processed']}/{total_ccs}\n"
            f"🔥 HIT      : {stats['ch']}\n"
            f"✅ LOW      : {stats['lowfund']}\n"
            f"✅ CVV      : {stats['cvv']}\n"
            f"✅ CCN      : {stats['ccn']}\n"
            f"✅ 3DS      : {stats['tds']}\n"
            f"🚫 DECLINE  : {stats['dd']}\n"
            f"⚠️ ERRORS   : {stats['err']}\n"
            f"💰 BALANCE  : {final_bal}\n"
            f"⏱️ RUN-TIME : {m}m {s}s\n"
            f"👤 USER     : {display_tag}\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"```"
        )
        
        try:
            await bot.edit_message_text(final_ui, message.chat.id, ko_id, reply_markup=None, parse_mode="Markdown")
        except:
            pass
        
        await send_error_log(message.chat.id, user_id)


async def check_single_cc_new(cc, stats, total, message, ko_id, semaphore, session, stop_event, user_id, display_tag, is_admin):
    """Single CC check with PROPER REFUND for errors"""
    
    if stop_event.is_set():
        return
    
    async with semaphore:
        if stop_event.is_set():
            return
        
        start_time = time.time()
        bin_details = bin_result(cc).strip()
        
        try:
            last, r_amount, gn = await Tele(cc)
            gate_success = True
        except Exception as e:
            last = f"GATE_ERROR: {str(e)}"
            r_amount, gn = "N/A", "N/A"
            gate_success = False
            
            if not is_admin:
                update_credits(user_id, 1)
                stats['refunded'] = stats.get('refunded', 0) + 1

        print(f"{last} | {r_amount} | {gn} - {display_tag}")
        
        execution_time = time.time() - start_time
        curr_time = time.strftime("%H:%M:%S")
        
        # Response analysis
        is_hit = any(word in str(last) for word in ['Successful!', 'appreciate', 'appreciated', 'Thank', 'redirectUrl', 'succeeded', 'Thanks', 'Gracias', 'redirect_url', 'Merci', 'hide_form', 'thank'])
        is_form_err = "Form Error" in str(last)
        
        if is_form_err:
            if not is_admin:
                update_credits(user_id, 1)
                stats['refunded'] = stats.get('refunded', 0) + 1
            
            stats['err'] += 1
            
            # Auto-remove gateway
            try:
                target_gw_name = str(gn).replace('G', 'gw')
                gw_list = load_gw_list()
                if target_gw_name in gw_list:
                    gw_list.remove(target_gw_name)
                    save_gw_list(gw_list)
                    auto_rm_msg = f"\n⚠️ Auto-Removed: {target_gw_name}"
                else:
                    auto_rm_msg = ""
            except:
                auto_rm_msg = ""
            
            err_msg = (f"⚠️ Form error in {gn}\n"
                       f"{auto_rm_msg}")
            
            try:
                await session.post("https://api.telegram.org/bot7934947368:AAGj5ieDqan1M_1iR6-IA3_rgD9zYq1BI-Y/sendMessage", 
                                   json={"chat_id": OWNER_ID, "text": err_msg, "parse_mode": "HTML"}, timeout=5)
            except:
                pass
            
            res_tag = ""
            
        else:
            is_cvv = any(word in str(last) for word in ['does not support', 'do_not_honor', 'transaction_not_allowed'])
            is_ccn = any(word in str(last) for word in ['security code is incorrect', 'incorrect_cvc', 'INVALID_CVC'])
            is_tds = any(word in str(last) for word in ['Verifying', 'requires_action', 'CompletePaymentChallenge', 'requires_source_action', 'action_required'])
            is_low = any(word in str(last) for word in ['insufficient funds', 'INSUFFICIENT_FUNDS', 'insufficient_funds', 'Payment Failed!'])
            common_declines = ['Your card was declined', 'generic_decline', 'fraudulent', 'try_again_later', 'stolen_card', 'lost_card', 'pickup_card', 'expired_card', 'invalid_account', 'Invalid account', 'expired', 'declined', 'security code is invalid', 'incorrect_number', 'card number is incorrect']
            
            if is_hit:
                res_tag = "𝐏𝐚𝐲𝐦𝐞𝐧𝐭 𝐒𝐮𝐜𝐜𝐞𝐬𝐬𝐟𝐮𝐥🔥"
                stats['ch'] += 1
            elif is_cvv:
                res_tag = "𝐂𝐕𝐕✅"
                stats['cvv'] += 1
            elif is_ccn:
                res_tag = "𝐂𝐂𝐍✅"
                stats['ccn'] += 1
            elif is_tds:
                res_tag = "𝟑𝐃𝐒✅"
                stats['tds'] += 1
            elif is_low:
                res_tag = "𝐈𝐧𝐬𝐮𝐟𝐟𝐢𝐜𝐢𝐞𝐧𝐭 𝐟𝐮𝐧𝐝𝐬✅"
                stats['lowfund'] += 1
            else:
                if any(word in str(last) for word in common_declines):
                    stats['dd'] += 1
                else:
                    if not is_admin:
                        update_credits(user_id, 1)
                        stats['refunded'] = stats.get('refunded', 0) + 1
                    
                    stats['err'] += 1
                    with open(f"error-{user_id}.txt", "a", encoding="utf-8") as ef:
                        ef.write(f"{cc} - ❌ {str(last)[:40]} | {curr_time}\n")
                res_tag = ""
        
        # Send result to user
        if res_tag and res_tag != "":
            await bot.reply_to(message, f"{res_tag}\n<code>{cc}</code>\n{bin_details}\n𝐆𝐚𝐭𝐞 : <b>{gn}</b> | 𝐀𝐦𝐨𝐮𝐧𝐭 : <b>${r_amount}</b>\n⏱️ <b>Time: {execution_time:.1f}s</b>")
        
        stats['processed'] += 1
        
        # Update UI
        if stats['processed'] % 10 == 0 or stats['processed'] == total:
            perc = (stats['processed'] / total) * 100
            bar = get_progress_bar(perc)
            
            if not is_admin:
                current_balance_data = get_user_data(user_id)
                current_balance = current_balance_data.get('credits', 0) if current_balance_data else 0
            else:
                current_balance = "Unlimited"
            
            ui_text = (
                f"```\n━━━━━━━━━━━━━━━━━━━━\n"
                f"🔄 PROCESSING... \n"
                f"📊 PROGRESS : {bar}\n"
                f"💳 TOTAL    : {stats['processed']}/{total}\n"
                f"💰 BALANCE  : {current_balance}\n"
                f"👤 USER     : {display_tag}\n"
                f"━━━━━━━━━━━━━━━━━━━━\n```"
            )
            kb = types.InlineKeyboardMarkup()
            kb.row(types.InlineKeyboardButton(f"🔥 HIT: {stats['ch']}", callback_data='r'), 
                   types.InlineKeyboardButton(f"✅ LOW: {stats['lowfund']}", callback_data='r'), 
                   types.InlineKeyboardButton(f"✅ CVV: {stats['cvv']}", callback_data='r'))
            kb.row(types.InlineKeyboardButton(f"✅ CCN: {stats['ccn']}", callback_data='r'), 
                   types.InlineKeyboardButton(f"✅ 3DS: {stats['tds']}", callback_data='r'), 
                   types.InlineKeyboardButton(f"🚫 DEC: {stats['dd']}", callback_data='r'))
            kb.row(types.InlineKeyboardButton(f"⚠️ ERROR: {stats['err']}", callback_data='r'), 
                   types.InlineKeyboardButton("🛑 STOP", callback_data=f"stop_{user_id}"))

            try:
                await bot.edit_message_text(ui_text, message.chat.id, ko_id, reply_markup=kb, parse_mode="Markdown")
            except:
                pass


# ========== UTILITY HANDLERS (CALLBACKS, PAGINATION, ADMIN UTILS) ==========

def format_stats_table(user_items, start_index):
    """Formats the user list into a clean table"""
    header = f"{'No.':<4}{'Username':<15} | {'User ID':<11} | {'Credits':<8}\n"
    separator = "-" * 44 + "\n"
    table_content = header + separator
    
    for idx, (uid, data) in enumerate(user_items, start=start_index + 1):
        u_name = data.get('username', 'N/A').replace("@", "")[:15]
        u_id = str(uid)
        u_crd = str(data.get('credits', 0))
        num_str = f"{idx}."
        table_content += f"{num_str:<4}{u_name:<15} | {u_id:<11} | {u_crd:<8}\n"
    
    return f"<pre>{table_content}</pre>"


@bot.callback_query_handler(func=lambda call: True)
async def callback_listener(call):
    is_admin = str(call.from_user.id) == OWNER_ID
    chat_id = call.message.chat.id
    mid = call.message.message_id

    # STOP CHECKING LOGIC
    if call.data.startswith("stop_"):
        target_user_id = int(call.data.split("_")[1])
        if call.from_user.id == target_user_id or is_admin:
            if target_user_id in user_stop_events:
                user_stop_events[target_user_id].set()
                await bot.answer_callback_query(call.id, "🛑 Stopping ...", show_alert=True)
            else:
                await bot.answer_callback_query(call.id, "⚠️ No Active Process.")
        else:
            await bot.answer_callback_query(call.id, "❌ Own Process Only.", show_alert=True)
        return

    # USER PRICING MENU
    if call.data == "user_pricing":
        pricing_text = (
            "<b>💰 𝗖𝗖 𝗖𝗵𝗲𝗰𝗸𝗲𝗿 𝗣𝗿𝗶𝗰𝗶𝗻𝗴 𝗣𝗹𝗮𝗻𝘀</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>USD (USDT)</b>\n"
            "• 1,300 Credits  - $1\n"
            "• 4,000 Credits  - $3\n"
            "• 7,000 Credits - $5\n\n"
            "<b>MMK (Kpay/Wave/AYA/UAB)</b>\n"
            "• 1,500 Credits  - 5,000 MMK\n"
            "• 3,000 Credits  - 10,000 MMK\n"
            "• 5,000 Credits - 15,000 MMK\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Contact <b>ADMIN</b> to buy credits."
        )
        kb = types.InlineKeyboardMarkup()
        kb.row(types.InlineKeyboardButton("⬅️ Back", callback_data="back_to_start"),
               types.InlineKeyboardButton("❌ Close", callback_data="close_simple"))
        await bot.edit_message_text(pricing_text, chat_id, mid, reply_markup=kb, parse_mode="HTML")

    # USER INFO MENU
    elif call.data == "user_info":
        data = get_user_data(call.from_user.id)
        info_text = (
            "<b>👤 𝗠𝘆 𝗔𝗰𝗰𝗼𝘂𝗻𝘁 𝗜𝗻𝗳𝗼𝗿𝗺𝗮𝘁𝗶𝗼𝗻</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"🆔 ID: <code>{call.from_user.id}</code>\n"
            f"👤 User: {html.escape(data.get('username', 'N/A'))}\n"
            f"💰 Credits: <code>{data.get('credits', 0)}</code>\n"
            f"📊 Rank: {'ADMIN' if is_admin else 'PREMIUM' if data.get('credits', 0) > 0 else 'FREE'}\n"
            "━━━━━━━━━━━━━━━━━━"
        )
        kb = types.InlineKeyboardMarkup()
        kb.row(types.InlineKeyboardButton("⬅️ Back", callback_data="back_to_start"),
               types.InlineKeyboardButton("❌ Close", callback_data="close_simple"))
        await bot.edit_message_text(info_text, chat_id, mid, reply_markup=kb, parse_mode="HTML")

    # ADMIN STATS (PAGINATION)
    elif call.data.startswith("admin_stats_") and is_admin:
        page = int(call.data.split('_')[2])
        PAGE_SIZE = 50
        db = load_db()
        users_list = [(u, d) for u, d in db.items() if u != str(OWNER_ID)]
        total_users = len(users_list)
        
        if total_users == 0:
            await bot.answer_callback_query(call.id, "No users found.")
            return

        start_idx = page * PAGE_SIZE
        end_idx = start_idx + PAGE_SIZE
        current_items = users_list[start_idx:end_idx]
        total_pages = (total_users + PAGE_SIZE - 1) // PAGE_SIZE
        
        header_text = (
            f"📊 <b>USER STATISTICS (Page {page+1}/{total_pages})</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👥 Total: {total_users}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
        )
        final_text = header_text + format_stats_table(current_items, start_idx)

        kb = types.InlineKeyboardMarkup()
        nav_btns = []
        if page > 0:
            nav_btns.append(types.InlineKeyboardButton("⬅️ Prev", callback_data=f"admin_stats_{page-1}"))
        if end_idx < total_users:
            nav_btns.append(types.InlineKeyboardButton("Next ➡️", callback_data=f"admin_stats_{page+1}"))
        
        if nav_btns: kb.row(*nav_btns)
        kb.row(types.InlineKeyboardButton("⬅️ Back", callback_data="back_to_help"),
               types.InlineKeyboardButton("❌ Close", callback_data="menu_close_full"))
        
        await bot.edit_message_text(final_text, chat_id, mid, reply_markup=kb, parse_mode="HTML")

    # BACK TO START
    elif call.data == "back_to_start":
        display_tag = f"@{call.from_user.username}" if call.from_user.username else f"User"
        welcome = f"👋 <b>Hello, {display_tag}!</b>\n\n🤖 <b>Welcome to Mass Check Bot</b>"
        await bot.edit_message_text(welcome, chat_id, mid, reply_markup=get_start_keyboard(), parse_mode="HTML")

    # BACK TO ADMIN HELP
    elif call.data == "back_to_help":
        text = "<b>🛠 𝗔𝗱𝗺𝗶𝗻 𝗖𝗼𝗻𝘁𝗿𝗼𝗹 𝗣𝗮𝗻𝗲𝗹</b>\n━━━━━━━━━━━━━━━━━\n\n/add » Add credits to users\n/removecredit » Remove credits from users\n/checkcredit » Check credits of users\n/setcredit » Set credits for users\n/reload » Reload agate or proxies\n/proxy_status » Check proxy status\n\n━━━━━━━━━━━━━━━━━\n<i><b>Select a tool to manage:</b></i>"
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("📊 Stats", callback_data="admin_stats_0"),
            types.InlineKeyboardButton("⚡ Live Users", callback_data="admin_live")
        )
        kb.add(types.InlineKeyboardButton("⚙️ Edit Gateways", callback_data="back_to_list_"))
        kb.add(types.InlineKeyboardButton("❌ Close", callback_data="menu_close_full"))
        await bot.edit_message_text(text, chat_id, mid, reply_markup=kb, parse_mode="HTML")

    # OTHER UTILS (CLOSE, LIVE)
    elif call.data == "close_simple":
        try: 
            await bot.delete_message(chat_id, mid)
        except: 
            pass

    elif call.data == "menu_close_full":
        try:
            await bot.delete_message(chat_id, mid)
            if call.message.reply_to_message:
                await bot.delete_message(chat_id, call.message.reply_to_message.message_id)
        except: 
            pass

    elif call.data == "admin_live" and is_admin:
        active_ids = [u for u, s in user_processing.items() if s]
        db = load_db()
        live_text = f"<b>🟢 LIVE USERS ({len(active_ids)})</b>\n━━━━━━━━━━━━━━━━━\n"
        if active_ids:
            live_text += "<pre>"
            for i, u_id in enumerate(active_ids, start=1):
                tag = db.get(str(u_id), {}).get('username', 'N/A').replace("@", "")
                live_text += f"({i}).{tag[:15]:<15} ({u_id})\n"
            live_text += "</pre>"
        else: 
            live_text += "🔴 No one is checking right now."
        
        kb = types.InlineKeyboardMarkup()
        kb.row(types.InlineKeyboardButton("⬅️ Back", callback_data="back_to_help"),
               types.InlineKeyboardButton("❌ Close", callback_data="menu_close_full"))
        await bot.edit_message_text(live_text, chat_id, mid, reply_markup=kb, parse_mode="HTML")


# ========== ADMIN CREDIT MANAGEMENT COMMANDS ==========

@bot.message_handler(commands=["removecredit"])
async def remove_credit_cmd(message):
    """Admin: Remove credits from user"""
    if str(message.from_user.id) != OWNER_ID:
        await bot.reply_to(message, "❌ You are not authorized to use this command.")
        return
    
    try:
        parts = message.text.split()
        target_id = None
        amount = None
        
        if message.reply_to_message:
            target_id = str(message.reply_to_message.from_user.id)
            if len(parts) >= 2:
                try:
                    amount = int(parts[1])
                except ValueError:
                    await bot.reply_to(message, "❌ Invalid amount. Please enter a number.")
                    return
            else:
                await bot.reply_to(message, "❌ Usage: Reply to user's message with <code>/removecredit &lt;amount&gt;</code>", parse_mode="HTML")
                return
        
        elif len(parts) == 3:
            target_id = parts[1]
            try:
                amount = int(parts[2])
            except ValueError:
                await bot.reply_to(message, "❌ Invalid amount. Please enter a number.")
                return
        
        else:
            await bot.reply_to(message, 
                "❌ <b>Usage:</b>\n"
                "• <code>/removecredit &lt;user_id&gt; &lt;amount&gt;</code>\n"
                "• Reply to user: <code>/removecredit &lt;amount&gt;</code>",
                parse_mode="HTML")
            return

        if amount <= 0:
            await bot.reply_to(message, "❌ Amount must be a positive number.")
            return

        db = load_db()
        if target_id not in db:
            await bot.reply_to(message, f"❌ User ID <code>{target_id}</code> not found in database.", parse_mode="HTML")
            return

        current_credits = db[target_id].get("credits", 0)
        new_credits = max(0, current_credits - amount)
        removed_amount = current_credits - new_credits
        
        db[target_id]["credits"] = new_credits
        save_db(db)

        username = db[target_id].get("username", "Unknown")
        await bot.reply_to(message,
            f"✅ <b>Credits Removed Successfully!</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👤 User: {username}\n"
            f"🆔 ID: <code>{target_id}</code>\n"
            f"📉 Removed: <code>{removed_amount}</code>\n"
            f"💰 Old Balance: <code>{current_credits}</code>\n"
            f"💰 New Balance: <code>{new_credits}</code>\n"
            f"━━━━━━━━━━━━━━━━━━",
            parse_mode="HTML")

        try:
            await bot.send_message(
                target_id,
                f"⚠️ <b>Credit Adjustment Notice</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"📉 Credits Removed: <code>{removed_amount}</code>\n"
                f"💰 New Balance: <code>{new_credits}</code>\n"
                f"━━━━━━━━━━━━━━━━━━\n",
                parse_mode="HTML"
            )
        except Exception:
            pass

    except Exception as e:
        await bot.reply_to(message, f"❌ Error: {str(e)}")


@bot.message_handler(commands=["add"])
async def add_credits_cmd(message):
    """Admin: Add credits to user"""
    if str(message.from_user.id) != OWNER_ID:
        return
    
    try:
        parts = message.text.split()
        target_id = None
        amount = None
        
        if message.reply_to_message:
            target_id = str(message.reply_to_message.from_user.id)
            if len(parts) >= 2:
                try:
                    amount = int(parts[1])
                except ValueError:
                    await bot.reply_to(message, "❌ Invalid amount.")
                    return
            else:
                await bot.reply_to(message, "❌ Usage: Reply to user with <code>/add &lt;amount&gt;</code>", parse_mode="HTML")
                return
        
        elif len(parts) == 3:
            target_id = parts[1]
            try:
                amount = int(parts[2])
            except ValueError:
                await bot.reply_to(message, "❌ Invalid amount.")
                return
        
        else:
            await bot.reply_to(message, "❌ Usage:\n• <code>/add &lt;user_id&gt; &lt;amount&gt;</code>\n• Reply to user: <code>/add &lt;amount&gt;</code>", parse_mode="HTML")
            return

        if amount <= 0:
            await bot.reply_to(message, "❌ Amount must be positive.")
            return

        db = load_db()
        if target_id not in db:
            await bot.reply_to(message, f"❌ User <code>{target_id}</code> not found.", parse_mode="HTML")
            return

        current = db[target_id].get("credits", 0)
        new_credits = current + amount
        db[target_id]["credits"] = new_credits
        save_db(db)

        username = db[target_id].get("username", "Unknown")
        await bot.reply_to(message,
            f"✅ <b>Credits Added!</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👤 User: {username}\n"
            f"➕ Added: <code>{amount}</code>\n"
            f"💰 New Balance: <code>{new_credits}</code>\n"
            f"━━━━━━━━━━━━━━━━━━",
            parse_mode="HTML")

        try:
            await bot.send_message(target_id,
                f"🎉 <b>Credit Top-up!</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"➕ Added: <code>{amount}</code>\n"
                f"💰 Balance: <code>{new_credits}</code>\n"
                f"━━━━━━━━━━━━━━━━━━",
                parse_mode="HTML")
        except:
            pass

    except Exception as e:
        await bot.reply_to(message, f"❌ Error: {str(e)}")


@bot.message_handler(commands=["checkcredit"])
async def check_credit_cmd(message):
    """Admin: Check user's credit"""
    if str(message.from_user.id) != OWNER_ID:
        return
    
    try:
        parts = message.text.split()
        
        if message.reply_to_message:
            target_id = str(message.reply_to_message.from_user.id)
        elif len(parts) == 2:
            target_id = parts[1]
        else:
            await bot.reply_to(message, "❌ Usage: <code>/checkcredit &lt;user_id&gt;</code> or reply to user's message", parse_mode="HTML")
            return

        db = load_db()
        if target_id not in db:
            await bot.reply_to(message, f"❌ User ID <code>{target_id}</code> not found.", parse_mode="HTML")
            return

        credits = db[target_id].get("credits", 0)
        username = db[target_id].get("username", "Unknown")
        
        await bot.reply_to(message,
            f"🔍 <b>User Credit Info</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👤 Username: {username}\n"
            f"🆔 User ID: <code>{target_id}</code>\n"
            f"💰 Credits: <code>{credits}</code>\n"
            f"━━━━━━━━━━━━━━━━━━",
            parse_mode="HTML")
            
    except Exception as e:
        await bot.reply_to(message, f"❌ Error: {str(e)}")


@bot.message_handler(commands=["setcredit"])
async def set_credit_cmd(message):
    """Admin: Set exact credit amount"""
    if str(message.from_user.id) != OWNER_ID:
        return
    
    try:
        parts = message.text.split()
        if len(parts) != 3:
            await bot.reply_to(message, "❌ Usage: <code>/setcredit &lt;user_id&gt; &lt;amount&gt;</code>", parse_mode="HTML")
            return
        
        target_id = parts[1]
        try:
            new_amount = int(parts[2])
        except ValueError:
            await bot.reply_to(message, "❌ Invalid amount. Please enter a number.")
            return
            
        if new_amount < 0:
            await bot.reply_to(message, "❌ Amount cannot be negative.")
            return
        
        db = load_db()
        if target_id not in db:
            await bot.reply_to(message, f"❌ User ID <code>{target_id}</code> not found.", parse_mode="HTML")
            return
        
        old_credits = db[target_id].get("credits", 0)
        db[target_id]["credits"] = new_amount
        save_db(db)
        
        username = db[target_id].get("username", "Unknown")
        await bot.reply_to(message,
            f"✅ <b>Credits Set Successfully</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👤 User: {username}\n"
            f"🆔 ID: <code>{target_id}</code>\n"
            f"📉 Old: <code>{old_credits}</code>\n"
            f"📈 New: <code>{new_amount}</code>\n"
            f"━━━━━━━━━━━━━━━━━━",
            parse_mode="HTML")
        
        try:
            await bot.send_message(target_id,
                f"🔄 <b>Credit Balance Updated by Admin</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"💰 New Balance: <code>{new_amount}</code> credits\n"
                f"━━━━━━━━━━━━━━━━━━",
                parse_mode="HTML")
        except:
            pass
            
    except Exception as e:
        await bot.reply_to(message, f"❌ Error: {str(e)}")


@bot.message_handler(commands=["broadcast"])
async def handle_broadcast_command(message):
    """Broadcasts a message and removes users who blocked the bot."""
    if str(message.from_user.id) != OWNER_ID: 
        return
    target_msg = message.reply_to_message
    if not target_msg:
        await bot.reply_to(message, "❌ Reply to the message you want to broadcast.")
        return
    
    db = load_db()
    all_users = [uid for uid in db.keys() if uid != str(OWNER_ID)]
    status_msg = await bot.send_message(message.chat.id, f"🚀 Broadcasting to {len(all_users)} users...")
    
    success, removed = 0, 0
    for user_id in all_users:
        try:
            await bot.copy_message(chat_id=user_id, from_chat_id=message.chat.id, message_id=target_msg.message_id)
            success += 1
        except Exception:
            if user_id in db:
                del db[user_id]
                removed += 1
        await asyncio.sleep(0.05)
    
    save_db(db)
    await bot.send_message(message.chat.id, f"✅ <b>Broadcast Finished!</b>\nSuccess: {success}\nRemoved (Failed/Blocked): {removed}")


@bot.message_handler(commands=["restart"])
async def restart_bot(message):
    if str(message.from_user.id) != OWNER_ID: 
        return
    await bot.reply_to(message, "🔄 Bot is restarting...")
    os.execl(sys.executable, sys.executable, *sys.argv)


# ========== LS_GW COMMAND ==========

@bot.message_handler(commands=["ls_gw"])
async def list_gateways_cmd(message):
    if str(message.from_user.id) != OWNER_ID: 
        return
    await bot.send_message(message.chat.id, "🚀 **Gateway Management System**\n", 
                           reply_markup=gen_gw_keyboard(), parse_mode="Markdown")


# ========== STARTUP ==========

async def main():
    print(">>> Mass Check Bot v2 Online - All Systems Operational")

    await bot.infinity_polling()

if __name__ == "__main__":
    try: 
        asyncio.run(main())
    except: 
        pass
