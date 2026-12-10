import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:get/get.dart';

import '../model/bike_models.dart';
import '../vm/bike_view_model.dart';
import 'widgets/station_map.dart';

const _green = Color(0xff258b70);
const _greenDark = Color(0xff206f59);
const _greenSoft = Color(0xffe0f1eb);
const _amber = Color(0xffe8ad24);
const _red = Color(0xffd94c4c);
const _ink = Color(0xff19232b);
const _muted = Color(0xff65717d);
const _bg = Color(0xfff7f9fa);
const _border = Color(0xffdce1e5);

Color _stockColor(int count) =>
    count >= 10 ? _green : (count >= 4 ? _amber : _red);
String _forecastStockLabel(int count) => count >= 10
    ? '여유 · 대여 가능 예상'
    : (count >= 4 ? '보통 · 대여 가능 예상' : '부족 · 대여 주의 예상');

class BikeHomeView extends StatelessWidget {
  const BikeHomeView({super.key, this.mapTileProvider});

  final TileProvider? mapTileProvider;

  @override
  Widget build(BuildContext context) => GetBuilder<BikeViewModel>(
    builder: (vm) => AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.dark.copyWith(
        statusBarColor: Colors.transparent,
        systemNavigationBarColor: Colors.white,
      ),
      child: Scaffold(
        backgroundColor: _bg,
        body: vm.selected == null
            ? Center(
                child: vm.stationError == null
                    ? const CircularProgressIndicator(color: _green)
                    : TextButton(
                        onPressed: vm.loadStations,
                        child: Text('${vm.stationError} 다시 시도'),
                      ),
              )
            : vm.tab == 0
            ? _MapPage(
                vm: vm,
                station: vm.selected!,
                tileProvider: mapTileProvider,
              )
            : SafeArea(
                bottom: false,
                child: Column(
                  children: [
                    _PageHeader(onBack: () => vm.openTab(0)),
                    Expanded(
                      child: vm.tab == 1
                          ? _ForecastPage(vm: vm, station: vm.selected!)
                          : _FavoritesPage(vm: vm),
                    ),
                  ],
                ),
              ),
        bottomNavigationBar: _BottomTabs(vm: vm),
      ),
    ),
  );
}

class _PageHeader extends StatelessWidget {
  const _PageHeader({required this.onBack});
  final VoidCallback onBack;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(8, 4, 16, 4),
    child: Row(
      children: [
        IconButton(
          tooltip: '지도로 돌아가기',
          onPressed: onBack,
          icon: const Icon(Icons.chevron_left, color: _muted, size: 24),
        ),
        const Spacer(),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
          decoration: BoxDecoration(
            border: Border.all(color: _border),
            borderRadius: BorderRadius.circular(7),
          ),
          child: const Text(
            '예시 데이터',
            style: TextStyle(fontSize: 11, color: _muted),
          ),
        ),
      ],
    ),
  );
}

class _BottomTabs extends StatelessWidget {
  const _BottomTabs({required this.vm});
  final BikeViewModel vm;

  @override
  Widget build(BuildContext context) => Container(
    decoration: const BoxDecoration(
      color: Colors.white,
      border: Border(top: BorderSide(color: _border, width: .7)),
    ),
    child: SafeArea(
      top: false,
      child: SizedBox(
        height: 66,
        child: Row(
          children: [
            for (final item in [
              (Icons.map_outlined, '지도'),
              (Icons.show_chart, '예측표'),
              (Icons.star_border_rounded, '즐겨찾기'),
            ].indexed)
              Expanded(
                child: InkWell(
                  onTap: () => vm.openTab(item.$1),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Container(
                        width: 58,
                        height: 29,
                        decoration: BoxDecoration(
                          color: vm.tab == item.$1
                              ? _greenSoft
                              : Colors.transparent,
                          borderRadius: BorderRadius.circular(20),
                        ),
                        child: Icon(
                          vm.tab == 2 && item.$1 == 2
                              ? Icons.star_rounded
                              : item.$2.$1,
                          size: 21,
                          color: vm.tab == item.$1 ? _greenDark : _muted,
                        ),
                      ),
                      const SizedBox(height: 3),
                      Text(
                        item.$2.$2,
                        style: TextStyle(
                          fontSize: 11,
                          color: vm.tab == item.$1 ? _greenDark : _muted,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
          ],
        ),
      ),
    ),
  );
}

class _MapPage extends StatelessWidget {
  const _MapPage({required this.vm, required this.station, this.tileProvider});
  final BikeViewModel vm;
  final BikeStation station;
  final TileProvider? tileProvider;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final top = MediaQuery.paddingOf(context).top;
      final bottom = MediaQuery.paddingOf(context).bottom;
      final maxSheetHeight = (constraints.maxHeight * .65).clamp(350.0, 520.0);
      return Stack(
        children: [
          Positioned.fill(
            child: CustomMultiChildLayout(
              delegate: _MapSheetLayout(maxSheetHeight: maxSheetHeight),
              children: [
                LayoutId(
                  id: _MapSheetPart.map,
                  child: StationMap(
                    tileProvider: tileProvider,
                    stations: vm.stations,
                    selected: station.id,
                    onSelect: vm.select,
                  ),
                ),
                LayoutId(
                  id: _MapSheetPart.sheet,
                  child: _StationSheet(
                    vm: vm,
                    station: station,
                    bottom: bottom,
                  ),
                ),
              ],
            ),
          ),
          Positioned(
            top: top + 14,
            left: 16,
            right: 16,
            child: Column(
              children: [
                const _MapBadge(
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.pedal_bike, size: 15, color: _green),
                      SizedBox(width: 5),
                      Text(
                        '따릉이 예측 · 송파구',
                        style: TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 14),
                Material(
                  color: Colors.white,
                  elevation: 3,
                  shadowColor: Colors.black26,
                  borderRadius: BorderRadius.circular(10),
                  child: TextField(
                    key: ValueKey(vm.selectionVersion),
                    onChanged: vm.search,
                    style: const TextStyle(fontSize: 13),
                    decoration: InputDecoration(
                      prefixIcon: const Icon(
                        Icons.search,
                        color: _muted,
                        size: 20,
                      ),
                      prefixIconConstraints: const BoxConstraints(minWidth: 38),
                      hintText: '대여소 번호 또는 이름 검색',
                      hintStyle: const TextStyle(fontSize: 13, color: _muted),
                      isDense: true,
                      contentPadding: const EdgeInsets.symmetric(vertical: 13),
                      border: InputBorder.none,
                      suffixIcon: IconButton(
                        tooltip: '즐겨찾기 대여소',
                        onPressed: () => vm.openTab(2),
                        icon: const Icon(
                          Icons.star_outline_rounded,
                          size: 20,
                          color: _greenDark,
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
          if (vm.query.trim().isNotEmpty)
            Positioned(
              top: top + 112,
              left: 16,
              right: 16,
              child: Material(
                elevation: 6,
                borderRadius: BorderRadius.circular(12),
                color: Colors.white,
                clipBehavior: Clip.antiAlias,
                child: ConstrainedBox(
                  constraints: BoxConstraints(
                    maxHeight: math.max(80, constraints.maxHeight - top - 140),
                  ),
                  child: vm.searchResults.isEmpty
                      ? const Padding(
                          padding: EdgeInsets.all(18),
                          child: Text('검색 결과가 없습니다.'),
                        )
                      : ListView(
                          shrinkWrap: true,
                          padding: EdgeInsets.zero,
                          children: [
                            for (final item in vm.searchResults)
                              ListTile(
                                title: Text(
                                  item.name,
                                  style: const TextStyle(
                                    fontSize: 14,
                                    fontWeight: FontWeight.w600,
                                  ),
                                ),
                                subtitle: Text(
                                  '${item.id}번 · ${item.available}대',
                                  style: const TextStyle(fontSize: 12),
                                ),
                                onTap: () {
                                  FocusScope.of(context).unfocus();
                                  vm.select(item);
                                },
                                trailing: TextButton(
                                  onPressed: () {
                                    FocusScope.of(context).unfocus();
                                    vm.select(item);
                                  },
                                  child: const Text('선택'),
                                ),
                              ),
                          ],
                        ),
                ),
              ),
            ),
        ],
      );
    },
  );
}

enum _MapSheetPart { map, sheet }

/// Lay out the sheet at its content height, then give the remaining area to
/// the map. Both sizes are resolved in the same layout pass.
class _MapSheetLayout extends MultiChildLayoutDelegate {
  _MapSheetLayout({required this.maxSheetHeight});
  final double maxSheetHeight;

  @override
  void performLayout(Size size) {
    final sheet = layoutChild(
      _MapSheetPart.sheet,
      BoxConstraints(
        minWidth: size.width,
        maxWidth: size.width,
        maxHeight: math.min(size.height, maxSheetHeight),
      ),
    );
    positionChild(_MapSheetPart.sheet, Offset(0, size.height - sheet.height));
    layoutChild(
      _MapSheetPart.map,
      BoxConstraints.tight(
        Size(size.width, math.max(0, size.height - sheet.height + 24)),
      ),
    );
    positionChild(_MapSheetPart.map, Offset.zero);
  }

  @override
  bool shouldRelayout(covariant _MapSheetLayout oldDelegate) =>
      oldDelegate.maxSheetHeight != maxSheetHeight;
}

class _StationSheet extends StatelessWidget {
  const _StationSheet({
    required this.vm,
    required this.station,
    required this.bottom,
  });
  final BikeViewModel vm;
  final BikeStation station;
  final double bottom;

  @override
  Widget build(BuildContext context) => Container(
    decoration: BoxDecoration(
      color: Colors.white,
      borderRadius: const BorderRadius.vertical(top: Radius.circular(22)),
      boxShadow: [
        BoxShadow(
          color: Colors.black.withValues(alpha: .10),
          blurRadius: 24,
          offset: const Offset(0, -4),
        ),
      ],
    ),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          margin: const EdgeInsets.only(top: 8, bottom: 3),
          width: 32,
          height: 4,
          decoration: BoxDecoration(
            color: const Color(0xffcdd3d7),
            borderRadius: BorderRadius.circular(4),
          ),
        ),
        Flexible(
          child: ListView(
            key: const PageStorageKey('station-sheet'),
            shrinkWrap: true,
            primary: false,
            padding: EdgeInsets.fromLTRB(18, 8, 18, bottom + 8),
            children: [
              _StationSummary(vm: vm, station: station),
              const Divider(height: 22, color: _border, thickness: .7),
              _PredictionControls(vm: vm),
            ],
          ),
        ),
      ],
    ),
  );
}

class _StationSummary extends StatelessWidget {
  const _StationSummary({required this.vm, required this.station});
  final BikeViewModel vm;
  final BikeStation station;

  @override
  Widget build(BuildContext context) {
    final forecast = vm.selectedForecast;
    final accent = forecast == null ? _muted : _stockColor(forecast.available);
    return Stack(
      children: [
        Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
              decoration: BoxDecoration(
                color: const Color(0xfff0f3f5),
                borderRadius: BorderRadius.circular(5),
              ),
              child: Text(
                '${station.id}번 대여소',
                style: const TextStyle(fontSize: 10, color: _muted),
              ),
            ),
            const SizedBox(height: 6),
            Padding(
              padding: const EdgeInsets.only(right: 40),
              child: Text(
                station.name,
                style: const TextStyle(
                  fontSize: 19,
                  fontWeight: FontWeight.w700,
                  height: 1.25,
                ),
              ),
            ),
            const SizedBox(height: 12),
            LayoutBuilder(
              builder: (context, constraints) {
                final availability = _ForecastAvailability(
                  vm: vm,
                  station: station,
                  accent: accent,
                );
                if (forecast == null || forecast.available >= 10) {
                  return availability;
                }
                // Keep the notice beside the count, moving it below on narrow
                // screens or with larger accessibility text.
                if (constraints.maxWidth < 330 ||
                    MediaQuery.textScalerOf(context).scale(11) > 14) {
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      availability,
                      const SizedBox(height: 12),
                      const _LowStockNotice(),
                    ],
                  );
                }
                return Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(flex: 5, child: availability),
                    const SizedBox(width: 12),
                    const Expanded(flex: 4, child: _LowStockNotice()),
                  ],
                );
              },
            ),
          ],
        ),
        Positioned(
          top: 0,
          right: 0,
          child: SizedBox(
            width: 34,
            height: 34,
            child: IconButton.outlined(
              padding: EdgeInsets.zero,
              style: IconButton.styleFrom(
                side: const BorderSide(color: _border),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(7),
                ),
              ),
              tooltip: vm.favorites.contains(station.id)
                  ? '즐겨찾기 해제'
                  : '즐겨찾기 추가',
              onPressed: vm.toggleFavorite,
              icon: Icon(
                vm.favorites.contains(station.id)
                    ? Icons.star_rounded
                    : Icons.star_border_rounded,
                color: _greenDark,
                size: 22,
              ),
            ),
          ),
        ),
      ],
    );
  }
}

class _ForecastAvailability extends StatelessWidget {
  const _ForecastAvailability({
    required this.vm,
    required this.station,
    required this.accent,
  });
  final BikeViewModel vm;
  final BikeStation station;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final forecast = vm.selectedForecast;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '${vm.hour}시간 후 예상 잔여 대수',
          key: const ValueKey('forecast-heading'),
          style: const TextStyle(
            fontSize: 11,
            color: _greenDark,
            fontWeight: FontWeight.w600,
          ),
        ),
        const SizedBox(height: 4),
        Semantics(
          liveRegion: true,
          label: '${vm.hour}시간 후 예상 잔여 대수',
          child: Row(
            children: [
              Text(
                forecast == null ? '—' : '${forecast.available}대',
                key: const ValueKey('forecast-count'),
                style: TextStyle(
                  fontSize: 42,
                  height: 1.1,
                  fontWeight: FontWeight.w700,
                  color: accent,
                  letterSpacing: -1.5,
                ),
              ),
              const SizedBox(width: 13),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 7,
                        vertical: 4,
                      ),
                      decoration: BoxDecoration(
                        color: accent.withValues(alpha: .12),
                        borderRadius: BorderRadius.circular(4),
                      ),
                      child: Text(
                        forecast != null
                            ? _forecastStockLabel(forecast.available)
                            : vm.loading
                            ? '예측 불러오는 중…'
                            : '예측 정보 없음',
                        style: TextStyle(
                          fontSize: 10,
                          color: accent,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '현재 ${station.available}대 · 예시 예측',
                      style: const TextStyle(fontSize: 11, color: _muted),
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

class _LowStockNotice extends StatelessWidget {
  const _LowStockNotice();

  @override
  Widget build(BuildContext context) => Semantics(
    key: const ValueKey('low-stock-notice'),
    liveRegion: true,
    child: Container(
      padding: const EdgeInsets.only(left: 10),
      decoration: BoxDecoration(
        border: Border(
          left: BorderSide(color: _amber.withValues(alpha: .65), width: 2),
        ),
      ),
      child: const Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '예상 잔여 대수가 적습니다.\n이용 시 유의해 주세요.',
            style: TextStyle(
              fontSize: 11,
              height: 1.45,
              fontWeight: FontWeight.w600,
              color: Color(0xff946019),
            ),
          ),
          SizedBox(height: 6),
          Text(
            '예측값은 실제 대여 가능 대수와 다를 수 있습니다.',
            style: TextStyle(fontSize: 10.5, height: 1.4, color: _muted),
          ),
        ],
      ),
    ),
  );
}

class _PredictionControls extends StatelessWidget {
  const _PredictionControls({required this.vm});
  final BikeViewModel vm;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const Text.rich(
        TextSpan(
          children: [
            TextSpan(
              text: '언제 이용하시나요? ',
              style: TextStyle(fontWeight: FontWeight.w700, color: _ink),
            ),
            TextSpan(
              text: '· 최대 48시간 잔여 대수 예측',
              style: TextStyle(color: _muted),
            ),
          ],
        ),
        style: TextStyle(fontSize: 12),
      ),
      const SizedBox(height: 10),
      Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Row(
          children: [
            const Icon(Icons.schedule_rounded, size: 23, color: _greenDark),
            const SizedBox(width: 10),
            Expanded(
              child: Wrap(
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 9,
                runSpacing: 3,
                children: [
                  Text(
                    '${vm.hour.toString().padLeft(2, '0')}시간 후',
                    key: const ValueKey('selected-hour'),
                    style: const TextStyle(
                      fontSize: 22,
                      fontWeight: FontWeight.w700,
                      color: _greenDark,
                    ),
                  ),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 8,
                      vertical: 4,
                    ),
                    decoration: BoxDecoration(
                      color: _greenSoft.withValues(alpha: .55),
                      borderRadius: BorderRadius.circular(5),
                    ),
                    child: Text(
                      _targetLabel(vm.hour),
                      style: const TextStyle(
                        fontSize: 11,
                        fontWeight: FontWeight.w500,
                        color: _greenDark,
                      ),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(width: 10),
            SizedBox(
              width: 34,
              height: 34,
              child: IconButton.outlined(
                tooltip: '예측 새로고침',
                onPressed: vm.loading ? null : vm.loadForecasts,
                padding: EdgeInsets.zero,
                style: IconButton.styleFrom(
                  foregroundColor: _greenDark,
                  disabledForegroundColor: _muted,
                  side: BorderSide(color: _green.withValues(alpha: .4)),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(7),
                  ),
                ),
                icon: Icon(
                  vm.loading
                      ? Icons.hourglass_empty_rounded
                      : Icons.refresh_rounded,
                  size: 22,
                ),
              ),
            ),
          ],
        ),
      ),
      SizedBox(
        height: 48,
        child: Row(
          children: [
            _StepButton(
              icon: Icons.remove,
              label: '1시간 줄이기',
              onTap: vm.hour > 1 ? () => vm.setHour(vm.hour - 1) : null,
            ),
            Expanded(
              child: SliderTheme(
                data: SliderTheme.of(context).copyWith(
                  trackHeight: 2,
                  activeTrackColor: _green,
                  inactiveTrackColor: _border,
                  thumbColor: _green,
                  thumbShape: const RoundSliderThumbShape(
                    enabledThumbRadius: 8,
                  ),
                  overlayShape: const RoundSliderOverlayShape(
                    overlayRadius: 14,
                  ),
                  activeTickMarkColor: _greenDark,
                  inactiveTickMarkColor: _border,
                  tickMarkShape: const _HourTickMarkShape(),
                ),
                child: Slider(
                  value: vm.hour.toDouble(),
                  min: 1,
                  max: 48,
                  divisions: 47,
                  semanticFormatterCallback: (value) => '${value.round()}시간 후',
                  onChanged: (value) => vm.setHour(value.round()),
                ),
              ),
            ),
            _StepButton(
              icon: Icons.add,
              label: '1시간 늘리기',
              onTap: vm.hour < 48 ? () => vm.setHour(vm.hour + 1) : null,
            ),
          ],
        ),
      ),
      if (vm.forecastError != null)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Text(
            vm.forecastError!,
            style: const TextStyle(color: _red, fontSize: 12),
          ),
        ),
      Center(
        child: TextButton.icon(
          onPressed: () => vm.openTab(1),
          style: TextButton.styleFrom(
            foregroundColor: _greenDark,
            minimumSize: const Size(0, 35),
            padding: const EdgeInsets.symmetric(horizontal: 8),
          ),
          icon: const Icon(Icons.show_chart, size: 17),
          label: const Text(
            '시간별 예측표 조회',
            style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600),
          ),
        ),
      ),
    ],
  );
}

class _HourTickMarkShape extends SliderTickMarkShape {
  const _HourTickMarkShape();

  @override
  Size getPreferredSize({
    required SliderThemeData sliderTheme,
    required bool isEnabled,
  }) => const Size(1, 8);

  @override
  void paint(
    PaintingContext context,
    Offset center, {
    required RenderBox parentBox,
    required SliderThemeData sliderTheme,
    required Animation<double> enableAnimation,
    required Offset thumbCenter,
    required bool isEnabled,
    required TextDirection textDirection,
  }) {
    final active = textDirection == TextDirection.ltr
        ? center.dx <= thumbCenter.dx
        : center.dx >= thumbCenter.dx;
    final color = active
        ? sliderTheme.activeTickMarkColor!
        : sliderTheme.inactiveTickMarkColor!;
    context.canvas.drawLine(
      center - const Offset(0, 4),
      center + const Offset(0, 4),
      Paint()
        ..color = color.withValues(alpha: enableAnimation.value)
        ..strokeWidth = 1,
    );
  }
}

class _StepButton extends StatelessWidget {
  const _StepButton({
    required this.icon,
    required this.label,
    required this.onTap,
  });
  final IconData icon;
  final String label;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) => SizedBox(
    width: 40,
    height: 44,
    child: IconButton(
      tooltip: label,
      onPressed: onTap,
      padding: EdgeInsets.zero,
      icon: Container(
        width: 28,
        height: 28,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          border: Border.all(color: _border),
        ),
        child: Icon(icon, size: 17, color: onTap == null ? _border : _muted),
      ),
    ),
  );
}

String _targetLabel(int hours) {
  final now = DateTime.now().toUtc().add(const Duration(hours: 9));
  final target = DateTime.utc(
    now.year,
    now.month,
    now.day,
    now.hour,
  ).add(Duration(hours: hours));
  return '${target.month}월 ${target.day}일 ${target.hour.toString().padLeft(2, '0')}:00';
}

class _ForecastPage extends StatelessWidget {
  const _ForecastPage({required this.vm, required this.station});
  final BikeViewModel vm;
  final BikeStation station;

  @override
  Widget build(BuildContext context) {
    final points =
        vm.forecasts.where((p) => p.hour >= 1 && p.hour <= 48).toList()
          ..sort((a, b) => a.hour.compareTo(b.hour));
    final maxCount = math.max(
      25,
      points.fold<int>(1, (value, p) => math.max(value, p.available)),
    );
    return ListView(
      key: const PageStorageKey('forecast'),
      padding: const EdgeInsets.fromLTRB(16, 6, 16, 20),
      children: [
        _Panel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '${station.name} 예측표',
                style: const TextStyle(
                  fontSize: 19,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                '${station.id}번 대여소 · 앞으로 48시간 · 1시간 간격',
                style: const TextStyle(fontSize: 12, color: _muted),
              ),
              const SizedBox(height: 22),
              if (vm.loading)
                const SizedBox(
                  height: 170,
                  child: Center(
                    child: CircularProgressIndicator(color: _green),
                  ),
                )
              else if (vm.forecastError != null)
                TextButton(
                  onPressed: vm.loadForecasts,
                  child: Text('${vm.forecastError} 다시 시도'),
                )
              else if (points.isNotEmpty) ...[
                SizedBox(
                  height: 172,
                  width: double.infinity,
                  child: CustomPaint(
                    painter: _ForecastPainter(points, highlighted: true),
                  ),
                ),
                const SizedBox(height: 10),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    for (final hour in [1, 12, 24, 36, 48])
                      Text(
                        '$hour시간 후',
                        style: const TextStyle(fontSize: 10, color: _muted),
                      ),
                  ],
                ),
              ],
            ],
          ),
        ),
        const SizedBox(height: 14),
        if (points.isNotEmpty)
          _Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  '시간별 예상 잔여 대수',
                  style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 8),
                for (final point in points)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 12),
                    child: Row(
                      children: [
                        SizedBox(
                          width: 104,
                          child: Text(
                            '${point.hour}시간 후 (${_forecastClock(point.hour)})',
                            style: const TextStyle(fontSize: 11),
                          ),
                        ),
                        Expanded(
                          child: ClipRRect(
                            borderRadius: BorderRadius.circular(5),
                            child: LinearProgressIndicator(
                              minHeight: 7,
                              value: (point.available / maxCount).clamp(0, 1),
                              color: _stockColor(point.available),
                              backgroundColor: const Color(0xffe5e8ed),
                            ),
                          ),
                        ),
                        const SizedBox(width: 12),
                        SizedBox(
                          width: 34,
                          child: Text(
                            '${point.available}대',
                            textAlign: TextAlign.right,
                            style: const TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w700,
                            ),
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

String _forecastClock(int hours) {
  final target = DateTime.now().toUtc().add(Duration(hours: hours + 9));
  return '${target.hour.toString().padLeft(2, '0')}:00';
}

class _FavoritesPage extends StatelessWidget {
  const _FavoritesPage({required this.vm});
  final BikeViewModel vm;

  @override
  Widget build(BuildContext context) {
    final stations = vm.favoriteStations;
    return ListView(
      key: const PageStorageKey('favorites'),
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 20),
      children: [
        const Text(
          '즐겨찾기 대여소',
          style: TextStyle(fontSize: 21, fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 4),
        const Text(
          '자주 찾는 대여소의 48시간 예측 현황',
          style: TextStyle(fontSize: 12, color: _muted),
        ),
        const SizedBox(height: 16),
        if (stations.isEmpty)
          const _Panel(
            child: Padding(
              padding: EdgeInsets.symmetric(vertical: 20),
              child: Text(
                '지도에서 별을 눌러 대여소를 추가하세요.',
                style: TextStyle(fontSize: 13, color: _muted),
              ),
            ),
          )
        else
          for (final station in stations) ...[
            _Panel(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              station.name,
                              style: const TextStyle(
                                fontSize: 16,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                            const SizedBox(height: 4),
                            Text(
                              '${station.id}번',
                              style: const TextStyle(
                                fontSize: 12,
                                color: _muted,
                              ),
                            ),
                          ],
                        ),
                      ),
                      const Icon(Icons.star_rounded, size: 23, color: _amber),
                    ],
                  ),
                  const SizedBox(height: 15),
                  Row(
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text.rich(
                              TextSpan(
                                children: [
                                  const TextSpan(
                                    text: '현재 ',
                                    style: TextStyle(
                                      fontSize: 11,
                                      color: _muted,
                                    ),
                                  ),
                                  TextSpan(
                                    text: '${station.available}대',
                                    style: TextStyle(
                                      fontSize: 20,
                                      fontWeight: FontWeight.w700,
                                      color: _stockColor(station.available),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            const SizedBox(height: 4),
                            if (vm.forecastCache[station.id] case final data?)
                              Text(
                                '2시간 후: ${data.length >= 2 ? '${data[1].available}대' : '예측 없음'}',
                                style: const TextStyle(
                                  fontSize: 11,
                                  color: _muted,
                                ),
                              )
                            else
                              Text(
                                vm.favoriteErrors.contains(station.id)
                                    ? '예측을 불러오지 못했습니다.'
                                    : '예측을 불러오는 중…',
                                style: const TextStyle(
                                  fontSize: 11,
                                  color: _muted,
                                ),
                              ),
                          ],
                        ),
                      ),
                      if (vm.forecastCache[station.id] case final data?)
                        SizedBox(
                          width: 110,
                          height: 45,
                          child: CustomPaint(
                            painter: _ForecastPainter(
                              data.take(12).toList(),
                              showGrid: false,
                              color: _stockColor(station.available),
                            ),
                          ),
                        ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  SizedBox(
                    width: double.infinity,
                    height: 34,
                    child: OutlinedButton(
                      style: OutlinedButton.styleFrom(
                        foregroundColor: _ink,
                        side: const BorderSide(color: _border),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(7),
                        ),
                      ),
                      onPressed: () {
                        vm.select(station);
                        vm.openTab(1);
                      },
                      child: const Text(
                        '예측 보기',
                        style: TextStyle(fontSize: 12),
                      ),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 12),
          ],
      ],
    );
  }
}

class _Panel extends StatelessWidget {
  const _Panel({required this.child});
  final Widget child;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(15),
    decoration: BoxDecoration(
      color: Colors.white,
      border: Border.all(color: _border, width: .8),
      borderRadius: BorderRadius.circular(13),
      boxShadow: const [
        BoxShadow(
          color: Color(0x08000000),
          blurRadius: 4,
          offset: Offset(0, 2),
        ),
      ],
    ),
    child: child,
  );
}

class _MapBadge extends StatelessWidget {
  const _MapBadge({required this.child});
  final Widget child;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
    decoration: BoxDecoration(
      color: Colors.white.withValues(alpha: .96),
      borderRadius: BorderRadius.circular(20),
      boxShadow: const [
        BoxShadow(
          color: Color(0x15000000),
          blurRadius: 6,
          offset: Offset(0, 2),
        ),
      ],
    ),
    child: child,
  );
}

class _ForecastPainter extends CustomPainter {
  const _ForecastPainter(
    this.points, {
    this.highlighted = false,
    this.showGrid = true,
    this.color = _green,
  });
  final List<BikeForecast> points;
  final bool highlighted;
  final bool showGrid;
  final Color color;
  @override
  void paint(Canvas canvas, Size size) {
    if (points.length < 2) return;
    final grid = Paint()
      ..color = _border
      ..strokeWidth = .8;
    for (var row = 0; showGrid && row <= 5; row++) {
      final y = row * size.height / 5;
      for (var x = 0.0; x < size.width; x += 8) {
        canvas.drawLine(
          Offset(x, y),
          Offset(math.min(x + 4, size.width), y),
          grid,
        );
      }
    }
    final maximum = math.max(
      25,
      points.fold<int>(1, (value, p) => math.max(value, p.available)),
    );
    final offsets = [
      for (var i = 0; i < points.length; i++)
        Offset(
          i * size.width / (points.length - 1),
          size.height - points[i].available / maximum * size.height * .85 - 8,
        ),
    ];
    final line = Path()..moveTo(offsets.first.dx, offsets.first.dy);
    for (var i = 1; i < offsets.length; i++) {
      final previous = offsets[i - 1];
      final current = offsets[i];
      final mid = (previous.dx + current.dx) / 2;
      line.cubicTo(mid, previous.dy, mid, current.dy, current.dx, current.dy);
    }
    final fill = Path.from(line)
      ..lineTo(size.width, size.height)
      ..lineTo(0, size.height)
      ..close();
    canvas.drawPath(
      fill,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [color.withValues(alpha: .26), color.withValues(alpha: .01)],
        ).createShader(Offset.zero & size),
    );
    canvas.drawPath(
      line,
      Paint()
        ..color = color
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.2,
    );
    if (highlighted) {
      final index = (points.length ~/ 2 - 1).clamp(0, points.length - 1);
      final point = offsets[index];
      for (var y = point.dy; y < size.height; y += 6) {
        canvas.drawLine(
          Offset(point.dx, y),
          Offset(point.dx, math.min(y + 3, size.height)),
          grid,
        );
      }
      canvas.drawCircle(
        point,
        8,
        Paint()..color = _green.withValues(alpha: .14),
      );
      canvas.drawCircle(point, 5, Paint()..color = Colors.white);
      canvas.drawCircle(point, 3.3, Paint()..color = _green);
      final text = TextPainter(
        text: TextSpan(
          text: '${points[index].hour}시간 후 · ${points[index].available}대',
          style: const TextStyle(fontSize: 10, color: _ink),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      final x = (point.dx - text.width / 2).clamp(
        6.0,
        math.max(6.0, size.width - text.width - 6),
      );
      final double y = math.max(0.0, point.dy - 34.0);
      final box = RRect.fromRectAndRadius(
        Rect.fromLTWH(x - 6, y, text.width + 12, 22),
        const Radius.circular(5),
      );
      canvas.drawRRect(box, Paint()..color = Colors.white);
      canvas.drawRRect(
        box,
        Paint()
          ..color = _border
          ..style = PaintingStyle.stroke
          ..strokeWidth = .7,
      );
      text.paint(canvas, Offset(x.toDouble(), y + 4));
    }
  }

  @override
  bool shouldRepaint(covariant _ForecastPainter oldDelegate) =>
      oldDelegate.points != points ||
      oldDelegate.highlighted != highlighted ||
      oldDelegate.showGrid != showGrid ||
      oldDelegate.color != color;
}
