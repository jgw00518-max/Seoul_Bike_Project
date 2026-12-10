import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';

import '../../model/bike_models.dart';

const _green = Color(0xff258b70);
const _amber = Color(0xffe8ad24);
const _red = Color(0xffd94c4c);

/// 실제 지도와 대여소 마커가 같은 WGS84 좌표계를 사용합니다.
class StationMap extends StatefulWidget {
  const StationMap({
    super.key,
    required this.stations,
    required this.selected,
    required this.onSelect,
    this.tileProvider,
  });

  final List<BikeStation> stations;
  final int selected;
  final ValueChanged<BikeStation> onSelect;
  final TileProvider? tileProvider;

  @override
  State<StationMap> createState() => _StationMapState();
}

class _StationMapState extends State<StationMap> {
  final _controller = MapController();
  late TileProvider _tiles;
  bool _ready = false;
  bool _wasVisible = false;
  bool _tileError = false;
  int _tileVersion = 0;

  @override
  void initState() {
    super.initState();
    _tiles = widget.tileProvider ?? NetworkTileProvider();
  }

  LatLng _point(BikeStation station) =>
      LatLng(station.latitude, station.longitude);

  CameraFit _fit(double top) => CameraFit.bounds(
    bounds: LatLngBounds.fromPoints(widget.stations.map(_point).toList()),
    padding: EdgeInsets.fromLTRB(35, top + 175, 35, 66),
    maxZoom: 16,
  );

  @override
  void didUpdateWidget(covariant StationMap oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.selected != widget.selected && _ready) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted || !_ready) return;
        final station = widget.stations
            .where((s) => s.id == widget.selected)
            .firstOrNull;
        if (station != null) {
          _controller.move(_point(station), _controller.camera.zoom);
        }
      });
    }
  }

  void _onTileError() {
    if (_tileError) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && !_tileError) setState(() => _tileError = true);
    });
  }

  void _retry() => setState(() {
    _tileError = false;
    _tiles = widget.tileProvider ?? NetworkTileProvider();
    _tileVersion++;
  });

  @override
  void dispose() {
    if (!_wasVisible) _tiles.dispose();
    _controller.dispose();
    // TileLayer disposes its tile provider.
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      // The keyboard can reduce the map to almost zero height behind the panel.
      if (constraints.maxHeight < 220 || widget.stations.isEmpty) {
        if (_wasVisible) _tiles = widget.tileProvider ?? NetworkTileProvider();
        _wasVisible = false;
        _ready = false;
        return const ColoredBox(color: Color(0xffeef2ee));
      }
      _wasVisible = true;
      final top = MediaQuery.paddingOf(context).top;
      return Stack(
        fit: StackFit.expand,
        children: [
          FlutterMap(
            mapController: _controller,
            options: MapOptions(
              initialCameraFit: _fit(top),
              minZoom: 11,
              maxZoom: 19,
              backgroundColor: const Color(0xffeef2ee),
              interactionOptions: const InteractionOptions(
                flags: InteractiveFlag.all & ~InteractiveFlag.rotate,
              ),
              onMapReady: () => _ready = true,
            ),
            children: [
              TileLayer(
                key: ValueKey(_tileVersion),
                urlTemplate: const String.fromEnvironment(
                  'MAP_TILE_URL',
                  defaultValue:
                      'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
                ),
                userAgentPackageName: 'com.example.seoul_bike',
                tileProvider: _tiles,
                maxNativeZoom: 19,
                retinaMode: MediaQuery.devicePixelRatioOf(context) > 1,
                tileBuilder: (context, tile, _) => ColorFiltered(
                  colorFilter: const ColorFilter.mode(
                    Color(0x22ffffff),
                    BlendMode.srcATop,
                  ),
                  child: tile,
                ),
                // Request only visible tiles, keeping the provider's disk cache.
                panBuffer: 0,
                errorTileCallback: (_, _, _) => _onTileError(),
              ),
              MarkerLayer(
                markers: [
                  for (final station in [
                    ...widget.stations.where((s) => s.id != widget.selected),
                    ...widget.stations.where((s) => s.id == widget.selected),
                  ])
                    Marker(
                      point: _point(station),
                      width: station.id == widget.selected ? 48 : 30,
                      height: station.id == widget.selected ? 48 : 30,
                      child: _StationMarker(
                        station: station,
                        selected: station.id == widget.selected,
                        onTap: () => widget.onSelect(station),
                      ),
                    ),
                ],
              ),
            ],
          ),
          Positioned(
            left: 12,
            bottom: 35,
            child: Material(
              color: Colors.white,
              elevation: 2,
              borderRadius: BorderRadius.circular(9),
              child: IconButton(
                tooltip: '대여소 전체 보기',
                onPressed: () => _controller.fitCamera(_fit(top)),
                icon: const Icon(
                  Icons.center_focus_strong,
                  size: 20,
                  color: _green,
                ),
                constraints: const BoxConstraints.tightFor(
                  width: 36,
                  height: 36,
                ),
                padding: EdgeInsets.zero,
              ),
            ),
          ),
          // The bottom 24 pixels of the map are covered by the station panel.
          const Positioned(
            right: 6,
            bottom: 32,
            child: ColoredBox(
              color: Color(0xe6ffffff),
              child: Padding(
                padding: EdgeInsets.symmetric(horizontal: 4, vertical: 2),
                child: Text(
                  '© OpenStreetMap contributors',
                  style: TextStyle(fontSize: 9, color: Color(0xff47545c)),
                ),
              ),
            ),
          ),
          if (_tileError)
            Positioned(
              top: top + 135,
              left: 16,
              right: 16,
              child: Material(
                color: Colors.white,
                elevation: 2,
                borderRadius: BorderRadius.circular(9),
                child: Padding(
                  padding: const EdgeInsets.only(left: 12),
                  child: Row(
                    children: [
                      const Expanded(
                        child: Text(
                          '지도 연결을 확인해 주세요.',
                          style: TextStyle(fontSize: 12),
                        ),
                      ),
                      TextButton(onPressed: _retry, child: const Text('다시 시도')),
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

class _StationMarker extends StatelessWidget {
  const _StationMarker({
    required this.station,
    required this.selected,
    required this.onTap,
  });
  final BikeStation station;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final color = station.available >= 10
        ? _green
        : (station.available >= 4 ? _amber : _red);
    return Semantics(
      label: '${station.name}, ${station.available}대',
      button: true,
      selected: selected,
      child: Tooltip(
        message: station.name,
        child: GestureDetector(
          onTap: onTap,
          child: Container(
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: selected ? _green : Colors.white,
              borderRadius: BorderRadius.circular(selected ? 24 : 13),
              border: Border.all(
                color: selected ? Colors.white : color.withValues(alpha: .25),
                width: 1.5,
              ),
              boxShadow: [
                BoxShadow(
                  color: selected
                      ? _green.withValues(alpha: .3)
                      : const Color(0x22000000),
                  blurRadius: selected ? 13 : 4,
                  spreadRadius: selected ? 5 : 0,
                  offset: const Offset(0, 2),
                ),
              ],
            ),
            child: Text(
              '${station.available}대',
              style: TextStyle(
                fontSize: selected ? 13 : 10,
                fontWeight: FontWeight.w700,
                color: selected ? Colors.white : color,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
