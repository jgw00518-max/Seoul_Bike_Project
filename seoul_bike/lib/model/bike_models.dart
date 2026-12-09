/// 지도 내 위치와 현재 대여가능대수를 포함한 대여소 정보입니다.
class BikeStation {
  const BikeStation(this.id, this.name, this.available, this.x, this.y);

  final int id;
  final String name;
  final int available;
  final double x;
  final double y;
}

/// 한 시간 간격의 예시 또는 서버 예측 결과입니다.
class BikeForecast {
  const BikeForecast({required this.hour, required this.available});

  final int hour;
  final int available;
}
