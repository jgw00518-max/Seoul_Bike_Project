import 'package:flutter/material.dart';
import 'package:get/get.dart';
import 'package:seoul_bike_client/seoul_bike_client.dart';

import 'repository/admin_repository.dart';
import 'view/admin_home_view.dart';
import 'vm/admin_view_model.dart';

void main() => runApp(const MyApp());

class MyApp extends StatelessWidget {
  const MyApp({super.key, this.repository});

  final AdminRepository? repository;

  @override
  Widget build(BuildContext context) => GetMaterialApp(
    title: '따릉이 운영관리',
    debugShowCheckedModeBanner: false,
    theme: ThemeData(
      useMaterial3: true,
      colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xff087c58)),
      scaffoldBackgroundColor: const Color(0xfff8faf9),
      inputDecorationTheme: const InputDecorationTheme(
        border: OutlineInputBorder(),
        filled: true,
        fillColor: Colors.white,
      ),
    ),
    initialBinding: BindingsBuilder(() {
      Get.lazyPut(() {
        final api = repository == null ? BikeApiClient() : null;
        return AdminViewModel(
          repository ?? ApiAdminRepository(api!),
          onDispose: api?.close,
        );
      });
    }),
    home: const AdminHomeView(),
  );
}
