import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get/get.dart';
import 'package:seoul_bike_admin/main.dart';
import 'package:seoul_bike_admin/model/admin_models.dart';
import 'package:seoul_bike_admin/repository/admin_repository.dart';
import 'package:seoul_bike_admin/vm/admin_view_model.dart';
import 'package:seoul_bike_client/seoul_bike_client.dart';

class TestAdminRepository implements AdminRepository {
  @override
  Future<StationList> fetchStations() async => const StationList([
    BikeStation(
      id: 1210,
      name: '롯데월드타워',
      available: 7,
      capacity: 30,
      latitude: 37.5131,
      longitude: 127.1010,
    ),
    BikeStation(
      id: 1231,
      name: '잠실역 6번출구',
      available: 28,
      capacity: 30,
      latitude: 37.5141,
      longitude: 127.0990,
    ),
  ], isSnapshot: false);

  @override
  Future<List<HourlyDemand>> fetchHourlyDemand() async => const [
    HourlyDemand(
      stationId: 1210,
      weekend: false,
      hour: 14,
      averageRentals: 10,
      averageReturns: 4,
      samples: 5,
    ),
  ];

  @override
  Future<ForecastSeries> fetchForecast(int stationId) async {
    final start = DateTime.utc(2026, 12, 10, 4);
    return ForecastSeries(
      originAt: start,
      asOfAt: start,
      predictions: [
        BikeForecast(
          hour: 1,
          targetAt: start.add(const Duration(hours: 1)),
          available: stationId == 1210 ? 7 : 28,
        ),
      ],
    );
  }

  @override
  Future<Map<String, dynamic>> fetchCollectionStatus() async => {
    'scheduler_running': true,
    'recent_integrated_logs': [
      {
        'results': {
          'weather_air_forecast': {'upserted_rows': 48},
          'bike_hourly_history': {'failed_hours_count': 1},
        },
      },
    ],
    'recent_stock_logs': [
      {'status': 'success'},
    ],
  };
}

void main() {
  setUp(() => Get.testMode = true);
  tearDown(() => Get.reset());

  testWidgets('서버 상태와 고갈 위험을 표시하고 재배치 지시를 등록한다', (tester) async {
    await tester.binding.setSurfaceSize(const Size(420, 950));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(MyApp(repository: TestAdminRepository()));
    await tester.pumpAndSettle();
    expect(find.text('대여소 관제센터'), findsOneWidget);
    expect(find.text('1/2곳'), findsOneWidget);
    final risk = Get.find<AdminViewModel>().depletion(
      Get.find<AdminViewModel>().stations.first,
    );
    expect(risk?.requiredStock, 9);
    expect(risk?.ratioLabel, ' · 재고율 23% / 필요율 30%');

    await tester.tap(find.text('점검관리'));
    await tester.pumpAndSettle();
    expect(find.text('점검 일정 등록'), findsOneWidget);
    expect(find.text('일부 누락'), findsOneWidget);

    await tester.tap(find.text('재배치'));
    await tester.pumpAndSettle();
    final vm = Get.find<AdminViewModel>();
    expect(vm.dispatch(27, '담당자'), isNotNull);
    expect(vm.dispatch(8, ''), isNotNull);
    await tester.enterText(find.byType(TextField).last, '담당자 A');
    await tester.ensureVisible(find.text('재배치 지시 등록'));
    await tester.tap(find.text('재배치 지시 등록'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('완료 처리'));
    await tester.tap(find.text('완료 처리'));
    await tester.pumpAndSettle();
    expect(find.text('완료'), findsOneWidget);
    expect(vm.pending, 0);
  });
}
