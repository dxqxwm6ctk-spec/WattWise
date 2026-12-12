// The real lab while the PZEM gives no answer: the state has sensors but every meter value is null.
// Every tab must still draw without throwing (a crash shows as a grey/red screen on the phone).

import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:wattwise_app/api.dart';
import 'package:wattwise_app/screens/bill_screen.dart';
import 'package:wattwise_app/screens/devices_screen.dart';
import 'package:wattwise_app/screens/home_screen.dart';
import 'package:wattwise_app/screens/safety_screen.dart';

void main() {
  final st = jsonDecode(File('test/fixtures/lab_state_no_meter.json').readAsStringSync()) as Map<String, dynamic>;
  final api = WattWiseApi(baseUrl: 'http://127.0.0.1:1', site: 'lab');
  Future<void> run(Future<void> Function() f) async {}

  Future<void> show(WidgetTester t, Widget w) async {
    await t.pumpWidget(MaterialApp(
      home: Directionality(textDirection: TextDirection.rtl, child: Scaffold(body: SingleChildScrollView(child: w))),
    ));
    await t.pump(const Duration(milliseconds: 100));
    expect(t.takeException(), isNull);
  }

  testWidgets('home tab', (t) => show(t, HomeScreen(st: st, api: api, run: run, onApprove: (_) async {}, onReject: (_) async {})));
  testWidgets('devices tab', (t) => show(t, DevicesScreen(st: st, api: api, run: run)));
  testWidgets('bill tab', (t) => show(t, BillScreen(st: st, api: api, run: run)));
  testWidgets('safety tab', (t) => show(t, SafetyScreen(st: st, api: api, run: run, onChangeServer: () {}, onChangeSite: (_, _) async {})));
}
