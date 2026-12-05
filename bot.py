import os
import logging
import psycopg2
import qrcode

from io import BytesIO
from decimal import Decimal, InvalidOperation

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup
)

from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters
)

# ==================================
# CONFIG
# ==================================

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL")
ADMIN_USERNAME = "Tivoxs"

NETWORKS = {
    "BEP20": "🟡 BEP20",
    "TRC20": "🟢 TRC20",
    "ERC20": "🔵 ERC20",
    "POLYGON": "🟣 Polygon",
    "SOLANA": "🟠 Solana",
    "APTOS": "🔴 Aptos",
    "TON": "🔵 TON",
    "NEAR": "⚫ NEAR"
}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ==================================
# DATABASE
# ==================================

def get_db():
    return psycopg2.connect(DATABASE_URL)


def init_db():

    with get_db() as conn:
        with conn.cursor() as cur:

            cur.execute("""
                CREATE TABLE IF NOT EXISTS wallets (
                    network TEXT PRIMARY KEY,
                    address TEXT NOT NULL
                )
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS deposits (
                    id SERIAL PRIMARY KEY,
                    user_id BIGINT NOT NULL,
                    username TEXT,
                    network TEXT NOT NULL,
                    amount NUMERIC(30,8) NOT NULL,
                    txid TEXT NOT NULL,
                    status TEXT DEFAULT 'PENDING',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(network, txid)
                )
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS balances (
                    user_id BIGINT PRIMARY KEY,
                    balance NUMERIC(30,8) DEFAULT 0
                )
            """)

            conn.commit()


# ==================================
# ADMIN CHECK
# ==================================

def is_admin(user):

    return (
        user is not None
        and user.id == ADMIN_ID
    )


# ==================================
# WALLET FUNCTIONS
# ==================================

def get_wallet(network):

    with get_db() as conn:
        with conn.cursor() as cur:

            cur.execute(
                "SELECT address FROM wallets WHERE network=%s",
                (network,)
            )

            result = cur.fetchone()

            return result[0] if result else None


def save_wallet(network, address):

    with get_db() as conn:
        with conn.cursor() as cur:

            cur.execute("""
                INSERT INTO wallets(network,address)
                VALUES(%s,%s)
                ON CONFLICT(network)
                DO UPDATE SET address=EXCLUDED.address
            """, (network, address))

            conn.commit()


# ==================================
# MAIN MENU
# ==================================

def main_menu():

    buttons = []

    for key, name in NETWORKS.items():

        buttons.append([
            InlineKeyboardButton(
                name,
                callback_data=f"net:{key}"
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            "👨‍💻 Contact Admin",
            url="https://t.me/Tivoxs"
        )
    ])

    return InlineKeyboardMarkup(buttons)


# ==================================
# START
# ==================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    text = """
💎 ASHU USDT DEPOSIT BOT

━━━━━━━━━━━━━━━━━━

Welcome to ASHU USDT DEPOSIT BOT.

Select your preferred USDT network.

━━━━━━━━━━━━━━━━━━

⚠️ Always select the correct network.
"""

    await update.message.reply_text(
        text,
        reply_markup=main_menu()
    )


# ==================================
# QR GENERATOR
# ==================================

def generate_qr(address):

    qr = qrcode.make(address)

    image = BytesIO()

    qr.save(image, format="PNG")

    image.seek(0)

    return image


# ==================================
# NETWORK CALLBACK
# ==================================

async def network_callback(update, context):

    query = update.callback_query

    await query.answer()

    network = query.data.split(":")[1]

    address = get_wallet(network)

    if not address:

        await query.message.reply_text(
            "❌ Address not available. Contact Admin."
        )

        return

    context.user_data["network"] = network

    keyboard = InlineKeyboardMarkup([

        [
            InlineKeyboardButton(
                "📋 Show Address",
                callback_data=f"address:{network}"
            )
        ],

        [
            InlineKeyboardButton(
                "💰 Submit Deposit",
                callback_data="submit"
            )
        ],

        [
            InlineKeyboardButton(
                "🔙 Back",
                callback_data="back"
            )
        ]

    ])

    qr = generate_qr(address)

    await query.message.reply_photo(
        photo=qr,
        caption=f"""
💎 ASHU USDT DEPOSIT

🌐 Network: {network}

📍 Wallet Address:

{address}

⚠️ Send ONLY USDT through {network}.

After payment, submit your deposit.
""",
        reply_markup=keyboard
    )


# ==================================
# OTHER CALLBACKS
# ==================================

async def callback_handler(update, context):

    query = update.callback_query

    await query.answer()

    data = query.data

    if data.startswith("net:"):

        await network_callback(update, context)

    elif data.startswith("address:"):

        network = data.split(":")[1]

        address = get_wallet(network)

        if address:
            await query.message.reply_text(
                f"📋 {network} ADDRESS:\n\n`{address}`",
                parse_mode="Markdown"
            )

    elif data == "back":

        await query.message.reply_text(
            "Select Network:",
            reply_markup=main_menu()
        )

    elif data == "submit":

        if not context.user_data.get("network"):

            await query.message.reply_text(
                "Please select a network first."
            )

            return

        context.user_data["step"] = "amount"

        await query.message.reply_text(
            "💰 Enter your deposited USDT amount:"
        )

    elif data.startswith("approve:"):

        if not is_admin(query.from_user):
            return

        deposit_id = int(data.split(":")[1])

        await approve_deposit(
            query, context, deposit_id
        )

    elif data.startswith("reject:"):

        if not is_admin(query.from_user):
            return

        deposit_id = int(data.split(":")[1])

        await reject_deposit(
            query, context, deposit_id
        )


# ==================================
# USER DEPOSIT INPUT
# ==================================

async def deposit_input(update, context):

    step = context.user_data.get("step")

    if not step:
        return

    text = update.message.text.strip()

    if step == "amount":

        try:

            amount = Decimal(text)

            if not amount.is_finite() or amount <= 0:
                raise ValueError

            if amount > Decimal("1000000000"):
                raise ValueError

        except (InvalidOperation, ValueError):

            await update.message.reply_text(
                "❌ Enter a valid positive amount."
            )

            return

        context.user_data["amount"] = str(amount)
        context.user_data["step"] = "txid"

        await update.message.reply_text(
            "📝 Now send your Transaction ID (TXID):"
        )

    elif step == "txid":

        txid = text

        if len(txid) < 10 or len(txid) > 200:
            await update.message.reply_text(
                "❌ Invalid TXID format. Try again."
            )
            return

        network = context.user_data["network"]
        amount = context.user_data["amount"]

        user = update.effective_user

        try:

            with get_db() as conn:
                with conn.cursor() as cur:

                    cur.execute("""
                        INSERT INTO deposits
                        (user_id, username, network, amount, txid)
                        VALUES(%s,%s,%s,%s,%s)
                        RETURNING id
                    """, (
                        user.id,
                        user.username,
                        network,
                        amount,
                        txid
                    ))

                    deposit_id = cur.fetchone()[0]

                    conn.commit()

        except psycopg2.errors.UniqueViolation:

            await update.message.reply_text(
                "❌ This TXID has already been submitted."
            )

            context.user_data.clear()

            return

        except Exception:

            logger.exception("Deposit submission failed")

            await update.message.reply_text(
                "❌ Could not submit deposit. Please try again."
            )

            return

        keyboard = InlineKeyboardMarkup([

            [
                InlineKeyboardButton(
                    "✅ APPROVE",
                    callback_data=f"approve:{deposit_id}"
                ),

                InlineKeyboardButton(
                    "❌ REJECT",
                    callback_data=f"reject:{deposit_id}"
                )
            ]

        ])

        admin_message = f"""
🔔 NEW DEPOSIT REQUEST

🆔 Deposit ID: {deposit_id}

👤 User: @{user.username or 'No Username'}

🆔 User ID: {user.id}

🌐 Network: {network}

💰 Amount: {amount} USDT

📝 TXID:

{txid}

⏳ STATUS: PENDING

⚠️ Verify this transaction on the relevant blockchain explorer before approving.
"""

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=admin_message,
            reply_markup=keyboard
        )

        await update.message.reply_text(
            """
✅ DEPOSIT REQUEST SUBMITTED

Your deposit is waiting for Admin Approval.

⏳ Status: PENDING

You will receive a notification after review.
"""
        )

        context.user_data.clear()


# ==================================
# APPROVE DEPOSIT
# ==================================

async def approve_deposit(query, context, deposit_id):

    with get_db() as conn:
        with conn.cursor() as cur:

            cur.execute("""
                SELECT user_id, amount, network, status
                FROM deposits
                WHERE id=%s
                FOR UPDATE
            """, (deposit_id,))

            result = cur.fetchone()

            if not result:
                await query.message.reply_text(
                    "Deposit not found."
                )
                return

            user_id, amount, network, status = result

            if status != "PENDING":

                await query.message.reply_text(
                    "⚠️ This deposit is already processed."
                )
                return

            cur.execute("""
                UPDATE deposits
                SET status='APPROVED'
                WHERE id=%s AND status='PENDING'
            """, (deposit_id,))

            if cur.rowcount != 1:
                return

            cur.execute("""
                INSERT INTO balances(user_id,balance)
                VALUES(%s,%s)
                ON CONFLICT(user_id)
                DO UPDATE SET balance =
                balances.balance + EXCLUDED.balance
            """, (user_id, amount))

            conn.commit()

    await query.edit_message_text(
        f"""
✅ DEPOSIT APPROVED

Deposit ID: {deposit_id}

User ID: {user_id}

Network: {network}

Amount: {amount} USDT
"""
    )

    await context.bot.send_message(
        chat_id=user_id,
        text=f"""
💎 DEPOSIT APPROVED

✅ Your deposit has been approved!

🌐 Network: {network}

💰 Amount: {amount} USDT

Your balance has been updated.
"""
    )


# ==================================
# REJECT DEPOSIT
# ==================================

async def reject_deposit(query, context, deposit_id):

    with get_db() as conn:
        with conn.cursor() as cur:

            cur.execute("""
                UPDATE deposits
                SET status='REJECTED'
                WHERE id=%s AND status='PENDING'
                RETURNING user_id, amount
            """, (deposit_id,))

            result = cur.fetchone()

            conn.commit()

    if not result:

        await query.message.reply_text(
            "Deposit not found or already processed."
        )

        return

    user_id, amount = result

    await query.edit_message_text(
        f"""
❌ DEPOSIT REJECTED

Deposit ID: {deposit_id}

User ID: {user_id}

Amount: {amount} USDT
"""
    )

    await context.bot.send_message(
        chat_id=user_id,
        text="""
❌ DEPOSIT REJECTED

Your deposit request was rejected.

Please contact Admin.

👨‍💻 @Tivoxs
"""
    )


# ==================================
# ADMIN COMMANDS
# ==================================

async def admin(update, context):

    if not is_admin(update.effective_user):
        return

    await update.message.reply_text("""
👑 ASHU ADMIN PANEL

/set NETWORK ADDRESS

/list

/pending

/balance USER_ID

Example:

/set TRC20 YOUR_ADDRESS
""")


async def set_wallet(update, context):

    if not is_admin(update.effective_user):
        return

    if len(context.args) != 2:

        await update.message.reply_text(
            "Usage: /set TRC20 ADDRESS"
        )

        return

    network = context.args[0].upper()
    address = context.args[1]

    if network not in NETWORKS:

        await update.message.reply_text(
            "❌ Invalid Network."
        )

        return

    save_wallet(network, address)

    await update.message.reply_text(
        f"✅ {network} Address Updated!"
    )


async def list_wallets(update, context):

    if not is_admin(update.effective_user):
        return
      
    text = "💎 WALLET ADDRESSES\n\n"

    for network in NETWORKS:

        address = get_wallet(network)

        text += (
            f"{network}: {address or 'Not Set'}\n\n"
        )

    await update.message.reply_text(text)


async def pending(update, context):

    if not is_admin(update.effective_user):
        return

    with get_db() as conn:
        with conn.cursor() as cur:

            cur.execute("""
                SELECT id, user_id, network, amount, txid
                FROM deposits
                WHERE status='PENDING'
                ORDER BY id DESC
                LIMIT 20
            """)

            rows = cur.fetchall()

    if not rows:

        await update.message.reply_text(
            "No pending deposits."
        )

        return

    for row in rows:

        deposit_id, user_id, network, amount, txid = row

        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "✅ APPROVE",
                callback_data=f"approve:{deposit_id}"
            ),
            InlineKeyboardButton(
                "❌ REJECT",
                callback_data=f"reject:{deposit_id}"
            )
        ]])

        await update.message.reply_text(
            f"""
Deposit ID: {deposit_id}

User: {user_id}

Network: {network}

Amount: {amount} USDT

TXID:
{txid}

Status: PENDING
""",
            reply_markup=keyboard
        )


async def balance(update, context):

    if not is_admin(update.effective_user):
        return

    if len(context.args) != 1:
        await update.message.reply_text(
            "Usage: /balance USER_ID"
        )
        return

    try:
        user_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid User ID.")
        return

    with get_db() as conn:
        with conn.cursor() as cur:

            cur.execute(
                "SELECT balance FROM balances WHERE user_id=%s",
                (user_id,)
            )

            result = cur.fetchone()

    amount = result[0] if result else Decimal("0")

    await update.message.reply_text(
        f"💰 User Balance: {amount} USDT"
    )


# ==================================
# MAIN
# ==================================

def main():

    if not BOT_TOKEN or not DATABASE_URL or ADMIN_ID == 0:
        raise RuntimeError(
            "BOT_TOKEN, DATABASE_URL and ADMIN_ID are required."
        )

    init_db()

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin))
    app.add_handler(CommandHandler("set", set_wallet))
    app.add_handler(CommandHandler("list", list_wallets))
    app.add_handler(CommandHandler("pending", pending))
    app.add_handler(CommandHandler("balance", balance))

    app.add_handler(
        CallbackQueryHandler(callback_handler)
    )

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            deposit_input
        )
    )

    logger.info("ASHU USDT DEPOSIT BOT STARTED")

    app.run_polling()


if __name__ == "__main__":
    main()
