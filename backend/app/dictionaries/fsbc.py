import csv
import sqlite3
from pathlib import Path
from typing import Optional, Dict
from app.core.config import settings


class FsbcProvider:
    """Универсальный провайдер справочника ФСБЦ / КСР (ФГИС ЦС) с ленивой загрузкой."""

    def __init__(self, dict_dir: Path):
        self.dict_dir = dict_dir
        self._cache: Dict[str, dict] = {}
        self._db_conn: Optional[sqlite3.Connection] = None
        self._loaded = False
        self._available = False

    def _init_source(self):
        """Автоматически ищет файл справочника в infra/dictionaries/fsbc/ при первом обращении."""
        if self._loaded:
            return
        self._loaded = True

        if not self.dict_dir.exists():
            return

        # 1. Приоритет: локальная база SQLite (быстро и не ест оперативную память)
        sqlite_files = list(self.dict_dir.glob("*.db")) + list(self.dict_dir.glob("*.sqlite"))
        if sqlite_files:
            self._db_conn = sqlite3.connect(str(sqlite_files[0]), check_same_thread=False)
            self._db_conn.row_factory = sqlite3.Row
            self._available = True
            return

        # 2. Альтернатива: CSV-выгрузка опендаты ФГИС ЦС
        csv_files = list(self.dict_dir.glob("*.csv"))
        if csv_files:
            self._load_csv(csv_files[0])
            self._available = True

    def _load_csv(self, csv_path: Path):
        """Загружает CSV-справочник в кэш памяти (ожидаются колонки code, name, unit, price)."""
        with open(csv_path, "r", encoding="utf-8-sig", errors="replace") as f:
            reader = csv.DictReader(f, delimiter=";")
            for row in reader:
                code = (row.get("code") or row.get("Код") or "").strip()
                if code:
                    self._cache[code] = {
                        "code": code,
                        "name": (row.get("name") or row.get("Наименование") or "").strip(),
                        "unit": (row.get("unit") or row.get("ЕдИзмерения") or "").strip(),
                        "price": self._to_float(row.get("price") or row.get("Цена")),
                    }

    @staticmethod
    def _to_float(val) -> Optional[float]:
        if not val:
            return None
        try:
            return float(str(val).replace(" ", "").replace(",", "."))
        except ValueError:
            return None

    @property
    def is_available(self) -> bool:
        """Возвращает True, если файл справочника уже загружен в infra/dictionaries/fsbc/."""
        self._init_source()
        return self._available

    def get_item(self, code: str) -> Optional[dict]:
        """Ищет ресурс/расценку по шифру ФСБЦ/КСР. Возвращает словарь или None."""
        self._init_source()
        if not self._available or not code:
            return None

        clean_code = code.strip()

        if self._db_conn:
            cur = self._db_conn.execute(
                "SELECT code, name, unit, price FROM fsbc WHERE code = ? LIMIT 1",
                (clean_code,),
            )
            row = cur.fetchone()
            return dict(row) if row else None

        return self._cache.get(clean_code)


# Единый экземпляр для импорта во всех правилах проверок
fsbc_db = FsbcProvider(settings.FSBC_DICTIONARY_PATH)
