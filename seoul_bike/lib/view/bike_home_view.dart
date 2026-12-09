import 'package:flutter/material.dart';
import 'package:get/get.dart';

import '../model/bike_models.dart';
import '../vm/bike_view_model.dart';

const _green = Color(0xff087c58);

/// 지도, 예측표, 즐겨찾기를 한 화면의 하단 탭으로 제공합니다.
class BikeHomeView extends StatelessWidget {
  const BikeHomeView({super.key});

  @override
  Widget build(BuildContext context) {
    return GetBuilder<BikeViewModel>(
      builder: (vm) => Scaffold(
        appBar: AppBar(
          title: const Row(
            children: [
              Icon(Icons.pedal_bike, color: _green),
              SizedBox(width: 10),
              Text('따릉이 예측'),
            ],
          ),
          actions: const [
            Padding(
              padding: EdgeInsets.only(right: 16),
              child: Chip(label: Text('예시 데이터')),
            ),
          ],
        ),
        body: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 640),
              child: _page(vm),
            ),
          ),
        ),
        bottomNavigationBar: NavigationBar(
          selectedIndex: vm.tab,
          onDestinationSelected: vm.openTab,
          destinations: const [
            NavigationDestination(icon: Icon(Icons.map_outlined), label: '지도'),
            NavigationDestination(icon: Icon(Icons.show_chart), label: '예측표'),
            NavigationDestination(
              icon: Icon(Icons.star_outline),
              label: '즐겨찾기',
            ),
          ],
        ),
      ),
    );
  }

  Widget _page(BikeViewModel vm) {
    final station = vm.selected;
    if (station == null) {
      return Center(
        child: vm.stationError == null
            ? const CircularProgressIndicator()
            : Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(vm.stationError!),
                  TextButton(
                    onPressed: vm.loadStations,
                    child: const Text('다시 시도'),
                  ),
                ],
              ),
      );
    }
    return switch (vm.tab) {
      1 => _ForecastPage(vm: vm, station: station),
      2 => _FavoritesPage(vm: vm),
      _ => _MapPage(vm: vm, station: station),
    };
  }
}

class _MapPage extends StatelessWidget {
  const _MapPage({required this.vm, required this.station});
  final BikeViewModel vm;
  final BikeStation station;

  @override
  Widget build(BuildContext context) {
    return ListView(
      key: const PageStorageKey('map'),
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 24),
      children: [
        TextField(
          key: ValueKey(vm.selectionVersion),
          onChanged: vm.search,
          decoration: const InputDecoration(
            prefixIcon: Icon(Icons.search),
            hintText: '대여소 번호 또는 이름 검색',
            filled: true,
            fillColor: Colors.white,
            border: OutlineInputBorder(),
          ),
        ),
        if (vm.query.trim().isNotEmpty)
          _Panel(
            child: vm.searchResults.isEmpty
                ? const Text('검색 결과가 없습니다.')
                : Column(
                    children: [
                      for (final item in vm.searchResults)
                        _StationTile(
                          station: item,
                          onTap: () => vm.select(item),
                        ),
                    ],
                  ),
          ),
        const SizedBox(height: 14),
        _StationMap(
          stations: vm.stations,
          selected: station.id,
          onSelect: vm.select,
        ),
        _Panel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      '${station.id}번 대여소',
                      style: Theme.of(context).textTheme.labelLarge,
                    ),
                  ),
                  IconButton(
                    tooltip: vm.favorites.contains(station.id)
                        ? '즐겨찾기 해제'
                        : '즐겨찾기 추가',
                    onPressed: vm.toggleFavorite,
                    icon: Icon(
                      vm.favorites.contains(station.id)
                          ? Icons.star
                          : Icons.star_border,
                      color: _green,
                    ),
                  ),
                ],
              ),
              Text(station.name, style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 8),
              Text(
                '${station.available}대',
                style: Theme.of(context).textTheme.headlineLarge?.copyWith(
                  color: _green,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const Text('현재 대여가능대수 · 예시'),
            ],
          ),
        ),
        _Panel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('언제 이용하시나요?', style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                children: [
                  for (final hour in [1, 12, 24, 48])
                    ChoiceChip(
                      label: Text('$hour시간'),
                      selected: vm.hour == hour,
                      onSelected: (_) => vm.setHour(hour),
                    ),
                ],
              ),
              Row(
                children: [
                  IconButton(
                    tooltip: '1시간 줄이기',
                    onPressed: vm.hour > 1
                        ? () => vm.setHour(vm.hour - 1)
                        : null,
                    icon: const Icon(Icons.remove),
                  ),
                  Expanded(
                    child: Slider(
                      value: vm.hour.toDouble(),
                      min: 1,
                      max: 48,
                      divisions: 47,
                      label: '${vm.hour}시간 후',
                      onChanged: (value) => vm.setHour(value.round()),
                    ),
                  ),
                  IconButton(
                    tooltip: '1시간 늘리기',
                    onPressed: vm.hour < 48
                        ? () => vm.setHour(vm.hour + 1)
                        : null,
                    icon: const Icon(Icons.add),
                  ),
                ],
              ),
              Text('${vm.hour}시간 후 · ${_targetLabel(vm.hour)}'),
              const SizedBox(height: 10),
              SizedBox(
                width: double.infinity,
                child: FilledButton(
                  onPressed: vm.loading ? null : vm.requestPrediction,
                  child: Text(vm.loading ? '불러오는 중' : '보유량 예측하기'),
                ),
              ),
              if (vm.forecastError != null) Text(vm.forecastError!),
              if (vm.result case final result?)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text('${result.hour}시간 후 예시 예측'),
                  trailing: Text(
                    '${result.available}대',
                    style: Theme.of(
                      context,
                    ).textTheme.headlineSmall?.copyWith(color: _green),
                  ),
                ),
              TextButton.icon(
                onPressed: () => vm.openTab(1),
                icon: const Icon(Icons.show_chart),
                label: const Text('시간별 예측표 조회'),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

String _targetLabel(int hours) {
  final now = DateTime.now().toUtc().add(const Duration(hours: 9));
  final hour = DateTime.utc(now.year, now.month, now.day, now.hour);
  final target = hour.add(Duration(hours: hours));
  final clock = target.hour.toString().padLeft(2, '0');
  return '${target.month}월 ${target.day}일 $clock:00 (KST)';
}

class _ForecastPage extends StatelessWidget {
  const _ForecastPage({required this.vm, required this.station});
  final BikeViewModel vm;
  final BikeStation station;

  @override
  Widget build(BuildContext context) {
    final points = vm.forecasts.where((item) => item.hour <= vm.range).toList();
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        _Panel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '${station.name} 예측표',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const Text('1시간 간격의 예시 예측'),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                children: [
                  for (final hour in [12, 24, 48])
                    ChoiceChip(
                      label: Text('$hour시간'),
                      selected: vm.range == hour,
                      onSelected: (_) => vm.setRange(hour),
                    ),
                ],
              ),
              if (vm.loading) const Center(child: CircularProgressIndicator()),
              if (vm.forecastError case final error?) ...[
                Text(error),
                TextButton(
                  onPressed: vm.loadForecasts,
                  child: const Text('다시 시도'),
                ),
              ],
              if (points.isNotEmpty) ...[
                const SizedBox(height: 12),
                Semantics(
                  label: '${vm.range}시간 예시 예측 그래프',
                  child: SizedBox(
                    width: double.infinity,
                    height: 136,
                    child: CustomPaint(painter: _ForecastPainter(points)),
                  ),
                ),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [const Text('1시간 후'), Text('${vm.range}시간 후')],
                ),
              ],
            ],
          ),
        ),
        if (points.isNotEmpty)
          _Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '시간별 예측 상세',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                for (final point in points)
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    title: Text('${point.hour}시간 후'),
                    trailing: Text('${point.available}대'),
                  ),
              ],
            ),
          ),
      ],
    );
  }
}

class _FavoritesPage extends StatelessWidget {
  const _FavoritesPage({required this.vm});
  final BikeViewModel vm;

  @override
  Widget build(BuildContext context) => ListView(
    padding: const EdgeInsets.all(16),
    children: [
      Text('즐겨찾기 대여소', style: Theme.of(context).textTheme.titleLarge),
      _Panel(
        child: vm.favoriteStations.isEmpty
            ? const Text('지도에서 별을 눌러 대여소를 추가하세요.')
            : Column(
                children: [
                  for (final station in vm.favoriteStations)
                    _StationTile(
                      station: station,
                      onTap: () => vm.select(station),
                    ),
                ],
              ),
      ),
    ],
  );
}

class _StationTile extends StatelessWidget {
  const _StationTile({required this.station, required this.onTap});
  final BikeStation station;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => ListTile(
    contentPadding: EdgeInsets.zero,
    title: Text(station.name),
    subtitle: Text('${station.id}번 · ${station.available}대'),
    trailing: TextButton(onPressed: onTap, child: const Text('선택')),
  );
}

class _Panel extends StatelessWidget {
  const _Panel({required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) => Card(
    margin: const EdgeInsets.only(top: 12),
    color: Colors.white,
    child: Padding(padding: const EdgeInsets.all(16), child: child),
  );
}

class _StationMap extends StatelessWidget {
  const _StationMap({
    required this.stations,
    required this.selected,
    required this.onSelect,
  });
  final List<BikeStation> stations;
  final int selected;
  final ValueChanged<BikeStation> onSelect;

  @override
  Widget build(BuildContext context) => ClipRRect(
    borderRadius: BorderRadius.circular(18),
    child: SizedBox(
      height: 220,
      child: LayoutBuilder(
        builder: (context, constraints) => Stack(
          fit: StackFit.expand,
          children: [
            const CustomPaint(painter: _MapPainter()),
            const Positioned(left: 12, top: 10, child: Text('잠실 일대 · 예시 지도')),
            for (final station in stations)
              Positioned(
                left: (constraints.maxWidth * station.x - 25).clamp(
                  0.0,
                  constraints.maxWidth - 50,
                ),
                top: 170 * station.y,
                child: Tooltip(
                  message: station.name,
                  child: FilledButton.tonal(
                    onPressed: () => onSelect(station),
                    style: FilledButton.styleFrom(
                      backgroundColor: station.id == selected
                          ? _green
                          : Colors.white,
                      foregroundColor: station.id == selected
                          ? Colors.white
                          : _green,
                      padding: const EdgeInsets.symmetric(horizontal: 8),
                      minimumSize: const Size(46, 40),
                    ),
                    child: Text('${station.available}대'),
                  ),
                ),
              ),
          ],
        ),
      ),
    ),
  );
}

class _MapPainter extends CustomPainter {
  const _MapPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width;
    final h = size.height;
    canvas.drawRect(
      Offset.zero & size,
      Paint()..color = const Color(0xffe5efdf),
    );
    final water = Paint()..color = const Color(0xffb7dce8);
    canvas.drawOval(Rect.fromLTWH(w * .48, h * .79, w * .32, h * .16), water);
    final river = Path()
      ..moveTo(-10, h * .12)
      ..quadraticBezierTo(w * .5, h * .32, w + 10, h * .06);
    canvas.drawPath(
      river,
      water
        ..style = PaintingStyle.stroke
        ..strokeWidth = 26,
    );
    final road = Paint()
      ..color = Colors.white
      ..strokeWidth = 7;
    canvas.drawLine(Offset(0, h * .36), Offset(w, h * .65), road);
    canvas.drawLine(Offset(0, h * .68), Offset(w, h * .37), road);
    for (final x in [.18, .47, .79]) {
      canvas.drawLine(Offset(w * x, 0), Offset(w * (x + .04), h), road);
    }
  }

  @override
  bool shouldRepaint(covariant _MapPainter oldDelegate) => false;
}

class _ForecastPainter extends CustomPainter {
  const _ForecastPainter(this.points);
  final List<BikeForecast> points;

  @override
  void paint(Canvas canvas, Size size) {
    final grid = Paint()..color = const Color(0xffdce8df);
    for (var i = 0; i <= 4; i++) {
      final y = i * size.height / 4;
      canvas.drawLine(Offset(0, y), Offset(size.width, y), grid);
    }
    if (points.length < 2) return;
    final maximum = points.fold<int>(
      1,
      (max, p) => p.available > max ? p.available : max,
    );
    final path = Path();
    for (var i = 0; i < points.length; i++) {
      final x = i * size.width / (points.length - 1);
      final y =
          size.height - (points[i].available / maximum * (size.height - 8));
      if (i == 0) {
        path.moveTo(x, y);
      } else {
        path.lineTo(x, y);
      }
    }
    canvas.drawPath(
      path,
      Paint()
        ..color = _green
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.5,
    );
  }

  @override
  bool shouldRepaint(covariant _ForecastPainter oldDelegate) =>
      oldDelegate.points != points;
}
