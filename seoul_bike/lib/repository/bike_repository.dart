import 'package:seoul_bike_client/seoul_bike_client.dart';

abstract interface class BikeRepository {
  Future<StationList> fetchStations();
  Future<ForecastSeries> fetchForecast(
    int stationId, {
    int hours = 48,
    int? hour,
  });
}

class ApiBikeRepository implements BikeRepository {
  ApiBikeRepository(this._api);

  final BikeApiClient _api;

  @override
  Future<StationList> fetchStations() => _api.fetchStations();

  @override
  Future<ForecastSeries> fetchForecast(
    int stationId, {
    int hours = 48,
    int? hour,
  }) => _api.fetchForecast(stationId, hours: hours, hour: hour);
}
