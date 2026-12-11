import 'package:seoul_bike_client/seoul_bike_client.dart';

import '../model/admin_models.dart';

abstract interface class AdminRepository {
  Future<StationList> fetchStations();
  Future<List<HourlyDemand>> fetchHourlyDemand();
  Future<ForecastSeries> fetchForecast(int stationId);
  Future<Map<String, dynamic>> fetchCollectionStatus();
}

class ApiAdminRepository implements AdminRepository {
  ApiAdminRepository(this._api);

  final BikeApiClient _api;

  @override
  Future<StationList> fetchStations() => _api.fetchStations();

  @override
  Future<ForecastSeries> fetchForecast(int stationId) =>
      _api.fetchForecast(stationId);

  @override
  Future<List<HourlyDemand>> fetchHourlyDemand() async {
    final data = await _api.fetchHourlyDemand();
    return [
      for (final row in data['profiles'] as List<dynamic>)
        HourlyDemand.fromJson(row as Map<String, dynamic>),
    ];
  }

  @override
  Future<Map<String, dynamic>> fetchCollectionStatus() =>
      _api.fetchCollectionStatus();
}
