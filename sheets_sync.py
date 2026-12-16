import os
import json
import sqlite3
from datetime import datetime
import gspread
from oauth2client.service_account import ServiceAccountCredentials

# === НАСТРОЙКИ ===
SHEET_ID = '1YybdZWWlKPUZMqrlMVsh0CAxKs-5WhVn2HYE7que1SM'
CREDS_JSON = os.getenv("GOOGLE_CREDENTIALS_JSON")

SCOPE = [
    'https://spreadsheets.google.com/feeds',
    'https://www.googleapis.com/auth/drive'
]


def get_client():
    """Авторизация в Google Sheets"""
    if not CREDS_JSON:
        raise RuntimeError(
            "❌ Переменная GOOGLE_CREDENTIALS_JSON не задана на Railway. "
            "Добавь её: Railway → Variables → New Variable → имя GOOGLE_CREDENTIALS_JSON → значение = содержимое credentials.json"
        )
    try:
        creds_dict = json.loads(CREDS_JSON)
        creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, SCOPE)
        return gspread.authorize(creds)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"❌ GOOGLE_CREDENTIALS_JSON — невалидный JSON: {e}")
    except Exception as e:
        raise RuntimeError(f"❌ Ошибка авторизации Google: {e}")


def sell_part(article):
    """
    Умная продажа: отнимает 1 шт. Если остаток 0 — ставит ПРОДАНО в колонку P (СТАТУС ДРОМ).
    Красит зелёным жирным. Защищает от повторной продажи.
    """
    clean_article = str(article).strip()
    sold_date = datetime.now().strftime("%d.%m.%Y %H:%M")

    try:
        # === 1. ПРОВЕРКА И ОБНОВЛЕНИЕ SQLITE ===
        conn = sqlite3.connect('parts_database.db')
        cursor = conn.cursor()

        cursor.execute("SELECT остаток, status FROM parts WHERE артикул = ?", (clean_article,))
        row = cursor.fetchone()

        if not row:
            conn.close()
            return f"⚠️ Артикул '{clean_article}' не найден в базе бота."

        current_stock_str, current_status = row
        current_stock = int(current_stock_str) if current_stock_str and str(current_stock_str).isdigit() else 0

        # ЗАЩИТА: если уже продано или остаток 0
        if current_status == 'sold' or current_stock <= 0:
            conn.close()
            return f"⚠️ Артикул '{clean_article}' уже продан. Повторная продажа невозможна."

        new_stock = current_stock - 1

        if new_stock <= 0:
            new_status = 'sold'
            new_stock_val = 0
        else:
            new_status = 'available'
            new_stock_val = new_stock

        cursor.execute("UPDATE parts SET остаток = ?, status = ? WHERE артикул = ?",
                       (str(new_stock_val), new_status, clean_article))
        conn.commit()
        conn.close()

        # === 2. ОБНОВЛЕНИЕ GOOGLE ТАБЛИЦЫ ===
        client = get_client()
        spreadsheet = client.open_by_key(SHEET_ID)
        sheet = spreadsheet.sheet1

        cell = sheet.find(clean_article)
        if not cell:
            return f"⚠️ Артикул '{clean_article}' не найден в Google Таблице."

        row_idx = cell.row

        # Обновляем остаток в колонке J (10)
        sheet.update_cell(row_idx, 10, str(new_stock_val))

        if new_stock_val <= 0:
            # СТАЛО 0: Пишем ПРОДАНО в колонку P (16) — СТАТУС ДРОМ
            sheet.update_cell(row_idx, 16, "ПРОДАНО")  # Колонка P
            sheet.update_cell(row_idx, 18, sold_date)   # Колонка R — ДАТА

            # 🟢 ЗЕЛЁНЫЙ жирный шрифт для A, B, P (колонки 0, 1, 15)
            green_color = {'red': 0.0, 'green': 0.8, 'blue': 0.0}
            requests = []
            for col_index in [0, 1, 15]:  # A, B, P
                requests.append({
                    "repeatCell": {
                        "range": {
                            "sheetId": sheet.id,
                            "startRowIndex": row_idx - 1,
                            "endRowIndex": row_idx,
                            "startColumnIndex": col_index,
                            "endColumnIndex": col_index + 1
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "textFormat": {
                                    "foregroundColor": green_color,
                                    "bold": True
                                }
                            }
                        },
                        "fields": "userEnteredFormat.textFormat(foregroundColor,bold)"
                    }
                })
            spreadsheet.batch_update({"requests": requests})

            msg = f"✅ Продано! Остаток: 0. Статус: ПРОДАНО (зелёным)."
        else:
            # ЕЩЁ ЕСТЬ: Очищаем статус в колонке P
            sheet.update_cell(row_idx, 16, "")  # Очищаем P
            sheet.update_cell(row_idx, 18, "")  # Очищаем R
            msg = f"✅ Продано 1 шт. Остаток на складе: {new_stock_val} шт."

        # === 3. ОБНОВЛЕНИЕ PARSED_PARTS.XLSX (только локально) ===
        try:
            import pandas as pd
            if os.path.exists('parsed_parts.xlsx'):
                df = pd.read_excel('parsed_parts.xlsx')
                mask = df['Артикул'].astype(str).str.strip() == clean_article
                if mask.any():
                    if 'Остаток' in df.columns:
                        df.loc[mask, 'Остаток'] = new_stock_val
                    if 'СТАТУС ДРОМ' in df.columns:
                        df.loc[mask, 'СТАТУС ДРОМ'] = "ПРОДАНО" if new_stock_val <= 0 else ""
                    if 'ДАТА ПРОДАЖИ' in df.columns and new_stock_val <= 0:
                        df.loc[mask, 'ДАТА ПРОДАЖИ'] = sold_date
                    df.to_excel('parsed_parts.xlsx', index=False)
                    print(f"✅ parsed_parts.xlsx обновлён")
        except ImportError:
            print("⚠️ pandas не установлен — пропускаем Excel")
        except Exception as e:
            print(f"⚠️ Не удалось обновить Excel: {e}")

        return msg

    except Exception as e:
        return f"❌ Ошибка при продаже: {str(e)}"


def sell_part(article):
    """
    Умная продажа: отнимает 1 шт. Если остаток 0 — ставит ПРОДАНО в колонку P (СТАТУС ДРОМ).
    Красит зелёным жирным. Защищает от повторной продажи.
    """
    clean_article = str(article).strip()
    sold_date = datetime.now().strftime("%d.%m.%Y %H:%M")

    try:
        # === 1. ПРОВЕРКА И ОБНОВЛЕНИЕ SQLITE ===
        conn = sqlite3.connect('parts_database.db')
        cursor = conn.cursor()

        cursor.execute("SELECT остаток, status FROM parts WHERE артикул = ?", (clean_article,))
        row = cursor.fetchone()

        if not row:
            conn.close()
            return f"⚠️ Артикул '{clean_article}' не найден в базе бота."

        current_stock_str, current_status = row
        current_stock = int(current_stock_str) if current_stock_str and str(current_stock_str).isdigit() else 0

        # ЗАЩИТА: если уже продано или остаток 0
        if current_status == 'sold' or current_stock <= 0:
            conn.close()
            return f"⚠️ Артикул '{clean_article}' уже продан. Повторная продажа невозможна."

        new_stock = current_stock - 1

        if new_stock <= 0:
            new_status = 'sold'
            new_stock_val = 0
        else:
            new_status = 'available'
            new_stock_val = new_stock

        cursor.execute("UPDATE parts SET остаток = ?, status = ? WHERE артикул = ?",
                       (str(new_stock_val), new_status, clean_article))
        conn.commit()
        conn.close()

        # === 2. ОБНОВЛЕНИЕ GOOGLE ТАБЛИЦЫ ===
        client = get_client()
        spreadsheet = client.open_by_key(SHEET_ID)
        sheet = spreadsheet.sheet1

        cell = sheet.find(clean_article)
        if not cell:
            return f"⚠️ Артикул '{clean_article}' не найден в Google Таблице."

        row_idx = cell.row

        # Обновляем остаток в колонке J (10)
        sheet.update_cell(row_idx, 10, str(new_stock_val))

        if new_stock_val <= 0:
            # СТАЛО 0: Пишем ПРОДАНО в колонку P (16) — СТАТУС ДРОМ
            sheet.update_cell(row_idx, 16, "ПРОДАНО")  # Колонка P
            sheet.update_cell(row_idx, 18, sold_date)   # Колонка R — ДАТА

            # 🟢 ЗЕЛЁНЫЙ жирный шрифт для A, B, P (колонки 0, 1, 15)
            green_color = {'red': 0.0, 'green': 0.8, 'blue': 0.0}
            requests = []
            for col_index in [0, 1, 15]:  # A, B, P
                requests.append({
                    "repeatCell": {
                        "range": {
                            "sheetId": sheet.id,
                            "startRowIndex": row_idx - 1,
                            "endRowIndex": row_idx,
                            "startColumnIndex": col_index,
                            "endColumnIndex": col_index + 1
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "textFormat": {
                                    "foregroundColor": green_color,
                                    "bold": True
                                }
                            }
                        },
                        "fields": "userEnteredFormat.textFormat(foregroundColor,bold)"
                    }
                })
            spreadsheet.batch_update({"requests": requests})

            msg = f"✅ Продано! Остаток: 0. Статус: ПРОДАНО (зелёным)."
        else:
            # ЕЩЁ ЕСТЬ: Очищаем статус в колонке P
            sheet.update_cell(row_idx, 16, "")  # Очищаем P
            sheet.update_cell(row_idx, 18, "")  # Очищаем R
            msg = f"✅ Продано 1 шт. Остаток на складе: {new_stock_val} шт."

        # === 3. ОБНОВЛЕНИЕ PARSED_PARTS.XLSX (только локально) ===
        try:
            import pandas as pd
            if os.path.exists('parsed_parts.xlsx'):
                df = pd.read_excel('parsed_parts.xlsx')
                mask = df['Артикул'].astype(str).str.strip() == clean_article
                if mask.any():
                    if 'Остаток' in df.columns:
                        df.loc[mask, 'Остаток'] = new_stock_val
                    if 'СТАТУС ДРОМ' in df.columns:
                        df.loc[mask, 'СТАТУС ДРОМ'] = "ПРОДАНО" if new_stock_val <= 0 else ""
                    if 'ДАТА ПРОДАЖИ' in df.columns and new_stock_val <= 0:
                        df.loc[mask, 'ДАТА ПРОДАЖИ'] = sold_date
                    df.to_excel('parsed_parts.xlsx', index=False)
                    print(f"✅ parsed_parts.xlsx обновлён")
        except ImportError:
            print("⚠️ pandas не установлен — пропускаем Excel")
        except Exception as e:
            print(f"⚠️ Не удалось обновить Excel: {e}")

        return msg

    except Exception as e:
        return f"❌ Ошибка при продаже: {str(e)}"

def restore_part(article):
    """
    Возврат детали в продажу:
    - Восстанавливает 1 шт в остаток
    - Убирает статус ПРОДАНО из колонки P (СТАТУС ДРОМ)
    - Очищает дату продажи в колонке R
    - Сбрасывает зелёное форматирование на чёрное (A, B, P)
    - Меняет статус в SQLite на 'available'
    """
    clean_article = str(article).strip()

    try:
        # === 1. ПРОВЕРКА И ОБНОВЛЕНИЕ SQLITE ===
        conn = sqlite3.connect('parts_database.db')
        cursor = conn.cursor()

        cursor.execute("SELECT остаток, status FROM parts WHERE артикул = ?", (clean_article,))
        row = cursor.fetchone()

        if not row:
            conn.close()
            return f"⚠️ Артикул '{clean_article}' не найден в базе бота."

        current_stock_str, current_status = row
        current_stock = int(current_stock_str) if current_stock_str and str(current_stock_str).isdigit() else 0

        # Возвращаем 1 шт (если был 0 — станет 1, если был 1 — станет 2)
        new_stock = current_stock + 1

        cursor.execute("UPDATE parts SET остаток = ?, status = ? WHERE артикул = ?",
                       (str(new_stock), 'available', clean_article))
        conn.commit()
        conn.close()

        # === 2. ОБНОВЛЕНИЕ GOOGLE ТАБЛИЦЫ ===
        client = get_client()
        spreadsheet = client.open_by_key(SHEET_ID)
        sheet = spreadsheet.sheet1

        cell = sheet.find(clean_article)
        if not cell:
            return f"⚠️ Артикул '{clean_article}' не найден в Google Таблице."

        row_idx = cell.row

        # Восстанавливаем остаток в колонке J (10)
        sheet.update_cell(row_idx, 10, str(new_stock))

        # Очищаем статус ПРОДАНО в колонке P (16) и дату в R (18)
        sheet.update_cell(row_idx, 16, "")
        sheet.update_cell(row_idx, 18, "")

        # ⚫ СБРАСЫВАЕМ зелёное форматирование → чёрный, не жирный (A, B, P)
        black_color = {'red': 0.0, 'green': 0.0, 'blue': 0.0}
        requests = []
        for col_index in [0, 1, 15]:  # A, B, P
            requests.append({
                "repeatCell": {
                    "range": {
                        "sheetId": sheet.id,
                        "startRowIndex": row_idx - 1,
                        "endRowIndex": row_idx,
                        "startColumnIndex": col_index,
                        "endColumnIndex": col_index + 1
                    },
                    "cell": {
                        "userEnteredFormat": {
                            "textFormat": {
                                "foregroundColor": black_color,
                                "bold": False
                            }
                        }
                    },
                    "fields": "userEnteredFormat.textFormat(foregroundColor,bold)"
                }
            })
        spreadsheet.batch_update({"requests": requests})

        # === 3. ОБНОВЛЕНИЕ PARSED_PARTS.XLSX (только локально) ===
        try:
            import pandas as pd
            if os.path.exists('parsed_parts.xlsx'):
                df = pd.read_excel('parsed_parts.xlsx')
                mask = df['Артикул'].astype(str).str.strip() == clean_article
                if mask.any():
                    if 'Остаток' in df.columns:
                        df.loc[mask, 'Остаток'] = new_stock
                    if 'СТАТУС ДРОМ' in df.columns:
                        df.loc[mask, 'СТАТУС ДРОМ'] = ""
                    if 'ДАТА ПРОДАЖИ' in df.columns:
                        df.loc[mask, 'ДАТА ПРОДАЖИ'] = ""
                    df.to_excel('parsed_parts.xlsx', index=False)
                    print(f"✅ parsed_parts.xlsx обновлён (возврат)")
        except ImportError:
            print("⚠️ pandas не установлен — пропускаем Excel")
        except Exception as e:
            print(f"⚠️ Не удалось обновить Excel: {e}")

        return f"🔄 Артикул '{clean_article}' возвращён в продажу. Остаток: {new_stock} шт."

    except Exception as e:
        return f"❌ Ошибка при возврате: {str(e)}"

def update_sheet_status(article, status, date_str=""):
    """
    Обновляет статус (Оплачена/Отгружена/Свободна/Резерв) в Google Таблице и SQLite.
    Статус пишется в колонку P (СТАТУС ДРОМ).
    """
    clean_article = str(article).strip()

    try:
        # === 1. SQLITE ===
        conn = sqlite3.connect('parts_database.db')
        cursor = conn.cursor()

        status_lower = status.lower()
        db_status_map = {
            'оплачена': 'paid',
            'отгружена': 'shipped',
            'свободна': 'available',
            'резерв': 'reserved',
            'продана': 'sold',
            'продано': 'sold'
        }
        db_status = db_status_map.get(status_lower, status_lower)

        cursor.execute("UPDATE parts SET status = ? WHERE артикул = ?", (db_status, clean_article))
        conn.commit()
        conn.close()

        # === 2. GOOGLE ТАБЛИЦА ===
        client = get_client()
        spreadsheet = client.open_by_key(SHEET_ID)
        sheet = spreadsheet.sheet1

        cell = sheet.find(clean_article)
        if not cell:
            return f"⚠️ Артикул '{clean_article}' не найден в Google Таблице."

        row_idx = cell.row

        # Статус в колонку P (16) — СТАТУС ДРОМ
        sheet.update_cell(row_idx, 16, status)
        if date_str:
            sheet.update_cell(row_idx, 18, date_str)  # Колонка R — ДАТА

        # Если статус "ПРОДАНО" — красим зелёным жирным A, B, P
        if status_lower in ['продана', 'продано', 'sold']:
            green_color = {'red': 0.0, 'green': 0.8, 'blue': 0.0}
            requests = []
            for col_index in [0, 1, 15]:  # A, B, P
                requests.append({
                    "repeatCell": {
                        "range": {
                            "sheetId": sheet.id,
                            "startRowIndex": row_idx - 1,
                            "endRowIndex": row_idx,
                            "startColumnIndex": col_index,
                            "endColumnIndex": col_index + 1
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "textFormat": {
                                    "foregroundColor": green_color,
                                    "bold": True
                                }
                            }
                        },
                        "fields": "userEnteredFormat.textFormat(foregroundColor,bold)"
                    }
                })
            spreadsheet.batch_update({"requests": requests})

        return f"✅ Артикул '{clean_article}' обновлён. Статус: '{status}'"

    except Exception as e:
        return f"❌ Ошибка: {str(e)}"


def sell_part(article):
    """
    Умная продажа: отнимает 1 шт. Если остаток 0 — ставит ПРОДАНО в колонку P (СТАТУС ДРОМ).
    Красит зелёным жирным. Защищает от повторной продажи.
    """
    clean_article = str(article).strip()
    sold_date = datetime.now().strftime("%d.%m.%Y %H:%M")

    try:
        # === 1. ПРОВЕРКА И ОБНОВЛЕНИЕ SQLITE ===
        conn = sqlite3.connect('parts_database.db')
        cursor = conn.cursor()

        cursor.execute("SELECT остаток, status FROM parts WHERE артикул = ?", (clean_article,))
        row = cursor.fetchone()

        if not row:
            conn.close()
            return f"⚠️ Артикул '{clean_article}' не найден в базе бота."

        current_stock_str, current_status = row
        current_stock = int(current_stock_str) if current_stock_str and str(current_stock_str).isdigit() else 0

        # ЗАЩИТА: если уже продано или остаток 0
        if current_status == 'sold' or current_stock <= 0:
            conn.close()
            return f"⚠️ Артикул '{clean_article}' уже продан. Повторная продажа невозможна."

        new_stock = current_stock - 1

        if new_stock <= 0:
            new_status = 'sold'
            new_stock_val = 0
        else:
            new_status = 'available'
            new_stock_val = new_stock

        cursor.execute("UPDATE parts SET остаток = ?, status = ? WHERE артикул = ?",
                       (str(new_stock_val), new_status, clean_article))
        conn.commit()
        conn.close()

        # === 2. ОБНОВЛЕНИЕ GOOGLE ТАБЛИЦЫ ===
        client = get_client()
        spreadsheet = client.open_by_key(SHEET_ID)
        sheet = spreadsheet.sheet1

        cell = sheet.find(clean_article)
        if not cell:
            return f"⚠️ Артикул '{clean_article}' не найден в Google Таблице."

        row_idx = cell.row

        # Обновляем остаток в колонке J (10)
        sheet.update_cell(row_idx, 10, str(new_stock_val))

        if new_stock_val <= 0:
            # СТАЛО 0: Пишем ПРОДАНО в колонку P (16) — СТАТУС ДРОМ
            sheet.update_cell(row_idx, 16, "ПРОДАНО")  # Колонка P
            sheet.update_cell(row_idx, 18, sold_date)   # Колонка R — ДАТА

            # 🟢 ЗЕЛЁНЫЙ жирный шрифт для A, B, P (колонки 0, 1, 15)
            green_color = {'red': 0.0, 'green': 0.8, 'blue': 0.0}
            requests = []
            for col_index in [0, 1, 15]:  # A, B, P
                requests.append({
                    "repeatCell": {
                        "range": {
                            "sheetId": sheet.id,
                            "startRowIndex": row_idx - 1,
                            "endRowIndex": row_idx,
                            "startColumnIndex": col_index,
                            "endColumnIndex": col_index + 1
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "textFormat": {
                                    "foregroundColor": green_color,
                                    "bold": True
                                }
                            }
                        },
                        "fields": "userEnteredFormat.textFormat(foregroundColor,bold)"
                    }
                })
            spreadsheet.batch_update({"requests": requests})

            msg = f"✅ Продано! Остаток: 0. Статус: ПРОДАНО (зелёным)."
        else:
            # ЕЩЁ ЕСТЬ: Очищаем статус в колонке P
            sheet.update_cell(row_idx, 16, "")  # Очищаем P
            sheet.update_cell(row_idx, 18, "")  # Очищаем R
            msg = f"✅ Продано 1 шт. Остаток на складе: {new_stock_val} шт."

        # === 3. ОБНОВЛЕНИЕ PARSED_PARTS.XLSX (только локально) ===
        try:
            import pandas as pd
            if os.path.exists('parsed_parts.xlsx'):
                df = pd.read_excel('parsed_parts.xlsx')
                mask = df['Артикул'].astype(str).str.strip() == clean_article
                if mask.any():
                    if 'Остаток' in df.columns:
                        df.loc[mask, 'Остаток'] = new_stock_val
                    if 'СТАТУС ДРОМ' in df.columns:
                        df.loc[mask, 'СТАТУС ДРОМ'] = "ПРОДАНО" if new_stock_val <= 0 else ""
                    if 'ДАТА ПРОДАЖИ' in df.columns and new_stock_val <= 0:
                        df.loc[mask, 'ДАТА ПРОДАЖИ'] = sold_date
                    df.to_excel('parsed_parts.xlsx', index=False)
                    print(f"✅ parsed_parts.xlsx обновлён")
        except ImportError:
            print("⚠️ pandas не установлен — пропускаем Excel")
        except Exception as e:
            print(f"⚠️ Не удалось обновить Excel: {e}")

        return msg

    except Exception as e:
        return f"❌ Ошибка при продаже: {str(e)}"


def update_sheet_status(article, status, date_str=""):
    """
    Обновляет статус (Оплачена/Отгружена/Свободна/Резерв) в Google Таблице и SQLite.
    Статус пишется в колонку P (СТАТУС ДРОМ).
    """
    clean_article = str(article).strip()

    try:
        # === 1. SQLITE ===
        conn = sqlite3.connect('parts_database.db')
        cursor = conn.cursor()

        status_lower = status.lower()
        db_status_map = {
            'оплачена': 'paid',
            'отгружена': 'shipped',
            'свободна': 'available',
            'резерв': 'reserved',
            'продана': 'sold',
            'продано': 'sold'
        }
        db_status = db_status_map.get(status_lower, status_lower)

        cursor.execute("UPDATE parts SET status = ? WHERE артикул = ?", (db_status, clean_article))
        conn.commit()
        conn.close()

        # === 2. GOOGLE ТАБЛИЦА ===
        client = get_client()
        spreadsheet = client.open_by_key(SHEET_ID)
        sheet = spreadsheet.sheet1

        cell = sheet.find(clean_article)
        if not cell:
            return f"⚠️ Артикул '{clean_article}' не найден в Google Таблице."

        row_idx = cell.row

        # Статус в колонку P (16) — СТАТУС ДРОМ
        sheet.update_cell(row_idx, 16, status)
        if date_str:
            sheet.update_cell(row_idx, 18, date_str)  # Колонка R — ДАТА

        # Если статус "ПРОДАНО" — красим зелёным жирным A, B, P
        if status_lower in ['продана', 'продано', 'sold']:
            green_color = {'red': 0.0, 'green': 0.8, 'blue': 0.0}
            requests = []
            for col_index in [0, 1, 15]:  # A, B, P
                requests.append({
                    "repeatCell": {
                        "range": {
                            "sheetId": sheet.id,
                            "startRowIndex": row_idx - 1,
                            "endRowIndex": row_idx,
                            "startColumnIndex": col_index,
                            "endColumnIndex": col_index + 1
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "textFormat": {
                                    "foregroundColor": green_color,
                                    "bold": True
                                }
                            }
                        },
                        "fields": "userEnteredFormat.textFormat(foregroundColor,bold)"
                    }
                })
            spreadsheet.batch_update({"requests": requests})

        return f"✅ Артикул '{clean_article}' обновлён. Статус: '{status}'"

    except Exception as e:
        return f"❌ Ошибка: {str(e)}"

def export_db_to_sheet():
    """Выгружает данные из SQLite в Google Таблицу (18 колонок A-R)"""
    try:
        client = get_client()
        spreadsheet = client.open_by_key(SHEET_ID)
        sheet = spreadsheet.sheet1

        conn = sqlite3.connect("parts_database.db")
        cursor = conn.cursor()
        cursor.execute("SELECT артикул, наименование, марка, модель, цена_дром, остаток, локация, status FROM parts")
        parts = cursor.fetchall()
        conn.close()

        if not parts:
            return "❌ База данных пустая!"

        rows_to_add = []
        for part in parts:
            article, name, brand, model, price_drom, stock, location, status = part

            status_text = {
                'available': 'Свободна',
                'sold': 'ПРОДАНО',
                'paid': 'Оплачена',
                'shipped': 'Отгружена',
                'reserved': 'Резерв'
            }.get(status, 'Свободна')

            rows_to_add.append([
                article,          # A: АРТИКУЛ
                name,             # B: НАИМЕНОВАНИЕ
                '',               # C: КАТЕГОРИЯ
                '',               # D: ПОДКАТЕГОРИЯ
                brand,            # E: МАРКА
                model,            # F: МОДЕЛЬ
                '',               # G: № КУЗОВА
                '',               # H: СОСТОЯНИЕ
                '',               # I: ПРОИЗВОДИТЕЛЬ
                str(stock),       # J: ОСТАТОК
                '',               # K: ПРИМЕЧАНИЕ
                location,         # L: ЛОКАЦИЯ
                '',               # M: ЦЕНА ЗАКУП
                '',               # N: ЦЕНА ОПТ
                str(price_drom),  # O: ЦЕНА ДРОМ
                '',               # P: СТАТУС ДРОМ
                status_text,      # Q: СТАТУС ПРОДАЖИ
                ''                # R: ДАТА ПРОДАЖИ
            ])

        # Очищаем старые данные (оставляем заголовки)
        if sheet.row_count > 1:
            sheet.delete_rows(2, sheet.row_count)

        if rows_to_add:
            sheet.append_rows(rows_to_add)

        return f"✅ Успешно выгружено {len(rows_to_add)} позиций!"

    except Exception as e:
        return f"❌ Ошибка при выгрузке: {e}"


def sync_sheet_to_db():
    """Забирает новые позиции из Google Таблицы в SQLite"""
    try:
        client = get_client()
        spreadsheet = client.open_by_key(SHEET_ID)
        sheet = spreadsheet.sheet1
        data = sheet.get_all_records()

        conn = sqlite3.connect("parts_database.db")
        cursor = conn.cursor()
        added_count = 0

        for row in data:
            article = str(row.get('АРТИКУЛ', '')).strip()
            if not article or article.lower() in ['nan', 'none', '', 'артикул']:
                continue

            cursor.execute("SELECT 1 FROM parts WHERE артикул = ?", (article,))
            if not cursor.fetchone():
                name = str(row.get('НАИМЕНОВАНИЕ', ''))
                brand = str(row.get('МАРКА', ''))
                model = str(row.get('МОДЕЛЬ', ''))
                price = str(row.get('ЦЕНА ДРОМ', ''))
                location = str(row.get('ЛОКАЦИЯ', ''))

                cursor.execute("""
                    INSERT INTO parts (артикул, наименование, марка, модель, цена_дром, остаток, локация, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (article, name, brand, model, price, '1', location, 'available'))
                added_count += 1

        conn.commit()
        conn.close()
        return added_count
    except Exception as e:
        print(f"❌ Ошибка синхронизации: {e}")
        return 0