import 'package:seoul_bike_client/seoul_bike_client.dart';

class MaintenancePlan {
  const MaintenancePlan(this.start, this.end, this.note);
  final DateTime start;
  final DateTime end;
  final String note;
}

class DispatchOrder {
  DispatchOrder(this.source, this.destination, this.quantity, this.worker);
  final BikeStation source;
  final BikeStation destination;
  final int quantity;
  final String worker;
  bool done = false;
}
