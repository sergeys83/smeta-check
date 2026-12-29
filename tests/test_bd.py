import sqlite3
import json

# Укажите путь к вашему файлу базы данных
DB_PATH = "fsnb2020.db"

def inspect_sqlite_db(db_path: str):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row  # Позволяет обращаться к полям по именам колонок
    cursor = conn.cursor()

    # Получаем список всех таблиц в базе (исключая системные)
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
    tables = [row["name"] for row in cursor.fetchall()]

    if not tables:
        print("В базе данных не найдено пользовательских таблиц.")
        return

    print(f"Найдено таблиц: {len(tables)}\n" + "=" * 50)

    for table in tables:
        print(f"\n📌 ТАБЛИЦА: {table}")

        # 1. Получаем структуру колонок (cid, name, type, notnull, dflt_value, pk)
        cursor.execute(f'PRAGMA table_info("{table}");')
        columns = cursor.fetchall()
        
        print("   Структура колонок:")
        for col in columns:
            pk_mark = " [PK]" if col["pk"] else ""
            not_null = " NOT NULL" if col["notnull"] else ""
            print(f"    - {col['name']} ({col['type']}{not_null}{pk_mark})")

        # 2. Получаем количество строк в таблице
        cursor.execute(f'SELECT COUNT(*) as cnt FROM "{table}";')
        count = cursor.fetchone()["cnt"]
        print(f"   Всего строк: {count}")

        # 3. Выводим 1-ю строку в качестве примера
        cursor.execute(f'SELECT * FROM "{table}" LIMIT 1;')
        first_row = cursor.fetchone()
        
        print("   Пример 1-й строки:")
        if first_row:
            row_dict = dict(first_row)
            # Красивый вывод через JSON (ensure_ascii=False сохраняет кириллицу)
            print(json.dumps(row_dict, indent=4, ensure_ascii=False, default=str))
        else:
            print("    (Таблица пуста)")
            
        print("-" * 50)

    conn.close()

if __name__ == "__main__":
    inspect_sqlite_db(DB_PATH)
