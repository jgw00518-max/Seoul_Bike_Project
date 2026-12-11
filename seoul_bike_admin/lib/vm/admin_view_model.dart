import 'dart:async';
import 'dart:math' as math;

import 'package:get/get.dart';
import 'package:seoul_bike_client/seoul_bike_client.dart';

import '../model/admin_models.dart';
import '../repository/admin_repository.dart';

class AdminViewModel extends GetxController {
  AdminViewModel(this._repository, {this.onDispose});

  final AdminRepository _repository;
  final void Function()? onDispose;
  final plans = <MaintenancePlan>[];
  final orders = <DispatchOrder>[];
  final _forecasts = <int, ForecastSeries>{};
  final _demand = <(int, bool, int), HourlyDemand>{};

  List<BikeStation> stations = [];
  Map<String, dynamic>? collection;
  String? stationError;
  bool loadingStations = false;
  bool loadingCollection = false;
  bool loadingRisk = false;
  bool isSnapshot = false;
  int tab = 0;
  int? destinationId;
  int? sourceId;

  int get totalStock =>
      stations.fold(0, (sum, station) => sum + (station.available ?? 0));
  int get reportedCount =>
      stations.where((station) => station.available != null).length;
  int get atRisk =>
      stations.where((station) => depletion(station) != null).length;
  int get riskForecasts =>
      stations.where((station) => hasForecast(station.id)).length;
  int get pending => orders.where((order) => !order.done).length;
  bool hasForecast(int stationId) {
    final series = _forecasts[stationId];
    return series != null &&
        series.predictions.any(
          (point) => point.targetAt.isAfter(series.asOfAt),
        );
  }

  StockRisk _assess(
    BikeStation station,
    DateTime at,
    double stock, {
    bool isCurrent = false,
  }) {
    final local = at.toUtc().add(const Duration(hours: 9));
    final profile =
        _demand[(station.id, local.weekday >= DateTime.saturday, local.hour)];
    final hasDemand =
        station.capacity > 0 && profile != null && profile.samples >= 2;
    const reserve = 3;
    return StockRisk(
      at: at,
      stock: stock,
      capacity: station.capacity,
      requiredStock: hasDemand
          ? math
                    .max(0, profile.averageRentals - profile.averageReturns)
                    .ceil() +
                reserve
          : reserve,
      usesDemand: hasDemand,
      isCurrent: isCurrent,
    );
  }

  /// 최신 실측과 이후 예측에서 필요한 재고 이하가 처음 되는 시각을 찾습니다.
  StockRisk? depletion(BikeStation station) {
    final series = _forecasts[station.id];
    if (series == null || !hasForecast(station.id)) return null;
    final asOf = series.asOfAt;
    final observed = station.observedAt;
    final stock = station.available;
    if (observed != null &&
        stock != null &&
        !observed.isAfter(asOf) &&
        asOf.difference(observed) < const Duration(hours: 1)) {
      final current = _assess(station, asOf, stock.toDouble(), isCurrent: true);
      if (current.usesDemand && current.isRisk) return current;
    }
    for (final forecast in series.predictions) {
      if (!forecast.targetAt.isAfter(asOf)) continue;
      final risk = _assess(station, forecast.targetAt, forecast.available);
      if (risk.isRisk) return risk;
    }
    return null;
  }

  @override
  void onInit() {
    super.onInit();
    unawaited(refreshDashboard());
  }

  Future<void> refreshDashboard() async {
    await Future.wait<void>([loadStations(), loadCollection()]);
  }

  Future<void> loadStations() async {
    if (loadingStations || loadingRisk || isClosed) return;
    loadingStations = true;
    stationError = null;
    update();
    try {
      final data = await _repository.fetchStations();
      if (isClosed) return;
      isSnapshot = data.isSnapshot;
      stations = data.stations;
      final ids = stations.map((station) => station.id).toList();
      if (!ids.contains(destinationId)) {
        destinationId = ids.isEmpty ? null : ids.first;
      }
      if (!ids.contains(sourceId)) {
        final candidates = ids.where((id) => id != destinationId);
        sourceId = candidates.isEmpty ? null : candidates.first;
      }
      if (stations.isEmpty) stationError = '표시할 대여소가 없습니다.';
    } catch (_) {
      if (!isClosed) stationError = '대여소를 불러오지 못했습니다. 서버 연결을 확인하세요.';
    } finally {
      if (!isClosed) {
        loadingStations = false;
        update();
      }
    }
    if (!isClosed && stationError == null) await _loadForecasts();
  }

  Future<void> _loadForecasts() async {
    loadingRisk = true;
    _forecasts.clear();
    _demand.clear();
    update();
    try {
      final profiles = await _repository.fetchHourlyDemand();
      if (isClosed) return;
      for (final profile in profiles) {
        _demand[(profile.stationId, profile.weekend, profile.hour)] = profile;
      }
    } catch (_) {
      // 예측 조회를 계속하고 대여·반납 이력이 없으면 기본 기준을 적용합니다.
    }
    if (isClosed) return;
    // Limit concurrent model requests while updating each result as it arrives.
    final pendingStations = stations.iterator;
    Future<void> loadNext() async {
      while (!isClosed && pendingStations.moveNext()) {
        final stationId = pendingStations.current.id;
        try {
          final series = await _repository.fetchForecast(stationId);
          if (isClosed) return;
          _forecasts[stationId] = series;
        } catch (_) {
          // The station stays marked as having no available forecast.
        }
        if (!isClosed) update();
      }
    }

    await Future.wait<void>([loadNext(), loadNext()]);
    if (!isClosed) {
      loadingRisk = false;
      update();
    }
  }

  Future<void> loadCollection() async {
    if (loadingCollection || isClosed) return;
    loadingCollection = true;
    update();
    try {
      final data = await _repository.fetchCollectionStatus();
      if (!isClosed) collection = data;
    } catch (_) {
      if (!isClosed) collection = null;
    } finally {
      if (!isClosed) {
        loadingCollection = false;
        update();
      }
    }
  }

  String get schedulerLabel {
    if (loadingCollection) return '조회 중';
    if (isSnapshot) return '기록 재생';
    final data = collection;
    if (data == null) return '조회 불가';
    return data['scheduler_running'] == true ? '실행 중' : '중지';
  }

  String collectionLabel(String job, [String? component]) {
    final data = collection;
    if (loadingCollection) return '조회 중';
    if (data == null) return '조회 불가';
    if (data['scheduler_running'] != true) return '수집 중지';

    final jobs = data['jobs'] as Map<String, dynamic>?;
    final info = jobs?[job] as Map<String, dynamic>?;
    if (((info?['active_count'] as num?) ?? 0) > 0) return '수집 중';
    final logs =
        data[job == 'integrated'
                ? 'recent_integrated_logs'
                : 'recent_stock_logs']
            as List<dynamic>? ??
        const [];
    for (final entry in logs.whereType<Map<String, dynamic>>()) {
      if (job == 'stock' && entry['task_type'] == 'recovery') continue;
      if (component == null) {
        return switch (entry['status']) {
          'success' || 'skipped' => '정상',
          'error' => '오류',
          'partial' || 'no_data' => '일부 누락',
          _ => '확인 필요',
        };
      }
      final results = entry['results'] as Map<String, dynamic>?;
      final outcome = results?[component] as Map<String, dynamic>?;
      if (outcome == null) continue;
      if (outcome.containsKey('error')) return '오류';
      return ((outcome['failed_hours_count'] as num?) ?? 0) > 0
          ? '일부 누락'
          : '정상';
    }
    return '수집 대기';
  }

  void openTab(int value) {
    tab = value;
    update();
  }

  void setSource(int value) {
    sourceId = value;
    update();
  }

  void setDestination(int value) {
    destinationId = value;
    update();
  }

  void openDispatch(BikeStation station) {
    destinationId = station.id;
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
    final sourceIndex = stations.indexWhere(
      (station) => station.id == sourceId,
    );
    final destinationIndex = stations.indexWhere(
      (station) => station.id == destinationId,
    );
    if (sourceIndex < 0 || destinationIndex < 0) return '공급 및 보충 대여소를 선택하세요.';
    final source = stations[sourceIndex];
    final destination = stations[destinationIndex];
    final sourceStock = source.available;
    final destinationStock = destination.available;
    if (sourceStock == null || destinationStock == null) {
      return '두 대여소의 재고 정보가 필요합니다.';
    }
    if (source.id == destination.id ||
        quantity == null ||
        quantity < 1 ||
        quantity > sourceStock - 5 ||
        quantity > destination.capacity - destinationStock ||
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

  @override
  void onClose() {
    onDispose?.call();
    super.onClose();
  }
}
