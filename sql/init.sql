-- sql/init.sql
-- Скрипт инициализации базы данных Aircraft Tracker

CREATE TABLE IF NOT EXISTS countries (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) UNIQUE NOT NULL,
    south FLOAT NOT NULL,
    north FLOAT NOT NULL,
    west FLOAT NOT NULL,
    east FLOAT NOT NULL
);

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

-- Индексы для ускорения частых запросов
CREATE INDEX IF NOT EXISTS idx_aeroplanes_country_id ON aeroplanes(country_id);
CREATE INDEX IF NOT EXISTS idx_aeroplanes_velocity ON aeroplanes(velocity);
CREATE INDEX IF NOT EXISTS idx_aeroplanes_callsign ON aeroplanes(callsign);