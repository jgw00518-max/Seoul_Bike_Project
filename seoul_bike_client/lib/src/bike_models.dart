class BikeStation {
  const BikeStation({
    required this.id,
    required this.name,
    required this.available,
    required this.capacity,
    required this.latitude,
    required this.longitude,
    this.observedAt,
    this.stockSource = 'unavailable',
  });

  factory BikeStation.fromJson(Map<String, dynamic> json) => BikeStation(
    id: (json['station_id'] as num).toInt(),
    name: json['name'] as String,
    available: (json['available_bikes'] as num?)?.toInt(),
    capacity: (json['capacity'] as num).toInt(),
    latitude: (json['latitude'] as num).toDouble(),
    longitude: (json['longitude'] as num).toDouble(),
    observedAt: switch (json['observed_at']) {
      final String stamp => DateTime.parse(stamp),
      _ => null,
    },
    stockSource: json['stock_source'] as String,
  );

  final int id;
  final String name;
  final int? available;
  final int capacity;
  final double latitude;
  final double longitude;
  final DateTime? observedAt;
  final String stockSource;

  String get availableLabel => available == null ? '조회 불가' : '${available}대';
}

class StationList {
  const StationList(this.stations, {required this.isSnapshot});

  final List<BikeStation> stations;
  final bool isSnapshot;
}

class ForecastInterval {
  const ForecastInterval(this.lower, this.upper, this.method, {this.coverage});

  factory ForecastInterval.fromJson(Map<String, dynamic> json) =>
      ForecastInterval(
        (json['lower'] as num).toDouble(),
        (json['upper'] as num).toDouble(),
        json['method'] as String,
        coverage: (json['nominal_coverage'] as num?)?.toDouble(),
      );

  final double lower;
  final double upper;
  final String method;
  final double? coverage;

  String get rangeLabel => '${lower.floor()}~${upper.ceil()}대';

  String get description {
    if (method != 'model_interval') return '최근 실측 변동 참고 범위';
    final percent = coverage;
    return percent == null
        ? '모델 예측구간'
        : '모델 예측구간 · 명목 ${(percent * 100).round()}%';
  }
}

class BikeForecast {
  const BikeForecast({
    required this.hour,
    required this.targetAt,
    required this.available,
    this.interval,
    this.degraded = false,
  });

  factory BikeForecast.fromJson(Map<String, dynamic> json) => BikeForecast(
    hour: (json['hour'] as num).toInt(),
    targetAt: DateTime.parse(json['target_at'] as String),
    available: (json['available_bikes'] as num).toDouble(),
    interval: switch (json['interval']) {
      final Map<String, dynamic> data => ForecastInterval.fromJson(data),
      _ => null,
    },
    degraded: json['degraded'] as bool? ?? false,
  );

  final int hour;
  final DateTime targetAt;
  final double available;
  final ForecastInterval? interval;
  final bool degraded;

  String get availableLabel => '${available.round()}대';
}

class ForecastSeries {
  const ForecastSeries({
    required this.originAt,
    required this.asOfAt,
    required this.predictions,
  });

  factory ForecastSeries.fromJson(Map<String, dynamic> json) => ForecastSeries(
    originAt: DateTime.parse(json['origin_at'] as String),
    asOfAt: DateTime.parse(json['as_of_at'] as String),
    predictions: [
      for (final item in json['predictions'] as List<dynamic>)
        BikeForecast.fromJson(item as Map<String, dynamic>),
    ],
  );

  final DateTime originAt;
  final DateTime asOfAt;
  final List<BikeForecast> predictions;
}

String seoulTimeLabel(DateTime time) {
  final seoul = time.toUtc().add(const Duration(hours: 9));
  final hour = seoul.hour.toString().padLeft(2, '0');
  final minute = seoul.minute.toString().padLeft(2, '0');
  return '${seoul.month}월 ${seoul.day}일 $hour:$minute';
}

/// 송파 지역의 한 시간 예보와 상세 기상 정보입니다.
class HourlyWeather {
  const HourlyWeather({
    required this.targetAt,
    this.weatherCode,
    this.temperature,
    this.precipitation,
    this.windSpeed,
    this.humidity,
    this.snowfall,
  });

  factory HourlyWeather.fromJson(Map<String, dynamic> json) => HourlyWeather(
    targetAt: DateTime.parse(json['target_at'] as String),
    weatherCode: (json['weather_code'] as num?)?.toInt(),
    temperature: (json['temperature'] as num?)?.toDouble(),
    precipitation: (json['precipitation'] as num?)?.toDouble(),
    windSpeed: (json['wind_speed'] as num?)?.toDouble(),
    humidity: (json['humidity'] as num?)?.toDouble(),
    snowfall: (json['snowfall'] as num?)?.toDouble(),
  );

  final DateTime targetAt;
  final int? weatherCode;
  final double? temperature;
  final double? precipitation;
  final double? windSpeed;
  final double? humidity;
  final double? snowfall;

  (String, String) get condition => switch (weatherCode) {
    0 || 1 => ('☀️', '맑음'),
    2 => ('⛅', '부분적으로 흐림'),
    3 => ('☁️', '흐림'),
    45 || 48 => ('🌫️', '안개'),
    51 ||
    53 ||
    55 ||
    56 ||
    57 ||
    61 ||
    63 ||
    65 ||
    66 ||
    67 ||
    80 ||
    81 ||
    82 => ('🌧️', '비'),
    71 || 73 || 75 || 77 || 85 || 86 => ('❄️', '눈'),
    95 || 96 || 97 || 99 => ('⛈️', '뇌우'),
    _ when (snowfall ?? 0) > 0 => ('❄️', '눈'),
    _ when (precipitation ?? 0) > 0 => ('🌧️', '강수'),
    _ => ('❔', '날씨 상태 정보 없음'),
  };
}
