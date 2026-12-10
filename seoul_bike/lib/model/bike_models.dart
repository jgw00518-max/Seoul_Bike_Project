/// WGS84 위도·경도와 현재 대여가능대수를 포함한 대여소 정보입니다.
class BikeStation {
  const BikeStation(
    this.id,
    this.name,
    this.available, {
    required this.latitude,
    required this.longitude,
  });

  final int id;
  final String name;
  final int available;
  final double latitude;
  final double longitude;
}

/// 한 시간 간격의 예시 또는 서버 예측 결과입니다.
class BikeForecast {
  const BikeForecast({required this.hour, required this.available});

  final int hour;
  final int available;
}
