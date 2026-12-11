import 'dart:convert';
import 'dart:io';

import 'bike_models.dart';

const _apiBaseUrl = String.fromEnvironment(
  'BIKE_API_BASE_URL',
  defaultValue: 'http://10.0.2.2:8000',
);

class BikeApiException implements Exception {
  const BikeApiException(this.message);
  final String message;

  @override
  String toString() => message;
}

class BikeApiClient {
  BikeApiClient({String baseUrl = _apiBaseUrl})
    : _baseUri = Uri.parse(baseUrl.endsWith('/') ? baseUrl : '$baseUrl/'),
      _http = HttpClient()..connectionTimeout = const Duration(seconds: 8);

  final Uri _baseUri;
  final HttpClient _http;

  Future<StationList> fetchStations() async {
    final json = await _get('app/stations');
    return StationList([
      for (final item in json['stations'] as List<dynamic>)
        BikeStation.fromJson(item as Map<String, dynamic>),
    ], isSnapshot: json['source'] == 'snapshot');
  }

  Future<List<HourlyWeather>> fetchWeather() async {
    final json = await _get('app/weather');
    return [
      for (final item in json['hours'] as List<dynamic>)
        HourlyWeather.fromJson(item as Map<String, dynamic>),
    ];
  }

  Future<ForecastSeries> fetchForecast(
    int stationId, {
    int hours = 48,
    int? hour,
  }) async {
    final json = await _get(
      'app/stations/$stationId/predictions',
      query: hour == null ? {'hours': '$hours'} : {'hour': '$hour'},
      timeout: const Duration(seconds: 90),
    );
    if (json['station_id'] != stationId) {
      throw const FormatException('예측 응답의 대여소 번호가 다릅니다.');
    }
    return ForecastSeries.fromJson(json);
  }

  Future<Map<String, dynamic>> fetchHourlyDemand() =>
      _get('admin/hourly-demand');

  Future<Map<String, dynamic>> fetchCollectionStatus() => _get('tasks/status');

  void close() => _http.close(force: true);

  Future<Map<String, dynamic>> _get(
    String path, {
    Map<String, String>? query,
    Duration timeout = const Duration(seconds: 30),
  }) async {
    final uri = _baseUri.resolve(path).replace(queryParameters: query);
    final request = await _http.getUrl(uri).timeout(timeout);
    request.headers.set(HttpHeaders.acceptHeader, 'application/json');
    final response = await request.close().timeout(
      timeout,
      onTimeout: () {
        request.abort();
        throw const BikeApiException('서버 응답 시간이 초과되었습니다.');
      },
    );
    final content = await response
        .transform(utf8.decoder)
        .join()
        .timeout(timeout);
    final parsed = jsonDecode(content);
    if (response.statusCode != HttpStatus.ok) {
      final detail = parsed is Map<String, dynamic> ? parsed['detail'] : null;
      throw BikeApiException(
        detail is String ? detail : '서버 요청 실패 (${response.statusCode})',
      );
    }
    return parsed as Map<String, dynamic>;
  }
}
