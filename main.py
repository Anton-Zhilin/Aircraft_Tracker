"""
Точка входа в приложение Aircraft Tracker.

Поддерживает два режима работы:
- JSON: сохранение данных в файл (быстро, без настроек)
- PostgreSQL: сохранение в БД с аналитическими запросами

Пример запуска:
    poetry run python main.py
"""

import sys
from typing import List, Optional

from aircraft_tracker.api import AeroplanesAPI
from aircraft_tracker.models import Aeroplane, AeroplaneParser
from aircraft_tracker.storage import JSONStorage

# Вспомогательные функции для обработки данных


def filter_by_country(planes: List[Aeroplane], countries: List[str]) -> List[Aeroplane]:
    """
    Фильтрует самолёты по списку стран регистрации (без учёта регистра).
    """
    if not countries:
        return planes

    countries_lower = [c.strip().lower() for c in countries]
    return [p for p in planes if p.origin_country.lower() in countries_lower]


def filter_by_altitude(planes: List[Aeroplane], min_alt: float, max_alt: float) -> List[Aeroplane]:
    """
    Фильтрует самолёты по диапазону барометрической высоты.
    """
    result = []
    for p in planes:
        if p.baro_altitude is not None:
            if min_alt <= p.baro_altitude <= max_alt:
                result.append(p)
    return result


def sort_by_altitude_desc(planes: List[Aeroplane]) -> List[Aeroplane]:
    """
    Сортирует самолёты по высоте по убыванию (от самых высоких к низким).
    """
    return sorted(planes, reverse=True)


def get_top_n(planes: List[Aeroplane], n: int) -> List[Aeroplane]:
    """
    Возвращает первые N элементов списка.
    """
    return planes[:n]


def print_aeroplanes(planes: List[Aeroplane]) -> None:
    """
    Красивый вывод списка самолётов в консоль.

    """
    if not planes:
        print("\n⚠️ Самолёты не найдены по заданным критериям.")
        return

    print(f"\n✅ Найдено самолётов: {len(planes)}")
    print("-" * 80)
    print(f"{'Позывной':<12} | {'Страна':<20} | {'Статус':<10} | {'Высота (м)':<12} | {'Скорость (м/с)'}")
    print("-" * 80)

    for p in planes:
        alt_str = f"{p.baro_altitude:.1f}" if p.baro_altitude is not None else "Н/Д"
        vel_str = f"{p.velocity:.1f}" if p.velocity is not None else "Н/Д"
        status = "На земле" if p.on_ground else "В воздухе"

        print(f"{p.callsign:<12} | {p.origin_country:<20} | {status:<10} | {alt_str:<12} | {vel_str}")
    print("-" * 80)


# Функции для работы с PostgreSQL (аналитика)


def print_db_analytics(db) -> None:
    """
    Выводит аналитические отчёты из базы данных PostgreSQL.

    Демонстрирует работу всех методов DBManager:
    - get_countries_and_aeroplanes_count
    - get_avg_speed
    - get_aeroplanes_with_higher_speed
    - get_aeroplanes_with_keyword

    :param db: Экземпляр DBManager с активным подключением.
    """
    try:
        # 1. Страны и количество самолётов
        print("\n" + "=" * 60)
        print("📊 Страны и количество самолётов в их пространстве")
        print("=" * 60)
        countries_data = db.get_countries_and_aeroplanes_count()
        if countries_data:
            print(f"{'Страна':<20} | {'Количество самолётов'}")
            print("-" * 40)
            for row in countries_data:
                print(f"{row['country']:<20} | {row['count']}")
        else:
            print("⚠️ Нет данных о странах.")

        # 2. Средняя скорость
        print("\n" + "=" * 60)
        print("⚡ Средняя скорость по всем самолётам")
        print("=" * 60)
        avg_speed = db.get_avg_speed()
        if avg_speed is not None:
            print(f"Средняя скорость: {avg_speed:.2f} м/с ({avg_speed * 3.6:.1f} км/ч)")
        else:
            print("⚠️ Нет данных о скорости.")

        # 3. Самолёты выше средней скорости
        print("\n" + "=" * 60)
        print("🚀 Самолёты со скоростью выше средней")
        print("=" * 60)
        fast_planes = db.get_aeroplanes_with_higher_speed()
        print(f"Найдено: {len(fast_planes)} самолётов")
        if fast_planes:
            print(
                f"{'Позывной':<12} | {'Страна рег.':<18} | {'Скорость (м/с)':<15} | {'Высота (м)':<12} | {'Воздушное пространство'}"
            )
            print("-" * 80)
            for p in fast_planes[:15]:  # Первые 15 для читаемости
                vel = f"{p['velocity']:.1f}" if p["velocity"] is not None else "Н/Д"
                alt = f"{p['baro_altitude']:.1f}" if p["baro_altitude"] is not None else "Н/Д"
                country = p["current_country"] or "Неизвестно"
                print(f"{p['callsign']:<12} | {p['origin_country']:<18} | {vel:<15} | {alt:<12} | {country}")
            if len(fast_planes) > 15:
                print(f"... и ещё {len(fast_planes) - 15} самолётов")

        # 4. Поиск по ключевому слову
        print("\n" + "=" * 60)
        keyword = input("🔍 Введите ключевое слово для поиска в позывных (например, LUF, ACA, BAW): ").strip()
        if keyword:
            keyword_planes = db.get_aeroplanes_with_keyword(keyword)
            print(f"\nНайдено самолётов с позывным, содержащим '{keyword}': {len(keyword_planes)}")
            if keyword_planes:
                print(f"{'Позывной':<12} | {'Страна рег.':<18} | {'Скорость (м/с)':<15} | {'Высота (м)':<12}")
                print("-" * 60)
                for p in keyword_planes[:20]:
                    vel = f"{p['velocity']:.1f}" if p["velocity"] is not None else "Н/Д"
                    alt = f"{p['baro_altitude']:.1f}" if p["baro_altitude"] is not None else "Н/Д"
                    print(f"{p['callsign']:<12} | {p['origin_country']:<18} | {vel:<15} | {alt:<12}")
                if len(keyword_planes) > 20:
                    print(f"... и ещё {len(keyword_planes) - 20} самолётов")
        else:
            print("⚠️ Поиск пропущен.")

    except Exception as e:
        print(f"❌ Ошибка при выполнении аналитических запросов: {e}")


# Основная функция взаимодействия с пользователем


def user_interaction() -> None:
    """
    Основная функция взаимодействия с пользователем через консоль.

    Предлагает выбрать режим работы (JSON или PostgreSQL),
    получает данные через API, сохраняет их и выводит результаты.
    """
    print("=" * 60)
    print(" 🛩️  Добро пожаловать в Aircraft Tracker!")
    print("=" * 60)

    # Выбор режима работы
    print("\n📦 Выберите режим работы:")
    print("  1 — JSON (быстро, без настроек)")
    print("  2 — PostgreSQL (с аналитическими запросами)")
    mode = input("Ваш выбор (1 или 2): ").strip()

    # 1. Запрос страны
    country = input("\n🌍 Введите название страны для поиска (на английском, например, Spain):\n").strip()
    if not country:
        print("❌ Название страны не может быть пустым. Завершение работы.")
        return

    # 2. Получение данных через API
    try:
        print(f"\n⏳ Запрос данных для страны '{country}'...")
        api = AeroplanesAPI()
        raw_data = api.get_aeroplanes(country)

        # 3. Преобразование сырых данных в объекты
        aeroplanes = AeroplaneParser.parse_from_opensky_response(raw_data)
        print(f"✅ Успешно получены данные о {len(aeroplanes)} самолётах.")

        if not aeroplanes:
            print("⚠️ В данном воздушном пространстве сейчас нет зарегистрированных самолётов.")
            return

        # 4. Сохранение данных в зависимости от режима
        if mode == "2":
            # Режим PostgreSQL
            try:
                from aircraft_tracker.db_manager import DBManager

                print("\n💾 Подключение к PostgreSQL...")
                with DBManager() as db:
                    db.initialize_database()
                    db.populate_from_api([country])
                    print("✅ Данные сохранены в базу данных.")

                    # Спрашиваем, показать ли аналитику
                    show_analytics = input("\n📊 Показать аналитические отчёты из БД? (да/нет): ").strip().lower()
                    if show_analytics in ("да", "yes", "y", "1"):
                        print_db_analytics(db)

            except ImportError:
                print("⚠️ Модуль DBManager не найден. Переключаюсь на режим JSON.")
                _save_to_json(aeroplanes)
            except Exception as db_error:
                print(f"⚠️ Ошибка работы с БД: {db_error}")
                print("💾 Сохраняю данные в JSON вместо БД.")
                _save_to_json(aeroplanes)
        else:
            # Режим JSON (по умолчанию)
            _save_to_json(aeroplanes)

    except ValueError as ve:
        print(f"❌ Ошибка данных: {ve}")
        return
    except Exception as e:
        print(f"❌ Произошла непредвиденная ошибка при запросе: {e}")
        return

    # 5. Интерактивная фильтрация и сортировка (работает в обоих режимах)
    print("\n--- Настройка фильтров ---")

    # Топ N
    top_n_str = input("🔝 Введите количество самолётов для вывода в ТОП (по высоте):\n").strip()
    try:
        top_n = int(top_n_str) if top_n_str else 10
        if top_n <= 0:
            top_n = 10
    except ValueError:
        print("⚠️ Неверный формат числа, установлено значение по умолчанию: 10")
        top_n = 10

    # Фильтр по стране регистрации
    filter_countries_str = input(
        "🏳️ Введите страны регистрации для фильтрации (через пробел, или Enter для пропуска):\n"
    ).strip()
    filter_countries = filter_countries_str.split() if filter_countries_str else []

    # Фильтр по высоте
    altitude_range_str = input(
        "☁️ Введите диапазон высот полёта (например, '5000 - 10000', или Enter для пропуска):\n"
    ).strip()
    min_alt, max_alt = -99999.0, 99999.0
    if altitude_range_str:
        try:
            parts = altitude_range_str.replace("-", " ").split()
            if len(parts) == 2:
                min_alt, max_alt = float(parts[0]), float(parts[1])
            else:
                print("⚠️ Неверный формат диапазона, фильтрация по высоте пропущена.")
        except ValueError:
            print("⚠️ Неверный формат чисел, фильтрация по высоте пропущена.")

    # 6. Применение логики обработки
    print("\n⚙️  Обработка данных...")

    filtered_aeroplanes = filter_by_country(aeroplanes, filter_countries)
    ranged_aeroplanes = filter_by_altitude(filtered_aeroplanes, min_alt, max_alt)
    sorted_aeroplanes = sort_by_altitude_desc(ranged_aeroplanes)
    top_aeroplanes = get_top_n(sorted_aeroplanes, top_n)

    # 7. Вывод результата
    print_aeroplanes(top_aeroplanes)


def _save_to_json(aeroplanes: List[Aeroplane]) -> None:
    """
    Сохраняет список самолётов в JSON-файл.
    """
    storage = JSONStorage("aeroplanes_data.json")
    storage.save_all_aeroplanes(aeroplanes, mode="overwrite")
    print("✅ Данные успешно сохранены в aeroplanes_data.json.")


if __name__ == "__main__":
    try:
        user_interaction()
    except KeyboardInterrupt:
        print("\n\n👋 Программа завершена пользователем.")
        sys.exit(0)

