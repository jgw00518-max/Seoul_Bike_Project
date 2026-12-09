import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get/get.dart';
import 'package:seoul_bike_admin/main.dart';
import 'package:seoul_bike_admin/model/admin_models.dart';
import 'package:seoul_bike_admin/repository/admin_repository.dart';
import 'package:seoul_bike_admin/vm/admin_view_model.dart';

void main() {
  tearDown(() => Get.reset());

  testWidgets('운영현황에서 점검관리와 재배치로 이동할 수 있다', (tester) async {
    await tester.binding.setSurfaceSize(const Size(420, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(const MyApp());
    await tester.pumpAndSettle();
    expect(find.text('대여소 관제센터'), findsOneWidget);
    await tester.tap(find.text('점검관리'));
    await tester.pumpAndSettle();
    expect(find.text('점검 일정 등록'), findsOneWidget);

    await tester.tap(find.text('연속 12시간 확보 · 정상'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('연속 데이터 부족 · 서비스 제한').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('운영현황'));
    await tester.pumpAndSettle();
    expect(find.textContaining('예측 서비스 제한 중'), findsOneWidget);

    await tester.tap(find.text('재배치'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).last, '담당자 A');
    await tester.ensureVisible(find.text('재배치 지시 등록'));
    await tester.tap(find.text('재배치 지시 등록'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('완료 처리'));
    await tester.tap(find.text('완료 처리'));
    await tester.pumpAndSettle();
    expect(find.text('완료'), findsOneWidget);
    expect(Get.find<AdminViewModel>().pending, 0);
  });

  test('잘못된 일정과 재배치 수량을 거절한다', () {
    final vm = AdminViewModel(DemoAdminRepository());
    final start = DateTime(2026, 12, 10, 12);
    expect(vm.addPlan(start, start, ''), isNotNull);
    expect(vm.addPlan(start, start.add(const Duration(hours: 1)), ''), isNull);
    expect(vm.plans, hasLength(1));
    expect(vm.dispatch(27, '담당자'), isNotNull);
    expect(vm.dispatch(8, ''), isNotNull);
    vm.setStatus(CollectionStatus.fallback);
    expect(vm.dispatch(8, '담당자'), isNull);
    expect(vm.pending, 1);
  });
}
