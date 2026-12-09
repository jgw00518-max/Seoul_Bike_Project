import 'dart:math' as math;

import '../model/admin_models.dart';

/// 운영 화면의 대여소와 고갈 시각을 제공하는 데이터 경계입니다.
abstract interface class AdminRepository {
  List<AdminStation> get stations;
  int? depletionHour(AdminStation station);
}

/// HTML 시안에 정의된 대여소와 모의 곡선을 사용합니다.
class DemoAdminRepository implements AdminRepository {
  @override
  final stations = const [
    AdminStation(1201, '잠실역 6번 출구', 18, 40),
    AdminStation(1203, '잠실주공 5단지', 7, 30),
    AdminStation(1210, '잠실나루역 인근', 31, 45),
    AdminStation(1215, '석촌호수 인근', 14, 35),
  ];

  @override
  int? depletionHour(AdminStation station) {
    final index = stations.indexOf(station);
    for (var h = 1; h <= 48; h++) {
      final stock = index == 1
          ? station.stock - .5 * h + 3 * math.sin(h / 4)
          : station.stock +
                7 * math.sin(h / 5 + index) -
                7 * math.sin(index) +
                3 * math.sin(h / 2.9);
      if (stock.round() <= 3) return h;
    }
    return null;
  }
}
