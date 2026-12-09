import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get/get.dart';
import 'package:seoul_bike/main.dart';

void main() {
  tearDown(() => Get.reset());

  testWidgets('대여소 검색, 즐겨찾기, 예측표를 사용할 수 있다', (tester) async {
    await tester.pumpWidget(const MyApp());
    await tester.pumpAndSettle();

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
    await tester.scrollUntilVisible(find.text('보유량 예측하기'), 250);
    await tester.tap(find.text('보유량 예측하기'));
    await tester.pumpAndSettle();
    expect(find.text('1시간 후 예시 예측'), findsOneWidget);

    await tester.tap(find.text('예측표'));
    await tester.pumpAndSettle();
    expect(find.text('잠실역 6번 출구 예측표'), findsOneWidget);
    await tester.tap(find.text('48시간'));
    await tester.pumpAndSettle();
    expect(find.text('48시간 후'), findsWidgets);
  });
}
