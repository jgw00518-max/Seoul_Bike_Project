import 'package:get/get.dart';

import '../model/admin_models.dart';
import '../repository/admin_repository.dart';

/// 운영 탭, 점검 일정, 수집 상태와 재배치 지시를 관리합니다.
class AdminViewModel extends GetxController {
  AdminViewModel(this._repository);
  final AdminRepository _repository;

  final plans = <MaintenancePlan>[];
  final orders = <DispatchOrder>[];
  int tab = 0;
  CollectionStatus status = CollectionStatus.normal;
  int destinationIndex = 1;
  int sourceIndex = 2;

  List<AdminStation> get stations => _repository.stations;
  int get totalStock => stations.fold(0, (sum, station) => sum + station.stock);
  int get atRisk => stations.where((s) => depletionHour(s) != null).length;
  int get pending => orders.where((order) => !order.done).length;
  int? depletionHour(AdminStation station) =>
      _repository.depletionHour(station);

  void openTab(int value) {
    tab = value;
    update();
  }

  void setStatus(CollectionStatus value) {
    status = value;
    update();
  }

  void setSource(int value) {
    sourceIndex = value;
    update();
  }

  void setDestination(int value) {
    destinationIndex = value;
    update();
  }

  void openDispatch(AdminStation station) {
    destinationIndex = stations.indexOf(station);
    openTab(2);
  }

  String? addPlan(DateTime? start, DateTime? end, String note) {
    if (start == null || end == null || !end.isAfter(start)) {
      return '올바른 시작 및 종료 시간을 입력하세요.';
    }
    plans.add(MaintenancePlan(start, end, note.trim()));
    update();
    return null;
  }

  String? dispatch(int? quantity, String worker) {
    final source = stations[sourceIndex];
    final destination = stations[destinationIndex];
    if (source == destination ||
        quantity == null ||
        quantity < 1 ||
        quantity > source.stock - 5 ||
        quantity > destination.capacity - destination.stock ||
        worker.trim().isEmpty) {
      return '대상, 수량, 공급소 안전 재고 5대 및 담당자를 확인하세요.';
    }
    orders.add(DispatchOrder(source, destination, quantity, worker.trim()));
    update();
    return null;
  }

  void complete(DispatchOrder order) {
    order.done = true;
    update();
  }
}
