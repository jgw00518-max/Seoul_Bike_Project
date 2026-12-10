CREATE TABLE IF NOT EXISTS bike_hourly_history (
    station_id INT NOT NULL,
    dt DATETIME NOT NULL,
    rent_count INT DEFAULT NULL,
    return_count INT DEFAULT NULL,
    net_change INT DEFAULT NULL,
    available_bikes INT DEFAULT NULL,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (station_id, dt),
    KEY idx_bike_hourly_dt (dt),
    CHECK (rent_count >= 0 AND return_count >= 0 AND available_bikes >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- The old schema filled stock-only rows with zeros. Let new rows keep unknown flows NULL.
-- Existing observations and timestamps are preserved.
ALTER TABLE bike_hourly_history
    MODIFY rent_count INT DEFAULT NULL COMMENT '대여건수. 미수집 시 NULL',
    MODIFY return_count INT DEFAULT NULL COMMENT '반납건수. 미수집 시 NULL',
    MODIFY net_change INT DEFAULT NULL COMMENT '순증감량. 미수집 시 NULL';

CREATE TABLE IF NOT EXISTS weather_air_forecast (
    dt DATETIME PRIMARY KEY,
    temperature FLOAT NOT NULL,
    precipitation FLOAT NOT NULL DEFAULT 0,
    wind_speed FLOAT NOT NULL DEFAULT 0,
    humidity FLOAT NOT NULL,
    snowfall FLOAT NOT NULL DEFAULT 0,
    pm10 FLOAT NOT NULL DEFAULT 0,
    pm2_5 FLOAT NOT NULL DEFAULT 0,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CHECK (precipitation >= 0 AND wind_speed >= 0 AND humidity BETWEEN 0 AND 100
           AND snowfall >= 0 AND pm10 >= 0 AND pm2_5 >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS weather_air_observation (
    dt DATETIME PRIMARY KEY,
    temperature FLOAT,
    precipitation FLOAT,
    wind_speed FLOAT,
    humidity FLOAT,
    snowfall FLOAT,
    apparent_temperature FLOAT,
    pm10 FLOAT,
    pm2_5 FLOAT,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
