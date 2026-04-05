"""
Telegram бот для управления задачами (To-Do список).
Хранит задачи каждого пользователя в SQLite базе данных.
Поддерживает добавление, просмотр, выполнение и удаление задач.

Команды:
    /start          — приветственное сообщение
    /add [задача]   — добавить новую задачу
    /list           — список всех активных задач
    /done [номер]   — отметить задачу выполненной
    /delete [номер] — удалить задачу
    /done_list      — список выполненных задач
    /clear_done     — очистить список выполненных
"""

import os
import logging
import sqlite3
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

# Загружаем переменные окружения
load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")

# Файл базы данных
DB_FILE = Path("tasks.db")

# Настройка логирования
logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# Эмодзи для статусов задач
EMOJI_ACTIVE = "🔲"
EMOJI_DONE = "✅"
EMOJI_DELETE = "🗑️"


def init_db() -> None:
    """
    Инициализирует базу данных.
    Создаёт таблицу задач, если она ещё не существует.
    """
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL,
                text        TEXT NOT NULL,
                is_done     INTEGER DEFAULT 0,
                created_at  TEXT NOT NULL,
                done_at     TEXT
            )
        """)
        # Индекс для быстрого поиска по user_id
        conn.execute("CREATE INDEX IF NOT EXISTS idx_user ON tasks (user_id, is_done)")
        conn.commit()


def add_task(user_id: int, text: str) -> int:
    """
    Добавляет новую задачу в базу данных.
    Возвращает ID созданной задачи.
    """
    with sqlite3.connect(DB_FILE) as conn:
        cursor = conn.execute(
            "INSERT INTO tasks (user_id, text, created_at) VALUES (?, ?, ?)",
            (user_id, text, datetime.now().isoformat()),
        )
        conn.commit()
        return cursor.lastrowid


def get_active_tasks(user_id: int) -> list[tuple]:
    """
    Возвращает список активных (невыполненных) задач пользователя.
    Каждая запись: (id, text, created_at)
    """
    with sqlite3.connect(DB_FILE) as conn:
        cursor = conn.execute(
            "SELECT id, text, created_at FROM tasks "
            "WHERE user_id = ? AND is_done = 0 ORDER BY id",
            (user_id,),
        )
        return cursor.fetchall()


def get_done_tasks(user_id: int, limit: int = 20) -> list[tuple]:
    """
    Возвращает список выполненных задач пользователя.
    Каждая запись: (id, text, done_at)
    """
    with sqlite3.connect(DB_FILE) as conn:
        cursor = conn.execute(
            "SELECT id, text, done_at FROM tasks "
            "WHERE user_id = ? AND is_done = 1 ORDER BY done_at DESC LIMIT ?",
            (user_id, limit),
        )
        return cursor.fetchall()


def get_task_by_position(user_id: int, position: int) -> tuple | None:
    """
    Возвращает задачу по её порядковому номеру в списке активных задач.
    Position — номер с 1 (как видит пользователь в /list).
    """
    tasks = get_active_tasks(user_id)
    if 1 <= position <= len(tasks):
        return tasks[position - 1]
    return None


def mark_done(task_id: int) -> bool:
    """
    Отмечает задачу как выполненную.
    Возвращает True если задача найдена и обновлена.
    """
    with sqlite3.connect(DB_FILE) as conn:
        cursor = conn.execute(
            "UPDATE tasks SET is_done = 1, done_at = ? WHERE id = ? AND is_done = 0",
            (datetime.now().isoformat(), task_id),
        )
        conn.commit()
        return cursor.rowcount > 0


def delete_task(task_id: int) -> bool:
    """
    Удаляет задачу из базы данных.
    Возвращает True если задача найдена и удалена.
    """
    with sqlite3.connect(DB_FILE) as conn:
        cursor = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        conn.commit()
        return cursor.rowcount > 0


def clear_done_tasks(user_id: int) -> int:
    """
    Удаляет все выполненные задачи пользователя.
    Возвращает количество удалённых записей.
    """
    with sqlite3.connect(DB_FILE) as conn:
        cursor = conn.execute(
            "DELETE FROM tasks WHERE user_id = ? AND is_done = 1",
            (user_id,),
        )
        conn.commit()
        return cursor.rowcount


def get_stats(user_id: int) -> dict:
    """Возвращает статистику задач пользователя."""
    with sqlite3.connect(DB_FILE) as conn:
        active = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE user_id = ? AND is_done = 0", (user_id,)
        ).fetchone()[0]
        done = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE user_id = ? AND is_done = 1", (user_id,)
        ).fetchone()[0]
    return {"active": active, "done": done, "total": active + done}


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обработчик /start."""
    user = update.effective_user
    text = (
        f"👋 Привет, {user.first_name}!\n\n"
        "✅ *Бот для управления задачами*\n\n"
        "📋 *Команды:*\n"
        "/add \\[задача\\] — добавить задачу\n"
        "/list — список активных задач\n"
        "/done \\[номер\\] — отметить выполненной\n"
        "/delete \\[номер\\] — удалить задачу\n"
        "/done\\_list — выполненные задачи\n"
        "/clear\\_done — очистить выполненные\n\n"
        "📌 *Пример:*\n"
        "/add Купить продукты\n"
        "/add Написать отчёт до пятницы\n"
        "/done 1"
    )
    await update.message.reply_text(text, parse_mode="MarkdownV2")


async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Обработчик /add [текст задачи].
    Добавляет новую задачу в список пользователя.
    """
    user_id = update.effective_user.id

    if not context.args:
        await update.message.reply_text(
            "❌ Укажите текст задачи.\n"
            "Пример: /add Купить продукты"
        )
        return

    task_text = " ".join(context.args)

    # Ограничение длины задачи
    if len(task_text) > 500:
        await update.message.reply_text(
            "❌ Текст задачи слишком длинный (максимум 500 символов)."
        )
        return

    task_id = add_task(user_id, task_text)

    # Получаем текущее количество активных задач
    tasks = get_active_tasks(user_id)
    task_num = len(tasks)

    await update.message.reply_text(
        f"✅ Задача добавлена!\n\n"
        f"*#{task_num}* {task_text}\n\n"
        f"📋 Всего активных задач: {task_num}",
        parse_mode="Markdown",
    )

    logger.info(f"Задача добавлена для user_id={user_id}: ID={task_id}")


async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Обработчик /list.
    Показывает все активные задачи пользователя с номерами.
    """
    user_id = update.effective_user.id
    tasks = get_active_tasks(user_id)

    if not tasks:
        await update.message.reply_text(
            "📭 Список задач пуст!\n\n"
            "Добавьте задачу: /add Ваша задача"
        )
        return

    lines = [f"📋 *Активные задачи ({len(tasks)}):*\n"]

    for i, (task_id, text, created_at) in enumerate(tasks, 1):
        dt = datetime.fromisoformat(created_at)
        date_str = dt.strftime("%d.%m")
        lines.append(f"{EMOJI_ACTIVE} *{i}.* {text} _{date_str}_")

    lines.append(f"\n_/done \\[номер\\] — выполнено_")
    lines.append(f"_/delete \\[номер\\] — удалить_")

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode="MarkdownV2",
    )


async def cmd_done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Обработчик /done [номер].
    Отмечает задачу по номеру из /list как выполненную.
    """
    user_id = update.effective_user.id

    if not context.args:
        await update.message.reply_text(
            "❌ Укажите номер задачи.\n"
            "Пример: /done 1\n\n"
            "Список задач: /list"
        )
        return

    try:
        position = int(context.args[0])
    except ValueError:
        await update.message.reply_text(
            f"❌ Неверный номер: `{context.args[0]}`\n"
            "Укажите число, например: /done 1",
            parse_mode="Markdown",
        )
        return

    # Ищем задачу по позиции в списке
    task = get_task_by_position(user_id, position)

    if not task:
        tasks = get_active_tasks(user_id)
        max_num = len(tasks)
        await update.message.reply_text(
            f"❌ Задача #{position} не найдена.\n"
            f"{'Список пуст.' if max_num == 0 else f'Доступные номера: 1–{max_num}'}\n\n"
            "Список задач: /list"
        )
        return

    task_id, task_text, _ = task

    # Помечаем как выполненную
    mark_done(task_id)

    stats = get_stats(user_id)

    await update.message.reply_text(
        f"{EMOJI_DONE} *Задача выполнена!*\n\n"
        f"~~{task_text}~~\n\n"
        f"📊 Осталось активных: {stats['active']}",
        parse_mode="Markdown",
    )


async def cmd_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Обработчик /delete [номер].
    Полностью удаляет задачу по номеру из /list.
    """
    user_id = update.effective_user.id

    if not context.args:
        await update.message.reply_text(
            "❌ Укажите номер задачи.\n"
            "Пример: /delete 2\n\n"
            "Список задач: /list"
        )
        return

    try:
        position = int(context.args[0])
    except ValueError:
        await update.message.reply_text(
            f"❌ Неверный номер: `{context.args[0]}`",
            parse_mode="Markdown",
        )
        return

    task = get_task_by_position(user_id, position)

    if not task:
        tasks = get_active_tasks(user_id)
        max_num = len(tasks)
        await update.message.reply_text(
            f"❌ Задача #{position} не найдена.\n"
            f"{'Список пуст.' if max_num == 0 else f'Доступные номера: 1–{max_num}'}"
        )
        return

    task_id, task_text, _ = task
    delete_task(task_id)

    await update.message.reply_text(
        f"{EMOJI_DELETE} *Задача удалена*\n\n"
        f"{task_text}",
        parse_mode="Markdown",
    )


async def cmd_done_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обработчик /done_list — показывает выполненные задачи."""
    user_id = update.effective_user.id
    tasks = get_done_tasks(user_id)

    if not tasks:
        await update.message.reply_text(
            "📭 Нет выполненных задач.\n\n"
            "Отметьте задачу: /done [номер]"
        )
        return

    lines = [f"{EMOJI_DONE} *Выполненные задачи ({len(tasks)}):*\n"]

    for task_id, text, done_at in tasks:
        dt = datetime.fromisoformat(done_at) if done_at else datetime.now()
        date_str = dt.strftime("%d.%m %H:%M")
        lines.append(f"✅ ~~{text}~~ _{date_str}_")

    lines.append(f"\n_/clear\\_done — очистить список_")

    await update.message.reply_text("\n".join(lines), parse_mode="MarkdownV2")


async def cmd_clear_done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обработчик /clear_done — удаляет все выполненные задачи."""
    user_id = update.effective_user.id
    deleted = clear_done_tasks(user_id)

    if deleted == 0:
        await update.message.reply_text("📭 Нет выполненных задач для удаления.")
    else:
        await update.message.reply_text(
            f"🗑️ Удалено выполненных задач: *{deleted}*",
            parse_mode="Markdown",
        )


def main() -> None:
    """Точка входа — инициализирует БД и запускает бота."""
    if not TELEGRAM_TOKEN:
        raise ValueError("Не задан TELEGRAM_TOKEN в .env файле")

    # Инициализируем базу данных
    init_db()
    logger.info(f"База данных: {DB_FILE}")

    app = Application.builder().token(TELEGRAM_TOKEN).build()

    # Регистрируем все обработчики
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("done", cmd_done))
    app.add_handler(CommandHandler("delete", cmd_delete))
    app.add_handler(CommandHandler("done_list", cmd_done_list))
    app.add_handler(CommandHandler("clear_done", cmd_clear_done))

    print("✅ To-Do бот запущен. Ctrl+C для остановки.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
