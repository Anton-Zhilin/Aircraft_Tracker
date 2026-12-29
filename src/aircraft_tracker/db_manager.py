import os
from typing import List, Dict, Any, Optional, Tuple

import psycopg2
from psycopg2 import pool, sql, extras
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

from aircraft_tracker.api import AeroplanesAPI
from aircraft_tracker.models import AeroplaneParser


class DBManager:
    """
    Класс для управления подключением к PostgreSQL и работы с данными.

    Реализует:
    - Подключение к БД через psycopg2
    - Инициализацию таблиц
    - Заполнение данными через API
    - Аналитические запросы (средняя скорость, топ, фильтрация)
    """

    def __init__(self) -> None:
        """Загружает переменные окружения и инициализирует параметры подключения."""
        # Загружаем .env из корня проекта
        load_dotenv()

        self.db_params = {
            "dbname": os.getenv("DATABASE_NAME", "aircraft_tracker"),
            "user": os.getenv("DATABASE_USER", "postgres"),
            "password": os.getenv("DATABASE_PASSWORD", "12345"),
            "host": os.getenv("DATABASE_HOST", "127.0.0.1"),
            "port": os.getenv("DATABASE_PORT", "5432"),
        }

        self.connection = None

    def _get_connection(self):
        """Создаёт и возвращает подключение к БД."""
        if self.connection is None or self.connection.closed:
            self.connection = psycopg2.connect(**self.db_params)
            self.connection.autocommit = True  # Автокоммит для DDL-операций
        return self.connection

    def close(self) -> None:
        """Закрывает подключение к БД."""
        if self.connection and not self.connection.closed:
            self.connection.close()
            self.connection = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    # Инициализация БД

    def initialize_database(self) -> None:
        """
        Создаёт таблицы countries и aeroplanes, если они не существуют.
        Читает SQL-скрипт из файла sql/init.sql.
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            # Путь к SQL-скрипту (относительно корня проекта)
            script_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                "sql",
                "init.sql"
            )

            with open(script_path, "r", encoding="utf-8") as f:
                sql_script = f.read()

            cursor.execute(sql_script)
            print("✅ Таблицы countries и aeroplanes успешно созданы или уже существуют.")

        except FileNotFoundError:
            print("⚠️ Файл sql/init.sql не найден. Создаю таблицы напрямую.")
            self._create_tables_directly(cursor)
        except psycopg2.Error as e:
            print(f"❌ Ошибка при инициализации БД: {e}")
            raise
        finally:
            cursor.close()

    def _create_tables_directly(self, cursor) -> None:
        """Создаёт таблицы напрямую, если SQL-файл не найден."""
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS countries (
                id SERIAL PRIMARY KEY,
                name VARCHAR(100) UNIQUE NOT NULL,
                south FLOAT NOT NULL,
                north FLOAT NOT NULL,
                west FLOAT NOT NULL,
                east FLOAT NOT NULL
            );
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS aeroplanes (
                id SERIAL PRIMARY KEY,
                icao24 VARCHAR(10) UNIQUE NOT NULL,
                callsign VARCHAR(20),
                origin_country VARCHAR(100),
                baro_altitude FLOAT,
                velocity FLOAT,
                on_ground BOOLEAN DEFAULT FALSE,
                country_id INTEGER REFERENCES countries(id) ON DELETE SET NULL
            );
        """)

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_aeroplanes_country_id ON aeroplanes(country_id);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_aeroplanes_velocity ON aeroplanes(velocity);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_aeroplanes_callsign ON aeroplanes(callsign);")

        print("✅ Таблицы созданы напрямую.")

    # Заполнение БД данными через API

    def populate_from_api(self, countries: List[str]) -> None:
        """
        Получает данные о самолётах для списка стран через API и сохраняет в БД.

        :param countries: Список названий стран на английском языке.
        """
        api = AeroplanesAPI()

        for country_name in countries:
            print(f"\n⏳ Обработка страны: {country_name}")

            try:
                # 1. Получаем координаты страны
                bbox = api.get_country_coordinates(country_name)
                south, north, west, east = map(float, bbox)

                # 2. Вставляем страну в БД (или обновляем, если уже есть)
                country_id = self._upsert_country(country_name, south, north, west, east)

                # 3. Получаем данные о самолётах
                raw_data = api.get_aeroplanes(country_name)
                aeroplanes = AeroplaneParser.parse_from_opensky_response(raw_data)

                # 4. Вставляем самолёты в БД
                self._insert_aeroplanes(aeroplanes, country_id)

                print(f"✅ {country_name}: добавлено {len(aeroplanes)} самолётов.")

            except Exception as e:
                print(f"❌ Ошибка при обработке {country_name}: {e}")
                continue

    def _upsert_country(self, name: str, south: float, north: float, west: float, east: float) -> int:
        """
        Вставляет страну или обновляет её координаты, если она уже есть.
        Возвращает id страны.
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute(
                """
                INSERT INTO countries (name, south, north, west, east)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (name) 
                DO UPDATE SET south = EXCLUDED.south, north = EXCLUDED.north, 
                              west = EXCLUDED.west, east = EXCLUDED.east
                RETURNING id;
                """,
                (name, south, north, west, east)
            )
            country_id = cursor.fetchone()[0]
            return country_id
        finally:
            cursor.close()

    def _insert_aeroplanes(self, aeroplanes: list, country_id: int) -> None:
        """
        Массовая вставка самолётов с обновлением при конфликте (ON CONFLICT).
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            for plane in aeroplanes:
                cursor.execute(
                    """
                    INSERT INTO aeroplanes 
                    (icao24, callsign, origin_country, baro_altitude, velocity, on_ground, country_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (icao24) 
                    DO UPDATE SET 
                        callsign = EXCLUDED.callsign,
                        origin_country = EXCLUDED.origin_country,
                        baro_altitude = EXCLUDED.baro_altitude,
                        velocity = EXCLUDED.velocity,
                        on_ground = EXCLUDED.on_ground,
                        country_id = EXCLUDED.country_id;
                    """,
                    (
                        plane.icao24,
                        plane.callsign,
                        plane.origin_country,
                        plane.baro_altitude,
                        plane.velocity,
                        plane.on_ground,
                        country_id
                    )
                )
        finally:
            cursor.close()

    def clear_tables(self) -> None:
        """Очищает таблицы aeroplanes и countries (для повторного заполнения)."""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("DELETE FROM aeroplanes;")
            cursor.execute("DELETE FROM countries;")
            print("✅ Таблицы очищены.")
        finally:
            cursor.close()

    # Аналитические запросы

    def get_countries_and_aeroplanes_count(self) -> List[Dict[str, Any]]:
        """
        Получает список всех стран и количество самолётов в их воздушных пространствах.

        :return: Список словарей [{'country': 'Spain', 'count': 150}, ...]
        """
        conn = self._get_connection()
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        try:
            cursor.execute(
                """
                SELECT c.name AS country, COUNT(a.id) AS count
                FROM countries c
                LEFT JOIN aeroplanes a ON c.id = a.country_id
                GROUP BY c.id, c.name
                ORDER BY count DESC;
                """
            )
            return cursor.fetchall()
        finally:
            cursor.close()

    def get_all_aeroplanes(self) -> List[Dict[str, Any]]:
        """
        Получает список всех воздушных судов из БД.

        :return: Список словарей с данными самолётов.
        """
        conn = self._get_connection()
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        try:
            cursor.execute(
                """
                SELECT 
                    a.icao24,
                    a.callsign,
                    a.origin_country,
                    a.baro_altitude,
                    a.velocity,
                    a.on_ground,
                    c.name AS current_country
                FROM aeroplanes a
                LEFT JOIN countries c ON a.country_id = c.id
                ORDER BY a.velocity DESC NULLS LAST;
                """
            )
            return cursor.fetchall()
        finally:
            cursor.close()

    def get_avg_speed(self) -> Optional[float]:
        """
        Получает среднюю скорость по всем самолётам.

        :return: Среднее значение скорости (float) или None, если данных нет.
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute(
                """
                SELECT AVG(velocity) AS avg_speed
                FROM aeroplanes
                WHERE velocity IS NOT NULL;
                """
            )
            result = cursor.fetchone()
            return result[0] if result and result[0] is not None else None
        finally:
            cursor.close()

    def get_aeroplanes_with_higher_speed(self) -> List[Dict[str, Any]]:
        """
        Получает список всех самолётов, у которых скорость выше средней.

        :return: Список словарей с данными самолётов.
        """
        conn = self._get_connection()
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        try:
            cursor.execute(
                """
                SELECT 
                    a.icao24,
                    a.callsign,
                    a.origin_country,
                    a.velocity,
                    a.baro_altitude,
                    c.name AS current_country
                FROM aeroplanes a
                LEFT JOIN countries c ON a.country_id = c.id
                WHERE a.velocity > (
                    SELECT AVG(velocity) 
                    FROM aeroplanes 
                    WHERE velocity IS NOT NULL
                )
                ORDER BY a.velocity DESC;
                """
            )
            return cursor.fetchall()
        finally:
            cursor.close()

    def get_aeroplanes_with_keyword(self, keyword: str) -> List[Dict[str, Any]]:
        """
        Получает список всех самолётов, в позывном которых содержатся переданные символы.

        :param keyword: Строка для поиска в позывном (например, 'ACA' для Air Canada).
        :return: Список словарей с данными самолётов.
        """
        conn = self._get_connection()
        cursor = conn.cursor(cursor_factory=RealDictCursor)

        try:
            # Используем ILIKE для регистронезависимого поиска
            cursor.execute(
                """
                SELECT 
                    a.icao24,
                    a.callsign,
                    a.origin_country,
                    a.velocity,
                    a.baro_altitude,
                    c.name AS current_country
                FROM aeroplanes a
                LEFT JOIN countries c ON a.country_id = c.id
                WHERE a.callsign ILIKE %s
                ORDER BY a.callsign;
                """,
                (f"%{keyword}%",)
            )
            return cursor.fetchall()
        finally:
            cursor.close()

    # Вспомогательные методы

    def get_country_count(self) -> int:
        """Возвращает количество стран в БД."""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT COUNT(*) FROM countries;")
            return cursor.fetchone()[0]
        finally:
            cursor.close()

    def get_aeroplane_count(self) -> int:
        """Возвращает количество самолётов в БД."""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT COUNT(*) FROM aeroplanes;")
            return cursor.fetchone()[0]
        finally:
            cursor.close()