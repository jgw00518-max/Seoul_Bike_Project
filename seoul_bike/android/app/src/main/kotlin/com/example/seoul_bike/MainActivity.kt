package com.example.seoul_bike

import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        val preferences = getSharedPreferences("bike_favorites", MODE_PRIVATE)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "seoul_bike/favorites")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "load" -> result.success(mapOf(
                        "stationIds" to preferences.getStringSet("station_ids", emptySet())
                            .orEmpty().mapNotNull { it.toIntOrNull() },
                        "favoritesOnly" to preferences.getBoolean("favorites_only", false)
                    ))
                    "save" -> {
                        val ids = call.argument<List<Int>>("stationIds").orEmpty()
                        preferences.edit()
                            .putStringSet("station_ids", ids.map { it.toString() }.toSet())
                            .putBoolean("favorites_only", call.argument<Boolean>("favoritesOnly") == true)
                            .apply()
                        result.success(null)
                    }
                    else -> result.notImplemented()
                }
            }
    }
}
