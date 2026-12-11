import 'dart:math' as math;

import 'package:flutter/cupertino.dart';
import 'package:flutter/material.dart';
import 'package:get/get.dart';
import 'package:seoul_bike_client/seoul_bike_client.dart';

import '../vm/bike_view_model.dart';

const _green = Color(0xff087c58);
const _favorite = Color(0xffffd780);
const _band = Color(0xffc8ccca);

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
          actions: [
            if (vm.isSnapshot) const Chip(label: Text('기록 재생')),
            IconButton(
              tooltip: '대여소 새로고침',
              onPressed: vm.loadingStations ? null : vm.loadStations,
              icon: const Icon(Icons.refresh),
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
      _ => _MapPage(vm: vm),
    };
  }
}

class _MapPage extends StatelessWidget {
  const _MapPage({required this.vm});
  final BikeViewModel vm;

  @override
  Widget build(BuildContext context) {
    final station = vm.mapSelection;
    return ListView(
      key: const PageStorageKey('map'),
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 24),
      children: [
        if (vm.stationError case final error?) Text(error),
        TextFormField(
          key: ValueKey(vm.selectionVersion),
          initialValue: vm.query,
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
        const SizedBox(height: 8),
        Align(
          alignment: Alignment.centerLeft,
          child: FilterChip(
            avatar: const Icon(Icons.star_outline, size: 18),
            label: const Text('즐겨찾기만 보기'),
            selected: vm.favoritesOnly,
            onSelected: vm.setFavoritesOnly,
          ),
        ),
        if (vm.mapStations.isEmpty)
          const _Panel(child: Text('지도에 표시할 즐겨찾기 대여소가 없습니다.'))
        else
          _StationMap(vm: vm),
        _WeatherPanel(vm: vm),
        if (station != null) ...[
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
                      tooltip: vm.isFavorite(station.id)
                          ? '즐겨찾기 해제'
                          : '즐겨찾기 추가',
                      onPressed: () => vm.toggleFavorite(station.id),
                      icon: Icon(
                        vm.isFavorite(station.id)
                            ? Icons.star
                            : Icons.star_border,
                        color: vm.isFavorite(station.id)
                            ? const Color(0xffa66905)
                            : _green,
                      ),
                    ),
                  ],
                ),
                Text(
                  station.name,
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                const SizedBox(height: 8),
                Text(
                  station.availableLabel,
                  style: Theme.of(context).textTheme.headlineLarge?.copyWith(
                    color: _green,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                Text(switch (station.stockSource) {
                  'realtime' => '실시간 대여가능대수',
                  'hourly' || 'snapshot' => '관측 대여가능대수',
                  _ => '대여가능대수 정보 없음',
                }),
                if (station.observedAt case final observed?)
                  Text('${seoulTimeLabel(observed)} (KST) 관측'),
              ],
            ),
          ),
          _Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '언제 이용하시나요?',
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                const SizedBox(height: 8),
                Row(
                  spacing: 6,
                  children: [
                    for (final hours in [6, 12, 24, 48])
                      Expanded(
                        child: OutlinedButton(
                          style: OutlinedButton.styleFrom(
                            padding: const EdgeInsets.symmetric(horizontal: 4),
                          ),
                          onPressed: vm.loadingResult
                              ? null
                              : () {
                                  if (hours == 48) {
                                    vm.requestPrediction(horizon: hours);
                                    return;
                                  }
                                  vm.setTarget(
                                    vm.firstTarget.add(Duration(hours: hours)),
                                  );
                                  vm.requestPrediction();
                                },
                          child: FittedBox(
                            fit: BoxFit.scaleDown,
                            child: Text('$hours시간 후'),
                          ),
                        ),
                      ),
                  ],
                ),
                const SizedBox(height: 8),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton(
                    onPressed: vm.loadingResult
                        ? null
                        : () async {
                            final target = await showModalBottomSheet<DateTime>(
                              context: context,
                              builder: (_) => _PredictionTimePicker(
                                first: vm.firstTarget,
                                target: vm.target,
                              ),
                            );
                            if (target == null || !context.mounted) return;
                            vm.setTarget(target);
                            await vm.requestPrediction();
                          },
                    child: const Text('시간 선택'),
                  ),
                ),
                const SizedBox(height: 10),
                if (vm.resultError case final error?) Text(error),
                if (vm.result case final result?)
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('대여가능대수 예측'),
                    subtitle: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('${seoulTimeLabel(result.targetAt)} (KST)'),
                        const SizedBox(height: 4),
                        _ForecastStockBadge(count: result.available.round()),
                      ],
                    ),
                    trailing: Text(
                      result.availableLabel,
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
      ],
    );
  }
}

class _ForecastPage extends StatelessWidget {
  const _ForecastPage({required this.vm, required this.station});
  final BikeViewModel vm;
  final BikeStation station;

  @override
  Widget build(BuildContext context) {
    final series = vm.series;
    final points =
        series?.predictions.where((item) => item.hour <= vm.range).toList() ??
        <BikeForecast>[];
    final intervalLabels = {
      for (final point in points)
        if (point.interval case final interval?) interval.description,
    };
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
              if (series != null)
                Text('관측 기준 ${seoulTimeLabel(series.originAt)} (KST)'),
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
              if (vm.loadingForecasts) const LinearProgressIndicator(),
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
                  label:
                      '${points.last.hour}시간 예측 그래프'
                      '${intervalLabels.isEmpty ? '' : ', 회색 범위'}',
                  child: SizedBox(
                    width: double.infinity,
                    height: 136,
                    child: CustomPaint(painter: _ForecastPainter(points)),
                  ),
                ),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Text('${points.first.hour}시간 후'),
                    if (points.length > 1) Text('${points.last.hour}시간 후'),
                  ],
                ),
                if (intervalLabels.isEmpty)
                  const Text('표시할 오차 범위가 없습니다.')
                else
                  for (final label in intervalLabels)
                    Row(
                      children: [
                        const Icon(Icons.square, size: 13, color: _band),
                        const SizedBox(width: 6),
                        Flexible(child: Text(label)),
                      ],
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
                    subtitle: Text(seoulTimeLabel(point.targetAt)),
                    trailing: Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        Text(point.availableLabel),
                        if (point.interval case final interval?)
                          Text(
                            interval.rangeLabel,
                            style: TextStyle(
                              color: Theme.of(
                                context,
                              ).colorScheme.onSurfaceVariant,
                            ),
                          ),
                      ],
                    ),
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
                    _FavoriteTile(station: station, vm: vm),
                ],
              ),
      ),
    ],
  );
}

class _FavoriteTile extends StatelessWidget {
  const _FavoriteTile({required this.station, required this.vm});

  final BikeStation station;
  final BikeViewModel vm;

  @override
  Widget build(BuildContext context) {
    final pending = vm.isRemovalPending(station.id);
    final colors = Theme.of(context).colorScheme;
    void restore() => vm.restoreFavorite(station.id);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Material(
        color: pending ? colors.errorContainer : Colors.transparent,
        borderRadius: BorderRadius.circular(12),
        clipBehavior: Clip.antiAlias,
        child: ListTile(
          key: ValueKey('favorite-${station.id}'),
          title: Text(station.name),
          subtitle: Text(
            pending
                ? '해제됨 · 5초 안에 눌러 복구'
                : '${station.id}번 · ${station.availableLabel}',
          ),
          textColor: pending ? colors.onErrorContainer : null,
          onTap: pending ? restore : () => vm.select(station),
          trailing: IconButton(
            icon: Icon(pending ? Icons.undo : Icons.star),
            color: pending ? colors.onErrorContainer : const Color(0xffa66905),
            tooltip: pending ? '즐겨찾기 복구' : '즐겨찾기 해제',
            onPressed: pending
                ? restore
                : () => vm.removeFavoriteWithUndo(station.id),
          ),
        ),
      ),
    );
  }
}

class _StationTile extends StatelessWidget {
  const _StationTile({required this.station, required this.onTap});
  final BikeStation station;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => ListTile(
    contentPadding: EdgeInsets.zero,
    title: Text(station.name),
    subtitle: Text('${station.id}번 · ${station.availableLabel}'),
    trailing: TextButton(onPressed: onTap, child: const Text('선택')),
  );
}

/// 시간별 예보를 가로로 보여 주고 선택한 시각의 상세 정보를 엽니다.
class _WeatherPanel extends StatelessWidget {
  const _WeatherPanel({required this.vm});

  final BikeViewModel vm;

  String _value(double? value, String unit) =>
      value == null ? '정보 없음' : '${value.toStringAsFixed(1)}$unit';

  void _showDetails(BuildContext context, HourlyWeather weather) {
    final (emoji, condition) = weather.condition;
    showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('${seoulTimeLabel(weather.targetAt)} 예보'),
        content: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text('$emoji $condition'),
              const SizedBox(height: 8),
              Text('기온  ${_value(weather.temperature, ' °C')}'),
              Text('풍속  ${_value(weather.windSpeed, ' m/s')}'),
              Text('습도  ${_value(weather.humidity, ' %')}'),
              Text('강수량  ${_value(weather.precipitation, ' mm')}'),
              Text('적설량  ${_value(weather.snowfall, ' cm')}'),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('닫기'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return _Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('송파 시간별 날씨', style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 8),
          if (vm.weather.isEmpty)
            if (vm.loadingWeather)
              const LinearProgressIndicator()
            else
              Row(
                children: [
                  Expanded(
                    child: Text(
                      vm.weatherUnavailable
                          ? '예보를 불러오지 못했습니다.'
                          : '표시할 예보가 없습니다.',
                    ),
                  ),
                  TextButton(
                    onPressed: vm.loadWeather,
                    child: const Text('다시 시도'),
                  ),
                ],
              )
          else
            SizedBox(
              height: 106,
              child: ListView.separated(
                scrollDirection: Axis.horizontal,
                itemCount: vm.weather.length,
                separatorBuilder: (_, _) => const SizedBox(width: 8),
                itemBuilder: (context, index) {
                  final weather = vm.weather[index];
                  final (emoji, condition) = weather.condition;
                  final time = weather.targetAt.toUtc().add(
                    const Duration(hours: 9),
                  );
                  return Tooltip(
                    message: '${seoulTimeLabel(weather.targetAt)} $condition',
                    child: OutlinedButton(
                      onPressed: () => _showDetails(context, weather),
                      style: OutlinedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(horizontal: 10),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12),
                        ),
                      ),
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Text('${time.day}일 ${time.hour}시'),
                          Text(emoji, style: const TextStyle(fontSize: 24)),
                          Text(_value(weather.temperature, '°')),
                        ],
                      ),
                    ),
                  );
                },
              ),
            ),
        ],
      ),
    );
  }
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
  const _StationMap({required this.vm});

  final BikeViewModel vm;

  @override
  Widget build(BuildContext context) {
    final latitudes = vm.stations.map((station) => station.latitude);
    final longitudes = vm.stations.map((station) => station.longitude);
    final west = longitudes.reduce(math.min);
    final east = longitudes.reduce(math.max);
    final south = latitudes.reduce(math.min);
    final north = latitudes.reduce(math.max);
    final spanX = math.max(east - west, .001);
    final spanY = math.max(north - south, .001);

    return ClipRRect(
      borderRadius: BorderRadius.circular(18),
      child: SizedBox(
        height: 235,
        child: LayoutBuilder(
          builder: (context, constraints) => Stack(
            fit: StackFit.expand,
            children: [
              const CustomPaint(painter: _MapPainter()),
              const Positioned(left: 12, top: 10, child: Text('잠실 일대 · 위치도')),
              for (final station in vm.mapStations)
                Positioned(
                  left:
                      8 +
                      (constraints.maxWidth - 72) *
                          (station.longitude - west) /
                          spanX,
                  top: 44 + 135 * (north - station.latitude) / spanY,
                  child: _StationMarker(
                    station: station,
                    selected: station.id == vm.mapSelection?.id,
                    favorite: vm.isFavorite(station.id),
                    onTap: () => vm.select(station),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _StationMarker extends StatelessWidget {
  const _StationMarker({
    required this.station,
    required this.selected,
    required this.favorite,
    required this.onTap,
  });

  final BikeStation station;
  final bool selected;
  final bool favorite;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final background = favorite
        ? _favorite
        : selected
        ? _green
        : Colors.white;
    final foreground = favorite
        ? const Color(0xff513600)
        : selected
        ? Colors.white
        : _green;
    return Tooltip(
      message: favorite ? '${station.name} · 즐겨찾기' : station.name,
      child: FilledButton(
        key: ValueKey('marker-${station.id}'),
        onPressed: onTap,
        style: FilledButton.styleFrom(
          backgroundColor: background,
          foregroundColor: foreground,
          side: selected
              ? const BorderSide(color: _green, width: 2)
              : BorderSide.none,
          padding: const EdgeInsets.symmetric(horizontal: 7),
          minimumSize: const Size(53, 38),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (favorite) const Icon(Icons.star, size: 13),
            Text(station.available == null ? '—' : station.availableLabel),
          ],
        ),
      ),
    );
  }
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
    if (points.isEmpty) return;
    final grid = Paint()..color = const Color(0xffdce8df);
    for (var i = 0; i <= 4; i++) {
      final y = i * size.height / 4;
      canvas.drawLine(Offset(0, y), Offset(size.width, y), grid);
    }
    final maximum = points.fold<double>(
      1,
      (max, point) =>
          math.max(max, math.max(point.available, point.interval?.upper ?? 0)),
    );
    final first = points.first.hour;
    final span = math.max(1, points.last.hour - first);
    double x(BikeForecast point) => (point.hour - first) * size.width / span;
    double y(double value) => size.height - value / maximum * (size.height - 8);
    final band = Paint()..color = _band;
    final line = Paint()
      ..color = _green
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.5;

    var segmentStart = 0;
    while (segmentStart < points.length) {
      if (points[segmentStart].interval == null) {
        segmentStart++;
        continue;
      }
      var end = segmentStart + 1;
      while (end < points.length &&
          points[end].interval?.method ==
              points[segmentStart].interval?.method &&
          points[end].hour == points[end - 1].hour + 1) {
        end++;
      }
      final firstPoint = points[segmentStart];
      if (end == segmentStart + 1) {
        final interval = firstPoint.interval!;
        canvas.drawRect(
          Rect.fromLTRB(
            x(firstPoint) - 3,
            y(interval.upper),
            x(firstPoint) + 3,
            y(interval.lower),
          ),
          band,
        );
      } else {
        final path = Path()
          ..moveTo(x(firstPoint), y(firstPoint.interval!.upper));
        for (var i = segmentStart + 1; i < end; i++) {
          path.lineTo(x(points[i]), y(points[i].interval!.upper));
        }
        for (var i = end - 1; i >= segmentStart; i--) {
          path.lineTo(x(points[i]), y(points[i].interval!.lower));
        }
        canvas.drawPath(path..close(), band);
      }
      segmentStart = end;
    }

    for (var i = 0; i < points.length; i++) {
      final here = Offset(x(points[i]), y(points[i].available));
      if (i > 0 && points[i].hour == points[i - 1].hour + 1) {
        final previous = points[i - 1];
        canvas.drawLine(Offset(x(previous), y(previous.available)), here, line);
      } else if (i == points.length - 1 ||
          points[i + 1].hour > points[i].hour + 1) {
        canvas.drawCircle(here, 3, Paint()..color = _green);
      }
    }
  }

  @override
  bool shouldRepaint(covariant _ForecastPainter oldDelegate) =>
      oldDelegate.points != points;
}

/// 선택 가능한 정시를 날짜와 함께 보여 주는 시간 선택기입니다.
class _PredictionTimePicker extends StatefulWidget {
  const _PredictionTimePicker({required this.first, required this.target});

  final DateTime first;
  final DateTime target;

  @override
  State<_PredictionTimePicker> createState() => _PredictionTimePickerState();
}

class _PredictionTimePickerState extends State<_PredictionTimePicker> {
  late int _index;
  late final FixedExtentScrollController _controller;

  @override
  void initState() {
    super.initState();
    _index = widget.target.difference(widget.first).inHours.clamp(0, 48);
    _controller = FixedExtentScrollController(initialItem: _index);
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  DateTime _targetAt(int index) => widget.first.add(Duration(hours: index));

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              '이용 시각 선택 (KST)',
              style: Theme.of(context).textTheme.titleLarge,
            ),
            SizedBox(
              height: 200,
              child: CupertinoPicker.builder(
                scrollController: _controller,
                itemExtent: 40,
                childCount: 49,
                onSelectedItemChanged: (index) => _index = index,
                itemBuilder: (_, index) =>
                    Center(child: Text(seoulTimeLabel(_targetAt(index)))),
              ),
            ),
            FilledButton(
              onPressed: () => Navigator.of(context).pop(_targetAt(_index)),
              child: const Text('보유량 예측하기'),
            ),
          ],
        ),
      ),
    );
  }
}

/// 화면에 표시되는 예측 대수를 기준으로 대여 가능 상태를 안내합니다.
class _ForecastStockBadge extends StatelessWidget {
  const _ForecastStockBadge({required this.count});

  final int count;

  @override
  Widget build(BuildContext context) {
    final (label, color) = switch (count) {
      >= 10 => ('여유 · 대여 가능 예상', _green),
      >= 4 => ('보통 · 대여 가능 예상', const Color(0xff8a5700)),
      _ => ('부족 · 대여 주의 예상', const Color(0xffb3261e)),
    };

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 4),
      decoration: BoxDecoration(
        color: color.withValues(alpha: .12),
        borderRadius: BorderRadius.circular(4),
      ),
      child: Text(
        label,
        style: Theme.of(context).textTheme.labelSmall?.copyWith(
          color: color,
          fontWeight: FontWeight.w600,
        ),
      ),
    );
  }
}
