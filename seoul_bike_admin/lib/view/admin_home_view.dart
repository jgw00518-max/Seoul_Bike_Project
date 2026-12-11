import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:get/get.dart';
import 'package:seoul_bike_client/seoul_bike_client.dart';

import '../vm/admin_view_model.dart';

const _green = Color(0xff087c58);
const _ink = Color(0xff18312b);
const _muted = Color(0xff647970);

/// 시안의 운영현황·점검관리·재배치 탭과 입력 폼을 표시합니다.
class AdminHomeView extends StatefulWidget {
  const AdminHomeView({super.key});

  @override
  State<AdminHomeView> createState() => _AdminHomeViewState();
}

class _AdminHomeViewState extends State<AdminHomeView> {
  final _note = TextEditingController();
  final _quantity = TextEditingController(text: '8');
  final _worker = TextEditingController();
  DateTime? _start;
  DateTime? _end;

  @override
  void dispose() {
    _note.dispose();
    _quantity.dispose();
    _worker.dispose();
    super.dispose();
  }

  void _message(String text) => ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(text)));

  Future<void> _pickDateTime(bool start) async {
    final now = DateTime.now();
    final initial = (start ? _start : _end) ?? _start ?? now;
    final date = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(now.year - 5),
      lastDate: DateTime(now.year + 5, 12, 31),
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(initial),
    );
    if (time == null || !mounted) return;
    final value = DateTime(
      date.year,
      date.month,
      date.day,
      time.hour,
      time.minute,
    );
    setState(() {
      if (start) {
        _start = value;
      } else {
        _end = value;
      }
    });
  }

  @override
  Widget build(BuildContext context) => GetBuilder<AdminViewModel>(
    builder: (vm) => Scaffold(
      appBar: AppBar(
        backgroundColor: Colors.white,
        title: const Text(
          '따릉이 운영관리',
          style: TextStyle(fontWeight: FontWeight.w800, color: _ink),
        ),
        actions: [
          if (vm.isSnapshot)
            const Padding(
              padding: EdgeInsets.only(right: 4),
              child: _Tag('기록 재생'),
            ),
          IconButton(
            tooltip: '운영 현황 새로고침',
            onPressed: vm.loadingStations || vm.loadingRisk
                ? null
                : vm.refreshDashboard,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 540),
            child: ListView(
              key: ValueKey(vm.tab),
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
              children: switch (vm.tab) {
                1 => _maintenance(vm),
                2 => _dispatch(vm),
                _ => _dashboard(vm),
              },
            ),
          ),
        ),
      ),
      bottomNavigationBar: NavigationBar(
        backgroundColor: Colors.white,
        selectedIndex: vm.tab,
        onDestinationSelected: vm.openTab,
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.dashboard_outlined),
            label: '운영현황',
          ),
          NavigationDestination(icon: Icon(Icons.schedule), label: '점검관리'),
          NavigationDestination(icon: Icon(Icons.swap_horiz), label: '재배치'),
        ],
      ),
    ),
  );

  List<Widget> _dashboard(AdminViewModel vm) => [
    Row(
      children: [
        const Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '대여소 관제센터',
                style: TextStyle(
                  fontSize: 22,
                  fontWeight: FontWeight.bold,
                  color: _ink,
                ),
              ),
            ],
          ),
        ),
        _Tag(vm.schedulerLabel),
      ],
    ),
    if (vm.loadingStations) const LinearProgressIndicator(),
    if (vm.stationError case final error?) _Caption(error),
    const SizedBox(height: 14),
    Row(
      children: [
        Expanded(child: _Metric('등록 대여소', '${vm.stations.length}곳')),
        const SizedBox(width: 10),
        Expanded(
          child: _Metric(
            '고갈 위험',
            vm.riskForecasts == 0
                ? (vm.loadingStations || vm.loadingRisk ? '조회 중' : '조회 불가')
                : '${vm.atRisk}/${vm.riskForecasts}곳',
            warning: vm.atRisk > 0,
          ),
        ),
      ],
    ),
    const SizedBox(height: 10),
    Row(
      children: [
        Expanded(
          child: _Metric(
            vm.reportedCount < vm.stations.length ? '조회된 보유량' : '현재 보유량',
            vm.reportedCount == 0 ? '—' : '${vm.totalStock}대',
          ),
        ),
        const SizedBox(width: 10),
        Expanded(child: _Metric('미완료 지시', '${vm.pending}건')),
      ],
    ),
    _Panel('데이터 수집', [
      ..._collectionRows(vm),
      _secondary('점검 및 수집 관리', () => vm.openTab(1)),
    ]),
    _Panel('48시간 내 고갈 위험 경고', [
      for (final station in vm.stations) _risk(vm, station),
      const _Caption('경고 기준 · 다음 1시간 예상 순대여량과 여유 3대 · 이용 이력 부족 시 3대 이하'),
    ]),
  ];

  List<Widget> _collectionRows(AdminViewModel vm) => [
    for (final (label, status) in [
      ('기상 정보', vm.collectionLabel('integrated', 'weather_air_forecast')),
      ('대여 / 반납 정보', vm.collectionLabel('integrated', 'bike_hourly_history')),
      ('자전거 보유량', vm.collectionLabel('stock')),
    ])
      _Record([
        Row(
          children: [
            Expanded(child: Text(label)),
            _Tag(status, warning: status == '오류' || status == '일부 누락'),
          ],
        ),
      ]),
  ];

  Widget _risk(AdminViewModel vm, BikeStation station) {
    final point = vm.depletion(station);
    final hasForecast = vm.hasForecast(station.id);
    final status = point != null
        ? '위험'
        : hasForecast
        ? '안정'
        : vm.loadingRisk
        ? '예측 조회 중'
        : '예측 불가';
    return _Record([
      Row(
        children: [
          Expanded(
            child: Text(
              station.name,
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
          ),
          _Tag(status, warning: point != null),
        ],
      ),
      _Caption('관측 재고 · ${station.availableLabel}'),
      if (point != null) ...[
        _Caption(
          point.isCurrent
              ? '현재 재고 ${point.stock.round()}대'
              : '${seoulTimeLabel(point.at)} (KST) · 예상 ${point.stock.round()}대',
        ),
        _Caption(
          point.usesDemand
              ? '다음 1시간 필요 ${point.requiredStock}대${point.ratioLabel}'
              : '기본 기준 · 3대 이하',
        ),
        _secondary('보충 지시', () => vm.openDispatch(station)),
      ],
    ]);
  }

  List<Widget> _maintenance(AdminViewModel vm) => [
    _Panel('점검 일정 등록', [
      _dateField('점검 시작', _start, () => _pickDateTime(true)),
      _dateField('점검 종료', _end, () => _pickDateTime(false)),
      const SizedBox(height: 12),
      TextField(
        controller: _note,
        minLines: 2,
        maxLines: 3,
        decoration: const InputDecoration(
          labelText: '점검 내용',
          hintText: '서버 점검 등',
        ),
      ),
      _primary('일정 등록', () {
        final error = vm.addPlan(_start, _end, _note.text);
        if (error != null) {
          _message(error);
          return;
        }
        _note.clear();
        setState(() {
          _start = null;
          _end = null;
        });
        _message('점검 일정을 이 앱에 등록했습니다.');
      }),
    ]),
    _Panel('수집 상태', [
      ..._collectionRows(vm),
      if (!vm.loadingCollection) _secondary('수집 현황 새로고침', vm.loadCollection),
    ]),
    _Panel('등록된 점검 일정', [
      if (vm.plans.isEmpty) const _Empty('등록된 일정 없음'),
      for (final plan in vm.plans)
        _Record([
          Text(
            plan.note.isEmpty ? '정기 점검' : plan.note,
            style: const TextStyle(fontWeight: FontWeight.bold),
          ),
          _Caption('${_date(plan.start)} ~ ${_date(plan.end)}'),
          _Caption(
            '점검 ${(plan.end.difference(plan.start).inMinutes / 60).toStringAsFixed(2)}시간 · 복구 여부 확인 필요',
          ),
        ]),
    ]),
  ];

  List<Widget> _dispatch(AdminViewModel vm) => [
    _Panel('자전거 재배치 지시', [
      if (vm.stations.length < 2)
        const _Caption('재배치에 필요한 대여소를 불러오면 지시를 등록할 수 있습니다.')
      else ...[
        _stationField('보충 대상 대여소', vm, vm.destinationId, vm.setDestination),
        const SizedBox(height: 12),
        _stationField('공급 대여소', vm, vm.sourceId, vm.setSource),
        const Padding(
          padding: EdgeInsets.symmetric(vertical: 10),
          child: _Caption('공급소 안전 재고는 5대입니다.'),
        ),
        TextField(
          controller: _quantity,
          keyboardType: TextInputType.number,
          inputFormatters: [FilteringTextInputFormatter.digitsOnly],
          decoration: const InputDecoration(labelText: '이동 수량'),
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _worker,
          decoration: const InputDecoration(
            labelText: '담당자',
            hintText: '담당자 이름',
          ),
        ),
        _primary('재배치 지시 등록', () {
          final error = vm.dispatch(int.tryParse(_quantity.text), _worker.text);
          _message(error ?? '재배치 지시를 이 앱에 등록했습니다.');
          if (error == null) _worker.clear();
        }),
      ],
    ]),
    _Panel('지시 내역', [
      if (vm.orders.isEmpty) const _Empty('등록된 지시 없음'),
      for (final order in vm.orders)
        _Record([
          Row(
            children: [
              Expanded(
                child: Text(
                  '${order.quantity}대 이동',
                  style: const TextStyle(fontWeight: FontWeight.bold),
                ),
              ),
              _Tag(order.done ? '완료' : '대기'),
            ],
          ),
          _Caption('${order.source.name} → ${order.destination.name}'),
          _Caption('담당 · ${order.worker}'),
          if (!order.done) _secondary('완료 처리', () => vm.complete(order)),
        ]),
    ]),
  ];

  Widget _stationField(
    String label,
    AdminViewModel vm,
    int? value,
    ValueChanged<int> change,
  ) => DropdownButtonFormField<int>(
    key: ValueKey((label, value)),
    initialValue: value,
    isExpanded: true,
    decoration: InputDecoration(labelText: label),
    items: [
      for (final station in vm.stations)
        DropdownMenuItem(
          value: station.id,
          child: Text(
            '${station.name} (${station.availableLabel})',
            overflow: TextOverflow.ellipsis,
          ),
        ),
    ],
    onChanged: (next) {
      if (next != null) change(next);
    },
  );

  Widget _dateField(String label, DateTime? stamp, VoidCallback action) =>
      Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: OutlinedButton.icon(
          onPressed: action,
          icon: const Icon(Icons.calendar_month_outlined),
          label: Text(stamp == null ? label : '$label · ${_date(stamp)}'),
        ),
      );
}

String _date(DateTime stamp) {
  String two(int value) => value.toString().padLeft(2, '0');
  return '${stamp.year}-${two(stamp.month)}-${two(stamp.day)} ${two(stamp.hour)}:${two(stamp.minute)}';
}

Widget _primary(String title, VoidCallback action) => Padding(
  padding: const EdgeInsets.only(top: 12),
  child: SizedBox(
    width: double.infinity,
    child: FilledButton(onPressed: action, child: Text(title)),
  ),
);

Widget _secondary(String title, VoidCallback action) => Padding(
  padding: const EdgeInsets.only(top: 8),
  child: SizedBox(
    width: double.infinity,
    child: FilledButton.tonal(onPressed: action, child: Text(title)),
  ),
);

class _Panel extends StatelessWidget {
  const _Panel(this.title, this.children);
  final String title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) => Container(
    margin: const EdgeInsets.only(top: 12),
    padding: const EdgeInsets.all(16),
    decoration: BoxDecoration(
      color: Colors.white,
      borderRadius: BorderRadius.circular(17),
      border: Border.all(color: const Color(0xffe1e9e4)),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          title,
          style: const TextStyle(
            fontSize: 16,
            fontWeight: FontWeight.w800,
            color: _ink,
          ),
        ),
        const SizedBox(height: 10),
        ...children,
      ],
    ),
  );
}

class _Record extends StatelessWidget {
  const _Record(this.children);
  final List<Widget> children;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(vertical: 9),
    decoration: const BoxDecoration(
      border: Border(bottom: BorderSide(color: Color(0xffe1e9e4))),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: children,
    ),
  );
}

class _Caption extends StatelessWidget {
  const _Caption(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Text(
    text,
    style: const TextStyle(color: _muted, fontSize: 12, height: 1.5),
  );
}

class _Tag extends StatelessWidget {
  const _Tag(this.text, {this.warning = false});
  final String text;
  final bool warning;

  @override
  Widget build(BuildContext context) => DecoratedBox(
    decoration: BoxDecoration(
      color: warning ? const Color(0xffffeee6) : const Color(0xffe0f5e9),
      borderRadius: BorderRadius.circular(20),
    ),
    child: Padding(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
      child: Text(
        text,
        style: TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.bold,
          color: warning ? const Color(0xffa6472d) : _green,
        ),
      ),
    ),
  );
}

class _Metric extends StatelessWidget {
  const _Metric(this.label, this.value, {this.warning = false});
  final String label;
  final String value;
  final bool warning;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(13),
    decoration: BoxDecoration(
      color: Colors.white,
      border: Border.all(color: const Color(0xffe1e9e4)),
      borderRadius: BorderRadius.circular(14),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _Caption(label),
        Text(
          value,
          style: TextStyle(
            fontSize: 24,
            fontWeight: FontWeight.bold,
            color: warning ? const Color(0xffa65720) : _ink,
          ),
        ),
      ],
    ),
  );
}

class _Empty extends StatelessWidget {
  const _Empty(this.label);
  final String label;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 12),
    child: Center(child: _Caption(label)),
  );
}
