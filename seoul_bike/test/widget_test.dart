import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get/get.dart';
import 'package:seoul_bike/main.dart';
import 'package:seoul_bike/repository/bike_repository.dart';
import 'package:seoul_bike/repository/favorite_preferences.dart';
import 'package:seoul_bike_client/seoul_bike_client.dart';

class TestRepository implements BikeRepository {
  final requests = <(int, int?, int)>[];

  @override
  Future<StationList> fetchStations() async => const StationList([
    BikeStation(
      id: 1210,
      name: '롯데월드타워',
      available: 18,
      capacity: 30,
      latitude: 37.5131,
      longitude: 127.1010,
    ),
    BikeStation(
      id: 1231,
      name: '잠실역 6번출구',
      available: 7,
      capacity: 13,
      latitude: 37.5141,
      longitude: 127.0990,
    ),
  ], isSnapshot: false);

  @override
  Future<ForecastSeries> fetchForecast(
    int stationId, {
    int hours = 48,
    int? hour,
  }) async {
    requests.add((stationId, hour, hours));
    final start = DateTime.utc(2026, 12, 10, 4);
    return ForecastSeries(
      originAt: start,
      asOfAt: start,
      predictions: [
        for (final step
            in hour == null ? List.generate(hours, (i) => i + 1) : [hour])
          BikeForecast(
            hour: step,
            targetAt: start.add(Duration(hours: step)),
            available: 12,
            interval: const ForecastInterval(
              8,
              17,
              'model_interval',
              coverage: .95,
            ),
          ),
      ],
    );
  }
}

class MemoryPreferences implements FavoritePreferences {
  FavoriteSettings value = const FavoriteSettings();

  @override
  Future<FavoriteSettings> load() async => value;

  @override
  Future<void> save(FavoriteSettings settings) async {
    value = settings;
  }
}

void main() {
  setUp(() => Get.testMode = true);
  tearDown(() => Get.reset());

  testWidgets('선택한 대여소의 시간별 예측과 구간을 표시한다', (tester) async {
    final repository = TestRepository();
    await tester.binding.setSurfaceSize(const Size(420, 1120));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(
      MyApp(repository: repository, preferences: MemoryPreferences()),
    );
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField), '1231');
    await tester.pumpAndSettle();
    await tester.tap(find.text('선택'));
    await tester.pumpAndSettle();
    expect(find.text('1231번 대여소'), findsOneWidget);

    await tester.ensureVisible(find.text('보유량 예측하기'));
    await tester.tap(find.text('보유량 예측하기'));
    await tester.pumpAndSettle();
    expect(find.text('1시간 후 예측'), findsOneWidget);
    expect(repository.requests.single, (1231, 1, 48));

    await tester.tap(find.text('예측표'));
    await tester.pumpAndSettle();
    expect(find.text('잠실역 6번출구 예측표'), findsOneWidget);
    expect(find.text('모델 예측구간 · 명목 95%'), findsOneWidget);
    expect(find.text('8~17대'), findsWidgets);

    await tester.tap(find.text('48시간'));
    await tester.pumpAndSettle();
    expect(repository.requests.last, (1231, null, 48));
    expect(find.text('48시간 후'), findsWidgets);
  });

  testWidgets('지도 필터를 적용하고 즐겨찾기 해제를 5초 동안 복구한다', (tester) async {
    final preferences = MemoryPreferences();
    await tester.binding.setSurfaceSize(const Size(420, 950));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(
      MyApp(repository: TestRepository(), preferences: preferences),
    );
    await tester.pumpAndSettle();
    final marker = find.byKey(const ValueKey('marker-1210'));
    final initialColor = tester
        .widget<FilledButton>(marker)
        .style
        ?.backgroundColor
        ?.resolve({});

    await tester.tap(find.byTooltip('즐겨찾기 추가'));
    await tester.pumpAndSettle();
    final favoriteColor = tester
        .widget<FilledButton>(marker)
        .style
        ?.backgroundColor
        ?.resolve({});
    expect(favoriteColor, isNot(initialColor));

    await tester.tap(find.text('즐겨찾기만 보기'));
    await tester.pumpAndSettle();
    expect(marker, findsOneWidget);
    expect(find.byKey(const ValueKey('marker-1231')), findsNothing);
    expect(preferences.value.favoritesOnly, isTrue);

    await tester.tap(find.text('즐겨찾기'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('즐겨찾기 해제'));
    await tester.pump();
    expect(find.text('해제됨 · 5초 안에 눌러 복구'), findsOneWidget);
    expect(preferences.value.stationIds, isEmpty);
    final tile = find.byKey(const ValueKey('favorite-1210'));
    final card = find.ancestor(of: tile, matching: find.byType(Material)).first;
    expect(tester.widget<Material>(card).color, isNot(Colors.transparent));

    await tester.pump(const Duration(seconds: 4));
    await tester.tap(tile);
    await tester.pump();
    expect(find.byTooltip('즐겨찾기 해제'), findsOneWidget);
    expect(preferences.value.stationIds, {1210});

    await tester.tap(find.byTooltip('즐겨찾기 해제'));
    await tester.pump();
    await tester.pump(const Duration(seconds: 4, milliseconds: 999));
    expect(tile, findsOneWidget);
    await tester.pump(const Duration(milliseconds: 1));
    expect(tile, findsNothing);
    expect(preferences.value.stationIds, isEmpty);

    await tester.tap(find.text('지도'));
    await tester.pumpAndSettle();
    expect(find.text('지도에 표시할 즐겨찾기 대여소가 없습니다.'), findsOneWidget);
  });
}
