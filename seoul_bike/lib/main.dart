import 'package:flutter/material.dart';
import 'package:get/get.dart';

import 'repository/bike_repository.dart';
import 'view/bike_home_view.dart';
import 'vm/bike_view_model.dart';

void main() => runApp(const MyApp());

class MyApp extends StatelessWidget {
  const MyApp({super.key});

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
        Get.lazyPut<BikeRepository>(DemoBikeRepository.new);
        Get.lazyPut(() => BikeViewModel(Get.find<BikeRepository>()));
      }),
      home: const BikeHomeView(),
    );
  }
}
