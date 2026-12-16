import json
import sqlite3
import re

from contextlib import closing

from datetime import datetime, timezone

from src.integrations.garmin_api import get_activities as get_garmin_activities

from src.athletes.credentials import (
    DATABASE_PATH,
    initialize_database,
    save_api_key,
    get_api_key as get_stored_api_key
)

from src.integrations.intervals_api import (
    get_athlete_data,
    get_wellness as get_intervals_wellness
)

DEFAULT_DATA_SOURCES = {
    "training": {
        "primary": "intervals",
        "additional": []
    },
    "recovery": {
        "primary": "intervals",
        "additional": []
    },
    "detailed_activity": {
        "primary": "intervals",
        "additional": []
    }
}


DEFAULT_ATHLETE_CAPABILITIES = {
    "power_measurement_available": True,
    "power_source": None,
    "has_indoor_trainer": False,
    "has_heart_rate_monitor": True,
    "has_cadence_sensor": False,
}


def initialize_athlete_capabilities_table():
    initialize_database()

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS athlete_capabilities (
                athlete_id TEXT PRIMARY KEY,
                power_measurement_available INTEGER NOT NULL DEFAULT 1,
                power_source TEXT,
                has_indoor_trainer INTEGER NOT NULL DEFAULT 0,
                has_heart_rate_monitor INTEGER NOT NULL DEFAULT 1,
                has_cadence_sensor INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (athlete_id)
                    REFERENCES athletes (athlete_id)
                    ON DELETE CASCADE
            )
        """)

class AthleteIdentityMigrationError(RuntimeError):
    """Existing identity data requires manual review; no automatic reassignment."""


def normalize_telegram_id(telegram_id):
    """Canonical positive decimal Telegram user ID, not a chat or username."""
    if isinstance(telegram_id, bool) or not isinstance(telegram_id, (int, str)):
        raise ValueError("Некорректный Telegram ID")
    value = str(telegram_id)
    if not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) > 2**63 - 1:
        raise ValueError("Некорректный Telegram ID")
    return value


def initialize_athletes_table():
    initialize_database()

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS athletes (
                athlete_id TEXT PRIMARY KEY,
                telegram_id TEXT,
                intervals_athlete_id TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                data_sources TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        # Do not silently normalize or assign pre-existing ambiguous identities.
        rows = connection.execute(
            "SELECT telegram_id FROM athletes WHERE telegram_id IS NOT NULL"
        ).fetchall()
        seen = set()
        for (value,) in rows:
            try:
                canonical = normalize_telegram_id(value)
            except ValueError:
                raise AthleteIdentityMigrationError(
                    "Обнаружен некорректный Telegram ID; нужна ручная проверка базы"
                ) from None
            if canonical in seen:
                raise AthleteIdentityMigrationError(
                    "Обнаружены повторяющиеся Telegram ID; нужна ручная проверка базы"
                )
            seen.add(canonical)
        connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS ux_athletes_telegram_id
            ON athletes(telegram_id) WHERE telegram_id IS NOT NULL
        """)


def register_athlete(api_key, telegram_id=None, data_sources=None):
    """Trusted registration entry point; verify explicit key before any write.

    Passing no Telegram ID is the legacy/local administrative path, not
    authentication for an untrusted Telegram request.
    """
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("API-ключ не может быть пустым")
    requested_id = (
        normalize_telegram_id(telegram_id) if telegram_id is not None else None
    )
    api_key = api_key.strip()
    # Network I/O is outside the SQLite write lock.
    athlete_data = get_athlete_data(api_key=api_key)
    intervals_id = athlete_data.get("id")
    name = athlete_data.get("name")
    if not intervals_id:
        raise ValueError("Intervals.icu не вернул ID спортсмена")
    if not name:
        raise ValueError("Intervals.icu не вернул имя спортсмена")
    athlete_id = str(intervals_id)
    initialize_athletes_table()

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT telegram_id, data_sources FROM athletes WHERE athlete_id = ?",
            (athlete_id,),
        ).fetchone()
        other = connection.execute(
            "SELECT athlete_id FROM athletes WHERE intervals_athlete_id = ?",
            (athlete_id,),
        ).fetchone()
        if other is not None and other[0] != athlete_id:
            raise ValueError("Аккаунт уже зарегистрирован")
        previous_id = existing[0] if existing else None
        if previous_id is not None and requested_id is not None and previous_id != requested_id:
            raise ValueError("Этот аккаунт Intervals.icu уже зарегистрирован другим пользователем Telegram")
        effective_id = requested_id if requested_id is not None else previous_id
        if effective_id is not None:
            owner = connection.execute(
                "SELECT athlete_id FROM athletes WHERE telegram_id = ?",
                (effective_id,),
            ).fetchone()
            if owner is not None and owner[0] != athlete_id:
                raise ValueError("Telegram ID уже привязан к другому спортсмену")

        if data_sources is not None:
            sources = data_sources
        elif existing is not None:
            sources = json.loads(existing[1])
        else:
            sources = DEFAULT_DATA_SOURCES
        sources_json = json.dumps(sources, ensure_ascii=False)
        connection.execute("""
            INSERT INTO athletes (
                athlete_id, telegram_id, intervals_athlete_id, name,
                data_sources, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(athlete_id) DO UPDATE SET
                telegram_id = excluded.telegram_id,
                name = excluded.name,
                data_sources = excluded.data_sources
        """, (athlete_id, effective_id, athlete_id, name, sources_json,
              datetime.now(timezone.utc).isoformat()))
        save_api_key(athlete_id=athlete_id, provider="intervals",
                     api_key=api_key, connection=connection)

    return {
        "athlete_id": athlete_id,
        "intervals_athlete_id": athlete_id,
        "name": name,
        # Preserve the legacy caller-supplied type when explicitly provided.
        "telegram_id": telegram_id if telegram_id is not None else effective_id,
        "data_sources": json.loads(sources_json),
        "registered": True,
    }


def get_athlete_by_telegram_id(telegram_id):
    """Resolve identity using a trusted Telegram user ID; never use a default."""
    canonical = normalize_telegram_id(telegram_id)
    initialize_athletes_table()
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM athletes WHERE telegram_id = ?", (canonical,)
        ).fetchone()
    if row is None:
        return None
    return {
        "athlete_id": row["athlete_id"],
        "telegram_id": row["telegram_id"],
        "intervals_athlete_id": row["intervals_athlete_id"],
        "name": row["name"],
        "data_sources": json.loads(row["data_sources"]),
        "created_at": row["created_at"],
    }


def get_athlete(athlete_id):
    initialize_athletes_table()

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.row_factory = sqlite3.Row

        row = connection.execute(
            """
            SELECT *
            FROM athletes
            WHERE athlete_id = ?
            """,
            (str(athlete_id),)
        ).fetchone()

    if row is None:
        return None

    return {
        "athlete_id": row["athlete_id"],
        "telegram_id": row["telegram_id"],
        "intervals_athlete_id": row["intervals_athlete_id"],
        "name": row["name"],
        "data_sources": json.loads(row["data_sources"]),
        "created_at": row["created_at"]
    }


def save_athlete_capabilities(athlete_id, capabilities=None):
    athlete = get_athlete(athlete_id)

    if athlete is None:
        raise ValueError("Спортсмен не найден в базе данных")

    current = get_athlete_capabilities(athlete_id)

    updated = {
        **current,
        **(capabilities or {})
    }

    allowed_fields = set(DEFAULT_ATHLETE_CAPABILITIES)

    unknown_fields = set(updated) - allowed_fields

    if unknown_fields:
        raise ValueError(
            f"Неизвестные возможности спортсмена: {unknown_fields}"
        )

    for field in (
        "power_measurement_available",
        "has_indoor_trainer",
        "has_heart_rate_monitor",
        "has_cadence_sensor",
    ):
        if not isinstance(updated[field], bool):
            raise ValueError(f"{field} должен иметь значение bool")

    allowed_sources = {
        None,
        "pedals",
        "crank",
        "spider",
        "trainer",
    }

    if updated["power_source"] not in allowed_sources:
        raise ValueError("Некорректный источник измерения мощности")

    if (
        not updated["power_measurement_available"]
        and updated["power_source"] is not None
    ):
        raise ValueError(
            "Нельзя указывать источник мощности, "
            "если измерение мощности недоступно"
        )

    initialize_athlete_capabilities_table()

    updated_at = datetime.now(timezone.utc).isoformat()

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute(
            """
            INSERT INTO athlete_capabilities (
                athlete_id,
                power_measurement_available,
                power_source,
                has_indoor_trainer,
                has_heart_rate_monitor,
                has_cadence_sensor,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(athlete_id)
            DO UPDATE SET
                power_measurement_available =
                    excluded.power_measurement_available,
                power_source = excluded.power_source,
                has_indoor_trainer = excluded.has_indoor_trainer,
                has_heart_rate_monitor =
                    excluded.has_heart_rate_monitor,
                has_cadence_sensor = excluded.has_cadence_sensor,
                updated_at = excluded.updated_at
            """,
            (
                str(athlete_id),
                int(updated["power_measurement_available"]),
                updated["power_source"],
                int(updated["has_indoor_trainer"]),
                int(updated["has_heart_rate_monitor"]),
                int(updated["has_cadence_sensor"]),
                updated_at,
            )
        )

    return get_athlete_capabilities(athlete_id)


def get_athlete_capabilities(athlete_id):
    initialize_athlete_capabilities_table()

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.row_factory = sqlite3.Row

        row = connection.execute(
            """
            SELECT *
            FROM athlete_capabilities
            WHERE athlete_id = ?
            """,
            (str(athlete_id),)
        ).fetchone()

    if row is None:
        return DEFAULT_ATHLETE_CAPABILITIES.copy()

    return {
        "power_measurement_available":
            bool(row["power_measurement_available"]),
        "power_source": row["power_source"],
        "has_indoor_trainer": bool(row["has_indoor_trainer"]),
        "has_heart_rate_monitor": bool(row["has_heart_rate_monitor"]),
        "has_cadence_sensor": bool(row["has_cadence_sensor"]),
    }

def get_all_athletes():
    initialize_athletes_table()

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        rows = connection.execute(
            """
            SELECT athlete_id
            FROM athletes
            ORDER BY name
            """
        ).fetchall()

    return [
        get_athlete(row[0])
        for row in rows
    ]

def delete_athlete(athlete_id):
    initialize_athletes_table()

    with closing(sqlite3.connect(DATABASE_PATH)) as connection, connection:
        connection.execute(
            "DELETE FROM credentials WHERE athlete_id = ?",
            (str(athlete_id),)
        )

        cursor = connection.execute(
            "DELETE FROM athletes WHERE athlete_id = ?",
            (str(athlete_id),)
        )

    return cursor.rowcount > 0


def get_registered_athlete_data(athlete_id):
    """
    Загружает данные конкретного зарегистрированного спортсмена
    из Intervals.icu, используя его сохранённый API-ключ.
    """

    athlete = get_athlete(athlete_id)

    if athlete is None:
        raise ValueError("Спортсмен не найден в базе данных")

    api_key = get_stored_api_key(
        athlete_id=str(athlete_id),
        provider="intervals"
    )

    if api_key is None:
        raise ValueError("Для спортсмена не найден API-ключ Intervals.icu")

    athlete_data = get_athlete_data(api_key=api_key)

    expected_id = str(athlete["intervals_athlete_id"])
    actual_id = str(athlete_data.get("id"))

    if actual_id != expected_id:
        raise ValueError(
            "ID спортсмена из Intervals.icu не совпадает с зарегистрированным"
        )

    return athlete_data


def get_normalized_athlete_profile(athlete_id):
    """
    Возвращает профиль спортсмена в едином формате
    для аналитических модулей AI Cycling Coach.
    """

    data = get_registered_athlete_data(athlete_id)

    height = data.get("height")

    if height is not None:
        # Intervals.icu возвращает рост в метрах.
        # В проекте используем сантиметры.
        height = round(height * 100)

    ftp = data.get("ftp")
    weight = data.get("weight")

    ftp_per_kg = None

    if ftp is not None and weight is not None and weight > 0:
        ftp_per_kg = round(ftp / weight, 2)

    return {
        "athlete_id": str(data["id"]),
        "name": data.get("name"),
        "weight": weight,
        "height": height,
        "ftp": ftp,
        "indoor_ftp": data.get("indoor_ftp"),
        "ftp_per_kg": ftp_per_kg,
        "lthr": data.get("lthr"),
        "max_heart_rate": data.get("max_hr"),
        "power_zones": data.get("power_zones"),
        "power_zone_names": data.get("power_zone_names"),
        "hr_zones": data.get("hr_zones"),
        "hr_zone_names": data.get("hr_zone_names"),
    }


def get_registered_athlete_wellness(athlete_id, days=30):
    """
    Получает данные восстановления конкретного спортсмена
    из Intervals.icu с использованием его сохранённого API-ключа.
    """

    athlete = get_athlete(athlete_id)

    if athlete is None:
        raise ValueError("Спортсмен не найден в базе данных")

    api_key = get_stored_api_key(
        athlete_id=str(athlete_id),
        provider="intervals"
    )

    if api_key is None:
        raise ValueError("Для спортсмена не найден API-ключ Intervals.icu")

    return get_intervals_wellness(
        days=days,
        api_key=api_key
    )


def get_registered_athlete_activities(athlete_id, days=30):
    """
    Загружает Garmin-активности конкретного спортсмена
    по его индивидуальному API-ключу.
    """

    athlete = get_athlete(athlete_id)

    if athlete is None:
        raise ValueError("Спортсмен не найден в базе данных")

    api_key = get_stored_api_key(
        athlete_id=str(athlete_id),
        provider="garmin"
    )

    if api_key is None:
        raise ValueError("Для спортсмена не найден API-ключ Garmin")

    return get_garmin_activities(
        days=days,
        api_key=api_key
    )
