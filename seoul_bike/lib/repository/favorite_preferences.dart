import 'package:flutter/services.dart';

class FavoriteSettings {
  const FavoriteSettings({
    this.stationIds = const <int>{},
    this.favoritesOnly = false,
  });

  final Set<int> stationIds;
  final bool favoritesOnly;
}

abstract interface class FavoritePreferences {
  Future<FavoriteSettings> load();
  Future<void> save(FavoriteSettings settings);
}

class AndroidFavoritePreferences implements FavoritePreferences {
  const AndroidFavoritePreferences();

  static const _channel = MethodChannel('seoul_bike/favorites');

  @override
  Future<FavoriteSettings> load() async {
    final data = await _channel.invokeMapMethod<String, dynamic>('load');
    return FavoriteSettings(
      stationIds: ((data?['stationIds'] as List<dynamic>?) ?? const [])
          .cast<int>()
          .toSet(),
      favoritesOnly: data?['favoritesOnly'] == true,
    );
  }

  @override
  Future<void> save(FavoriteSettings settings) async {
    await _channel.invokeMethod<void>('save', {
      'stationIds': settings.stationIds.toList(),
      'favoritesOnly': settings.favoritesOnly,
    });
  }
}
