import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get/get.dart';
import 'package:seoul_bike/main.dart';
import 'package:seoul_bike/model/bike_models.dart';
import 'package:seoul_bike/repository/bike_repository.dart';
import 'package:seoul_bike/vm/bike_view_model.dart';

// The map is exercised without HTTP or the platform cache during widget tests.
class TestTileProvider extends TileProvider {
  final image = MemoryImage(
    base64Decode(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
    ),
  );

  @override
  ImageProvider getImage(TileCoordinates coordinates, TileLayer options) =>
      image;
}

class PendingBikeRepository extends DemoBikeRepository {
  final pending = Completer<List<BikeForecast>>();

  @override
  Future<List<BikeForecast>> fetchForecasts(int stationId) => pending.future;
}

Future<void> openPhone(
  WidgetTester tester, {
  Size size = const Size(390, 844),
  BikeRepository? repository,
}) async {
  WidgetController.hitTestWarningShouldBeFatal = true;
  addTearDown(() => WidgetController.hitTestWarningShouldBeFatal = false);
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  if (repository != null) Get.put<BikeRepository>(repository);
  await tester.pumpWidget(MyApp(mapTileProvider: TestTileProvider()));
  await tester.pumpAndSettle();
}

void main() {
  tearDown(() => Get.reset());

  testWidgets('대여소 검색, 즐겨찾기, 예측표를 사용할 수 있다', (tester) async {
    await openPhone(tester);

    await tester.enterText(find.byType(TextField), '1231');
    await tester.pumpAndSettle();
    await tester.tap(find.text('선택'));
    await tester.pumpAndSettle();
    expect(find.text('1231번 대여소'), findsOneWidget);

    await tester.ensureVisible(find.byTooltip('즐겨찾기 추가'));
    await tester.tap(find.byTooltip('즐겨찾기 추가'));
    await tester.tap(find.text('즐겨찾기'));
    await tester.pumpAndSettle();
    expect(find.text('잠실역 6번 출구'), findsOneWidget);

    await tester.tap(find.text('지도'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byTooltip('예측 새로고침'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('예측 새로고침'));
    await tester.pumpAndSettle();
    expect(
      tester.widget<Text>(find.byKey(const ValueKey('forecast-count'))).data,
      '8대',
    );

    await tester.tap(find.text('예측표'));
    await tester.pumpAndSettle();
    expect(find.text('잠실역 6번 출구 예측표').hitTestable(), findsOneWidget);
    for (final label in ['12시간', '24시간', '48시간']) {
      expect(find.text(label), findsNothing);
    }
    expect(find.text('48시간 후'), findsWidgets);
    expect(find.byType(LinearProgressIndicator), findsNWidgets(48));
    final lastHour = find.textContaining(RegExp(r'^48시간 후 \('));
    await tester.ensureVisible(lastHour);
    await tester.pumpAndSettle();
    expect(lastHour.hitTestable(), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('지도 화면에서 검색창과 예측 버튼이 함께 보인다', (tester) async {
    await openPhone(tester);
    expect(find.byType(AppBar), findsNothing);
    expect(find.text('1297번 대여소'), findsOneWidget);
    expect(find.text('석촌호수교차로'), findsOneWidget);
    final refresh = find.byTooltip('예측 새로고침');
    expect(refresh.hitTestable(), findsOneWidget);
    expect(tester.getSize(refresh), tester.getSize(find.byTooltip('즐겨찾기 추가')));
    expect(
      tester.getTopLeft(refresh).dx,
      greaterThan(
        tester.getTopRight(find.byKey(const ValueKey('selected-hour'))).dx,
      ),
    );
    expect(find.byType(FilledButton), findsNothing);
    expect(find.text('시간별 예측표 조회').hitTestable(), findsOneWidget);
    expect(find.byType(FlutterMap), findsOneWidget);
    expect(find.text('© OpenStreetMap contributors'), findsOneWidget);
    for (final tab in ['지도', '예측표', '즐겨찾기']) {
      expect(find.text(tab).hitTestable(), findsOneWidget);
    }
    expect(tester.takeException(), isNull);
  });

  testWidgets('시간 버튼 없이 슬라이더와 증감 버튼으로 예상 대수가 즉시 바뀐다', (tester) async {
    await openPhone(tester);
    final count = find.byKey(const ValueKey('forecast-count'));
    final hour = find.byKey(const ValueKey('selected-hour'));
    final forecasts = await DemoBikeRepository().fetchForecasts(1297);

    expect(find.text('3시간 후'), findsNothing);
    expect(find.text('12시간 후'), findsNothing);
    expect(find.text('24시간 후'), findsNothing);
    expect(find.text('48시간 후'), findsNothing);
    expect(tester.widget<Text>(count).data, '${forecasts[0].available}대');
    expect(find.text('현재 14대 · 예시 예측'), findsOneWidget);
    expect(
      tester
          .widget<IconButton>(
            find.byWidgetPredicate(
              (widget) => widget is IconButton && widget.tooltip == '1시간 줄이기',
            ),
          )
          .onPressed,
      isNull,
    );

    await tester.tap(find.byTooltip('1시간 늘리기'));
    await tester.pumpAndSettle();
    expect(tester.widget<Text>(hour).data, '02시간 후');
    expect(find.text('2시간 후 예상 잔여 대수'), findsOneWidget);
    expect(tester.widget<Text>(count).data, '${forecasts[1].available}대');

    await tester.drag(find.byType(Slider), const Offset(600, 0));
    await tester.pumpAndSettle();
    expect(tester.widget<Text>(hour).data, '48시간 후');
    expect(tester.widget<Text>(count).data, '${forecasts[47].available}대');
    expect(
      tester
          .widget<IconButton>(
            find.byWidgetPredicate(
              (widget) => widget is IconButton && widget.tooltip == '1시간 늘리기',
            ),
          )
          .onPressed,
      isNull,
    );

    await tester.tap(find.byTooltip('1시간 줄이기'));
    await tester.pumpAndSettle();
    expect(tester.widget<Text>(hour).data, '47시간 후');
    expect(tester.widget<Text>(count).data, '${forecasts[46].available}대');
    expect(tester.takeException(), isNull);
  });

  testWidgets('예측 대기와 누락은 빈 값으로, 0대 예측은 0대로 표시한다', (tester) async {
    final repository = PendingBikeRepository();
    await openPhone(tester, repository: repository);
    final count = find.byKey(const ValueKey('forecast-count'));
    expect(tester.widget<Text>(count).data, '—');
    expect(find.text('현재 14대 · 예시 예측'), findsOneWidget);

    await tester.tap(find.byTooltip('1시간 늘리기'));
    await tester.pumpAndSettle();
    repository.pending.complete([
      const BikeForecast(hour: 2, available: 0),
      const BikeForecast(hour: 1, available: 9),
    ]);
    await tester.pumpAndSettle();
    expect(tester.widget<Text>(count).data, '0대');

    await tester.tap(find.byTooltip('1시간 줄이기'));
    await tester.pumpAndSettle();
    expect(tester.widget<Text>(count).data, '9대');

    Get.find<BikeViewModel>().setHour(3);
    await tester.pumpAndSettle();
    expect(tester.widget<Text>(count).data, '—');
    expect(tester.takeException(), isNull);
  });

  testWidgets('대여소 마커가 실제 좌표에 고정되어 지도 이동을 따라간다', (tester) async {
    await openPhone(tester);
    final layer = tester.widget<MarkerLayer>(find.byType(MarkerLayer));
    final station = DemoBikeRepository.stations.first;
    expect(layer.markers.last.point.latitude, station.latitude);
    expect(layer.markers.last.point.longitude, station.longitude);

    final marker = find.byTooltip(station.name);
    final before = tester.getCenter(marker);
    await tester.dragFrom(const Offset(150, 190), const Offset(45, 0));
    await tester.pumpAndSettle();
    final after = tester.getCenter(marker);
    expect(after.dx, greaterThan(before.dx + 20));
    await tester.tap(find.byTooltip('대여소 전체 보기'));
    await tester.pumpAndSettle();
    expect(tester.getCenter(marker).dx, closeTo(before.dx, 1));
    expect(tester.takeException(), isNull);
  });

  testWidgets('안내 문구는 예상 잔여 대수가 10대 미만일 때 오른쪽에 표시된다', (tester) async {
    final repository = PendingBikeRepository();
    await openPhone(tester, repository: repository);
    final notice = find.byKey(const ValueKey('low-stock-notice'));
    expect(notice, findsNothing);
    repository.pending.complete([
      const BikeForecast(hour: 1, available: 10),
      const BikeForecast(hour: 2, available: 9),
      const BikeForecast(hour: 3, available: 0),
      const BikeForecast(hour: 4, available: 11),
    ]);
    await tester.pumpAndSettle();
    expect(notice, findsNothing);

    await tester.tap(find.byTooltip('1시간 늘리기'));
    await tester.pumpAndSettle();
    expect(notice.hitTestable(), findsOneWidget);
    expect(find.text('예측값은 실제 대여 가능 대수와 다를 수 있습니다.'), findsOneWidget);
    expect(
      tester.getTopLeft(notice).dx,
      greaterThan(
        tester.getTopRight(find.byKey(const ValueKey('forecast-count'))).dx,
      ),
    );

    await tester.tap(find.byTooltip('1시간 늘리기'));
    await tester.pumpAndSettle();
    expect(notice, findsOneWidget);
    await tester.tap(find.byTooltip('1시간 늘리기'));
    await tester.pumpAndSettle();
    expect(notice, findsNothing);
    Get.find<BikeViewModel>().setHour(5);
    await tester.pumpAndSettle();
    expect(notice, findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('작은 화면과 키보드에서도 검색하고 예측할 수 있다', (tester) async {
    await openPhone(tester, size: const Size(320, 568));
    await tester.enterText(find.byType(TextField), '1231');
    tester.view.viewInsets = const FakeViewPadding(bottom: 240);
    addTearDown(tester.view.resetViewInsets);
    await tester.pumpAndSettle();
    expect(find.text('선택').hitTestable(), findsOneWidget);
    expect(tester.takeException(), isNull);
    tester.view.resetViewInsets();
    await tester.tap(find.text('선택'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byTooltip('예측 새로고침'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('예측 새로고침'));
    await tester.pumpAndSettle();
    expect(
      tester.widget<Text>(find.byKey(const ValueKey('forecast-count'))).data,
      '8대',
    );
    expect(find.byKey(const ValueKey('low-stock-notice')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
