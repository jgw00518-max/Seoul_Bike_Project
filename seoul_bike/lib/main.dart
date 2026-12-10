import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:get/get.dart';

import 'repository/bike_repository.dart';
import 'view/bike_home_view.dart';
import 'vm/bike_view_model.dart';

void main() => runApp(const MyApp());

class MyApp extends StatelessWidget {
  const MyApp({super.key, this.mapTileProvider});

  final TileProvider? mapTileProvider;

  @override
  Widget build(BuildContext context) {
    return GetMaterialApp(
      title: '따릉이 예측',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xff258b70)),
        scaffoldBackgroundColor: const Color(0xfff7f9fa),
        textTheme: ThemeData.light().textTheme.apply(
          bodyColor: const Color(0xff19232b),
          displayColor: const Color(0xff19232b),
        ),
        useMaterial3: true,
      ),
      initialBinding: BindingsBuilder(() {
        Get.lazyPut<BikeRepository>(DemoBikeRepository.new);
        Get.lazyPut(() => BikeViewModel(Get.find<BikeRepository>()));
      }),
      home: BikeHomeView(mapTileProvider: mapTileProvider),
    );
  }
}
