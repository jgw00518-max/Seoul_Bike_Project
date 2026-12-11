import 'package:seoul_bike_client/seoul_bike_client.dart';

class MaintenancePlan {
  const MaintenancePlan(this.start, this.end, this.note);
  final DateTime start;
  final DateTime end;
  final String note;
}

class DispatchOrder {
  DispatchOrder(this.source, this.destination, this.quantity, this.worker);
  final BikeStation source;
  final BikeStation destination;
  final int quantity;
  final String worker;
  bool done = false;
}

/// 같은 요일 유형과 시각의 실제 대여·반납 평균입니다.
class HourlyDemand {
  const HourlyDemand({
    required this.stationId,
    required this.weekend,
    required this.hour,
    required this.averageRentals,
    required this.averageReturns,
    required this.samples,
  });

  factory HourlyDemand.fromJson(Map<String, dynamic> json) => HourlyDemand(
    stationId: (json['station_id'] as num).toInt(),
    weekend: json['weekend'] as bool,
    hour: (json['hour'] as num).toInt(),
    averageRentals: (json['average_rentals'] as num).toDouble(),
    averageReturns: (json['average_returns'] as num).toDouble(),
    samples: (json['samples'] as num).toInt(),
  );

  final int stationId;
  final bool weekend;
  final int hour;
  final double averageRentals;
  final double averageReturns;
  final int samples;
}

/// 재고와 다음 한 시간에 필요한 대수를 같은 거치대수 기준으로 비교합니다.
class StockRisk {
  const StockRisk({
    required this.at,
    required this.stock,
    required this.capacity,
    required this.requiredStock,
    required this.usesDemand,
    this.isCurrent = false,
  });

  final DateTime at;
  final double stock;
  final int capacity;
  final int requiredStock;
  final bool usesDemand;
  final bool isCurrent;

  bool get isRisk => stock <= requiredStock;

  String get ratioLabel => capacity <= 0
      ? ''
      : ' · 재고율 ${(100 * stock / capacity).toStringAsFixed(0)}% / 필요율 ${(100 * requiredStock / capacity).toStringAsFixed(0)}%';
}
