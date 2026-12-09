import 'package:get/get.dart';

import '../model/bike_models.dart';
import '../repository/bike_repository.dart';

/// 선택, 즐겨찾기, 예측 상태를 관리하고 데이터 요청을 처리합니다.
class BikeViewModel extends GetxController {
  BikeViewModel(this._repository);

  final BikeRepository _repository;
  final favorites = <int>{};
  List<BikeStation> stations = [];
  List<BikeForecast> forecasts = [];
  BikeStation? selected;
  int tab = 0;
  int selectionVersion = 0;
  int hour = 1;
  int range = 24;
  String query = '';
  String? stationError;
  String? forecastError;
  bool loading = false;
  bool showResult = false;
  int _request = 0;

  List<BikeStation> get searchResults {
    final term = query.trim();
    return stations
        .where((station) => '${station.id} ${station.name}'.contains(term))
        .toList(growable: false);
  }

  List<BikeStation> get favoriteStations =>
      stations.where((station) => favorites.contains(station.id)).toList();

  BikeForecast? get result =>
      showResult && forecasts.length >= hour ? forecasts[hour - 1] : null;

  @override
  void onInit() {
    super.onInit();
    loadStations();
  }

  Future<void> loadStations() async {
    stationError = null;
    update();
    try {
      stations = await _repository.fetchStations();
      if (isClosed) return;
      if (stations.isEmpty) {
        stationError = '표시할 대여소가 없습니다.';
      } else {
        selected = stations.first;
      }
    } catch (_) {
      stationError = '대여소를 불러오지 못했습니다.';
    }
    if (!isClosed) update();
  }

  void select(BikeStation station) {
    _request++;
    selected = station;
    selectionVersion++;
    forecasts = [];
    showResult = false;
    loading = false;
    forecastError = null;
    query = '';
    tab = 0;
    update();
  }

  void search(String value) {
    query = value;
    update();
  }

  void toggleFavorite() {
    final id = selected?.id;
    if (id == null) return;
    if (!favorites.add(id)) favorites.remove(id);
    update();
  }

  void setHour(int value) {
    hour = value.clamp(1, 48);
    showResult = false;
    update();
  }

  void setRange(int value) {
    range = value;
    update();
  }

  void openTab(int value) {
    tab = value;
    update();
    if (value == 1 && forecasts.isEmpty && !loading) loadForecasts();
  }

  Future<void> requestPrediction() async {
    showResult = true;
    await loadForecasts();
  }

  Future<void> loadForecasts() async {
    final station = selected;
    if (station == null || loading) return;
    final request = ++_request;
    loading = true;
    forecastError = null;
    update();
    try {
      final data = await _repository.fetchForecasts(station.id);
      if (isClosed || request != _request) return;
      forecasts = data;
    } catch (_) {
      if (isClosed || request != _request) return;
      forecastError = '예측을 불러오지 못했습니다.';
    }
    loading = false;
    update();
  }
}
