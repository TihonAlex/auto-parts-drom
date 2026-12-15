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
    try:
        if CREDS_JSON:
            creds_dict = json.loads(CREDS_JSON)
            creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, SCOPE)
        else:
            creds = ServiceAccountCredentials.from_json_keyfile_name('credentials.json', SCOPE)
        return gspread.authorize(creds)
    except Exception as e:
        print(f"❌ Ошибка авторизации: {e}")
        raise e


def sell_part(article):
    """
    Умная продажа: отнимает 1 шт. Если остаток 0 — ставит ПРОДАНО.
    Обновляет SQLite, Google Таблицу и (локально) parsed_parts.xlsx.
    """
    clean_article = str(article).strip()
    sold_date = datetime.now().strftime("%d.%m.%Y %H:%M")

    try:
        # === 1. ОБНОВЛЯЕМ SQLITE БАЗУ ===
        conn = sqlite3.connect('parts_database.db')
        cursor = conn.cursor()

        cursor.execute("SELECT остаток FROM parts WHERE артикул = ?", (clean_article,))
        row = cursor.fetchone()

        if not row:
            conn.close()
            return f"⚠️ Артикул '{clean_article}' не найден в базе бота."

        current_stock = int(row[0]) if row[0] and str(row[0]).isdigit() else 1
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

        # === 2. ОБНОВЛЯЕМ GOOGLE ТАБЛИЦУ ===
        client = get_client()
        spreadsheet = client.open_by_key(SHEET_ID)
        sheet = spreadsheet.sheet1

        cell = sheet.find(clean_article)
        if not cell:
            return f"⚠️ Артикул '{clean_article}' не найден в Google Таблице."

        row_idx = cell.row

        current_sheet_stock = sheet.cell(row_idx, 10).value
        try:
            sheet_stock = int(current_sheet_stock)
        except:
            sheet_stock = 1

        new_sheet_stock = sheet_stock - 1

        # Обновляем остаток в колонке J
        sheet.update_cell(row_idx, 10, str(new_sheet_stock))

        if new_sheet_stock <= 0:
            # СТАЛО 0: Красим и ставим статус ПРОДАНО
            sheet.update_cell(row_idx, 17, "ПРОДАНО")  # Колонка Q
            sheet.update_cell(row_idx, 18, sold_date)   # Колонка R

            red_color = {'red': 0.8, 'green': 0.0, 'blue': 0.0}
            requests = []
            for col_index in [0, 1, 15, 16]:  # A, B, P, Q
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
                                    "foregroundColor": red_color,
                                    "bold": True
                                }
                            }
                        },
                        "fields": "userEnteredFormat.textFormat(foregroundColor,bold)"
                    }
                })
            spreadsheet.batch_update({"requests": requests})

            msg = f"✅ Продано! Остаток: 0. Статус изменён на ПРОДАНО."
        else:
            # ЕЩЁ ЕСТЬ: Очищаем статус продажи
            sheet.update_cell(row_idx, 17, "")
            sheet.update_cell(row_idx, 18, "")
            msg = f"✅ Продано 1 шт. Остаток на складе: {new_sheet_stock} шт."

        # === 3. ОБНОВЛЯЕМ PARSED_PARTS.XLSX (только локально) ===
        try:
            import pandas as pd
            if os.path.exists('parsed_parts.xlsx'):
                df = pd.read_excel('parsed_parts.xlsx')
                mask = df['Артикул'].astype(str).str.strip() == clean_article
                if mask.any():
                    if 'Остаток' in df.columns:
                        df.loc[mask, 'Остаток'] = new_sheet_stock
                    if 'СТАТУС ПРОДАЖИ' in df.columns:
                        df.loc[mask, 'СТАТУС ПРОДАЖИ'] = "ПРОДАНО" if new_sheet_stock <= 0 else ""
                    if 'ДАТА ПРОДАЖИ' in df.columns and new_sheet_stock <= 0:
                        df.loc[mask, 'ДАТА ПРОДАЖИ'] = sold_date
                    df.to_excel('parsed_parts.xlsx', index=False)
                    print(f"✅ parsed_parts.xlsx обновлён")
        except ImportError:
            print("⚠️ pandas не установлен — пропускаем Excel (нормально для сервера)")
        except Exception as e:
            print(f"⚠️ Не удалось обновить Excel: {e}")

        return msg

    except Exception as e:
        return f"❌ Ошибка при продаже: {str(e)}"


def update_sheet_status(article, status, date_str=""):
    """
    Обновляет статус (Оплачена/Отгружена/Свободна/Резерв) в Google Таблице и SQLite.
    НЕ меняет остаток — только статус.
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

        sheet.update_cell(row_idx, 17, status)  # Колонка Q — СТАТУС ПРОДАЖИ
        if date_str:
            sheet.update_cell(row_idx, 18, date_str)  # Колонка R — ДАТА ПРОДАЖИ

        # Если статус "ПРОДАНО" — красим красным жирным
        if status_lower in ['продана', 'продано', 'sold']:
            red_color = {'red': 0.8, 'green': 0.0, 'blue': 0.0}
            requests = []
            for col_index in [0, 1, 15, 16]:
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
                                    "foregroundColor": red_color,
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