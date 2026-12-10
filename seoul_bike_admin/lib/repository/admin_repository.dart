import 'package:seoul_bike_client/seoul_bike_client.dart';

abstract interface class AdminRepository {
  Future<StationList> fetchStations();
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
  Future<Map<String, dynamic>> fetchCollectionStatus() =>
      _api.fetchCollectionStatus();
}
