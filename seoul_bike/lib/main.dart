import 'package:flutter/material.dart';
import 'package:get/get.dart';
import 'package:seoul_bike_client/seoul_bike_client.dart';

import 'repository/bike_repository.dart';
import 'repository/favorite_preferences.dart';
import 'view/bike_home_view.dart';
import 'vm/bike_view_model.dart';

void main() => runApp(const MyApp());

class MyApp extends StatelessWidget {
  const MyApp({
    super.key,
    this.repository,
    this.now,
    this.preferences = const AndroidFavoritePreferences(),
  });

  final BikeRepository? repository;
  final DateTime Function()? now;
  final FavoritePreferences preferences;

  @override
  Widget build(BuildContext context) {
    return GetMaterialApp(
      title: '따릉이 예측',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xff087c58)),
        scaffoldBackgroundColor: const Color(0xfff5f8f5),
        useMaterial3: true,
      ),
      initialBinding: BindingsBuilder(() {
        Get.lazyPut(() {
          final api = repository == null ? BikeApiClient() : null;
          return BikeViewModel(
            repository ?? ApiBikeRepository(api!),
            preferences,
            onDispose: api?.close,
            now: now,
          );
        });
      }),
      home: const BikeHomeView(),
    );
  }
}
