import 'dart:async';

import 'package:flutter/services.dart';
import 'package:get/get.dart';
import 'package:seoul_bike_client/seoul_bike_client.dart';

import '../repository/bike_repository.dart';
import '../repository/favorite_preferences.dart';

class BikeViewModel extends GetxController {
  BikeViewModel(this._repository, this._preferences, {this.onDispose});

  final BikeRepository _repository;
  final FavoritePreferences _preferences;
  final void Function()? onDispose;
  final _favorites = <int>{};
  final _pendingRemovals = <int, Timer>{};

  List<BikeStation> stations = [];
  BikeStation? selected;
  ForecastSeries? series;
  BikeForecast? result;
  int tab = 0;
  int selectionVersion = 0;
  int hour = 1;
  int range = 24;
  String query = '';
  String? stationError;
  String? forecastError;
  String? resultError;
  bool loadingStations = false;
  bool loadingForecasts = false;
  bool loadingResult = false;
  bool favoritesOnly = false;
  bool isSnapshot = false;
  int _forecastRequest = 0;
  int _pointRequest = 0;

  bool isFavorite(int stationId) => _favorites.contains(stationId);
  bool isRemovalPending(int stationId) =>
      _pendingRemovals.containsKey(stationId);

  List<BikeStation> get mapStations => favoritesOnly
      ? stations.where((station) => isFavorite(station.id)).toList()
      : stations;

  List<BikeStation> get searchResults {
    final term = query.trim().toLowerCase();
    return mapStations
        .where(
          (station) =>
              '${station.id} ${station.name.toLowerCase()}'.contains(term),
        )
        .toList();
  }

  List<BikeStation> get favoriteStations => stations
      .where(
        (station) => isFavorite(station.id) || isRemovalPending(station.id),
      )
      .toList();

  BikeStation? get mapSelection {
    final station = selected;
    if (station != null && (!favoritesOnly || isFavorite(station.id))) {
      return station;
    }
    return null;
  }

  @override
  void onInit() {
    super.onInit();
    unawaited(_load());
  }

  Future<void> _load() async {
    try {
      final settings = await _preferences.load();
      if (isClosed) return;
      _favorites.addAll(settings.stationIds);
      favoritesOnly = settings.favoritesOnly;
    } on PlatformException {
      // API usage still works when device preferences are unavailable.
    } on MissingPluginException {
      // Widget tests can use an in-memory preferences implementation.
    }
    if (!isClosed) await loadStations();
  }

  Future<void> loadStations() async {
    if (loadingStations || isClosed) return;
    stationError = null;
    loadingStations = true;
    update();
    try {
      final response = await _repository.fetchStations();
      if (isClosed) return;
      stations = response.stations;
      isSnapshot = response.isSnapshot;
      final index = stations.indexWhere(
        (station) => station.id == selected?.id,
      );
      final visible = mapStations;
      final next = index >= 0
          ? stations[index]
          : visible.isNotEmpty
          ? visible.first
          : stations.isEmpty
          ? null
          : stations.first;
      if (next?.id != selected?.id) _clearForecast();
      selected = next;
      if (stations.isEmpty) stationError = '표시할 대여소가 없습니다.';
    } catch (_) {
      if (isClosed) return;
      stationError = '대여소를 불러오지 못했습니다. 서버 연결을 확인하세요.';
    } finally {
      if (!isClosed) {
        loadingStations = false;
        update();
      }
    }
    if (!isClosed && tab == 1 && stationError == null) {
      unawaited(loadForecasts());
    }
  }

  void select(BikeStation station) {
    _clearForecast();
    selected = station;
    selectionVersion++;
    query = '';
    tab = 0;
    update();
  }

  void _clearForecast() {
    _forecastRequest++;
    _clearResult();
    series = null;
    loadingForecasts = false;
    forecastError = null;
  }

  void _clearResult() {
    _pointRequest++;
    loadingResult = false;
    result = null;
    resultError = null;
  }

  void search(String value) {
    query = value;
    update();
  }

  void toggleFavorite(int stationId) {
    if (isRemovalPending(stationId)) {
      restoreFavorite(stationId);
      return;
    }
    if (!_favorites.add(stationId)) _favorites.remove(stationId);
    _favoriteChanged();
  }

  void removeFavoriteWithUndo(int stationId) {
    if (!_favorites.remove(stationId)) return;
    _pendingRemovals[stationId] = Timer(const Duration(seconds: 5), () {
      _pendingRemovals.remove(stationId);
      if (!isClosed) update();
    });
    _favoriteChanged();
  }

  void restoreFavorite(int stationId) {
    final removal = _pendingRemovals.remove(stationId);
    if (removal == null) return;
    removal.cancel();
    _favorites.add(stationId);
    _favoriteChanged();
  }

  void setFavoritesOnly(bool enabled) {
    if (favoritesOnly == enabled) return;
    favoritesOnly = enabled;
    _favoriteChanged();
  }

  void _favoriteChanged() {
    if (tab == 0 && mapSelection == null && mapStations.isNotEmpty) {
      select(mapStations.first);
    } else {
      update();
    }
    unawaited(_savePreferences());
  }

  Future<void> _savePreferences() async {
    try {
      await _preferences.save(
        FavoriteSettings(
          stationIds: Set.of(_favorites),
          favoritesOnly: favoritesOnly,
        ),
      );
    } on PlatformException {
      // The current session keeps its selection.
    } on MissingPluginException {
      // The current session keeps its selection.
    }
  }

  void setHour(int value) {
    final next = value.clamp(1, 48);
    if (hour == next) return;
    hour = next;
    _clearResult();
    update();
  }

  void setRange(int value) {
    if (range == value) return;
    range = value;
    update();
    final points = series?.predictions;
    if (loadingForecasts ||
        points == null ||
        points.isEmpty ||
        points.last.hour < value) {
      unawaited(loadForecasts());
    }
  }

  void openTab(int value) {
    tab = value;
    update();
    if (value == 1 && series == null && !loadingForecasts) {
      unawaited(loadForecasts());
    }
  }

  Future<void> requestPrediction() async {
    final station = selected;
    if (station == null || loadingResult) return;
    final request = ++_pointRequest;
    final requestedHour = hour;
    result = null;
    resultError = null;
    loadingResult = true;
    update();
    try {
      final data = await _repository.fetchForecast(
        station.id,
        hour: requestedHour,
      );
      if (isClosed || request != _pointRequest) return;
      final index = data.predictions.indexWhere(
        (point) => point.hour == requestedHour,
      );
      if (index >= 0) {
        result = data.predictions[index];
      } else {
        resultError = '선택한 시간의 예측이 없습니다.';
      }
    } catch (error) {
      if (isClosed || request != _pointRequest) return;
      resultError = _forecastMessage(error);
    } finally {
      if (!isClosed && request == _pointRequest) {
        loadingResult = false;
        update();
      }
    }
  }

  Future<void> loadForecasts() async {
    final station = selected;
    if (station == null) return;
    final request = ++_forecastRequest;
    final requestedRange = range;
    forecastError = null;
    loadingForecasts = true;
    update();
    try {
      final data = await _repository.fetchForecast(
        station.id,
        hours: requestedRange,
      );
      if (isClosed || request != _forecastRequest) return;
      series = data;
      if (data.predictions.isEmpty) forecastError = '표시할 예측이 없습니다.';
    } catch (error) {
      if (isClosed || request != _forecastRequest) return;
      forecastError = _forecastMessage(error);
    } finally {
      if (!isClosed && request == _forecastRequest) {
        loadingForecasts = false;
        update();
      }
    }
  }

  String _forecastMessage(Object error) => error is BikeApiException
      ? error.message
      : '예측을 불러오지 못했습니다. 서버 연결을 확인하세요.';

  @override
  void onClose() {
    for (final timer in _pendingRemovals.values) {
      timer.cancel();
    }
    onDispose?.call();
    super.onClose();
  }
}
