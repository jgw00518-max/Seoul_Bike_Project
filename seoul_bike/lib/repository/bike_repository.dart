import 'dart:math' as math;

import '../model/bike_models.dart';

/// ViewModel이 대여소와 예측 데이터를 받는 인터페이스입니다.
abstract interface class BikeRepository {
  Future<List<BikeStation>> fetchStations();
  Future<List<BikeForecast>> fetchForecasts(int stationId);
}

/// API 연결 전 화면을 실행하기 위한 예시 데이터입니다.
class DemoBikeRepository implements BikeRepository {
  static const stations = [
    BikeStation(1210, '롯데월드타워', 18, .53, .54),
    BikeStation(1231, '잠실역 6번 출구', 7, .26, .46),
    BikeStation(1297, '석촌호수교차로', 14, .66, .83),
    BikeStation(4457, '아산병원 기숙사 부근', 31, .78, .17),
    BikeStation(4870, '몽촌토성역 3번 출구', 9, .82, .40),
    BikeStation(4897, '잠실주공5단지1', 12, .17, .23),
  ];

  @override
  Future<List<BikeStation>> fetchStations() async => stations;

  @override
  Future<List<BikeForecast>> fetchForecasts(int stationId) async {
    final station = stations.firstWhere((item) => item.id == stationId);
    return List.generate(48, (index) {
      final hour = index + 1;
      final value = station.available + 7 * math.sin(hour / 5) - hour / 8;
      return BikeForecast(hour: hour, available: math.max(0, value.round()));
    });
  }
}
