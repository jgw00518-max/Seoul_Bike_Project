/// 운영 현황과 재배치 입력에 쓰는 예시 대여소입니다.
class AdminStation {
  const AdminStation(this.id, this.name, this.stock, this.capacity);
  final int id;
  final String name;
  final int stock;
  final int capacity;
}

/// 시안에서 선택할 수 있는 데이터 수집 상태입니다.
enum CollectionStatus { normal, fallback, blocked }

/// 등록된 점검 일정입니다.
class MaintenancePlan {
  const MaintenancePlan(this.start, this.end, this.note);
  final DateTime start;
  final DateTime end;
  final String note;
}

/// 담당자에게 배정된 재배치 지시입니다.
class DispatchOrder {
  DispatchOrder(this.source, this.destination, this.quantity, this.worker);
  final AdminStation source;
  final AdminStation destination;
  final int quantity;
  final String worker;
  bool done = false;
}
