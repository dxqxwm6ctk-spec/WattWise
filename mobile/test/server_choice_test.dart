// The owner chooses the server (online or local) from the header, the choice is kept,
// and the app never moves to the other server on its own.

import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:wattwise_app/main.dart';
import 'package:wattwise_app/server_choice.dart';

const cloud = 'https://wattwise-79dq.onrender.com';
const laptop = 'http://192.168.1.10:8000';

void main() {
  final state = File('test/fixtures/lab_state_no_meter.json').readAsStringSync();
  late Set<String> up; // the servers that answer
  late List<String> asked; // the servers asked for the state

  Future<http.Response> answer(http.Request r) async {
    if (!up.contains(r.url.origin)) throw http.ClientException('no route');
    if (r.url.path == '/api/health') return http.Response('{"ok": true}', 200);
    if (r.url.path.endsWith('/state')) {
      asked.add(r.url.origin);
      return http.Response.bytes(utf8.encode(state), 200);
    }
    return http.Response('{"messages": [], "starters": [], "brain": "rules"}', 200);
  }

  Future<void> settle(WidgetTester t, [int seconds = 2]) async {
    for (var i = 0; i < seconds * 4; i++) {
      await t.pump(const Duration(milliseconds: 250));
    }
  }

  Future<void> withApp(WidgetTester t, Map<String, Object> saved, Future<void> Function() body) async {
    SharedPreferences.setMockInitialValues(saved);
    asked = [];
    await http.runWithClient(() async {
      await t.pumpWidget(const WattWiseApp());
      await settle(t);
      await body();
      expect(t.takeException(), isNull);
      await t.pumpWidget(const SizedBox());
      await t.pump(const Duration(minutes: 2)); // let the start-up timers end
    }, () => MockClient(answer));
  }

  Finder button(String label) => find.descendant(of: find.byType(ServerButton), matching: find.text(label));

  testWidgets('from the header: online to local and back, and the choice is saved', (t) async {
    up = {cloud, laptop};
    await withApp(t, {'local_url': laptop}, () async {
      expect(button('أونلاين'), findsOneWidget);
      await t.tap(find.byType(ServerButton));
      await settle(t, 1);
      await t.tap(find.text('محلي'));
      await settle(t);
      expect(button('محلي'), findsOneWidget);
      expect(asked.last, laptop);
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('server_mode'), 'local');

      await t.tap(find.byType(ServerButton));
      await settle(t, 1);
      await t.tap(find.text('أونلاين'));
      await settle(t);
      expect(button('أونلاين'), findsOneWidget);
      expect(prefs.getString('server_mode'), 'online');
      expect(prefs.getString('local_url'), laptop); // still one tap away
    });
  });

  testWidgets('chosen local server is down: ask, never go online silently', (t) async {
    up = {cloud};
    await withApp(t, {'server_mode': 'local', 'server_url': laptop, 'local_url': laptop}, () async {
      await settle(t, 8);
      expect(find.text('تعذّر الوصول إلى السيرفر'), findsOneWidget);
      expect(asked, isEmpty);
    });
  });

  testWidgets('chosen online server is down: ask, never go local silently', (t) async {
    up = {laptop};
    await withApp(t, {'server_mode': 'online', 'server_url': cloud, 'local_url': laptop}, () async {
      expect(find.text('تعذّر الوصول إلى السيرفر'), findsOneWidget);
      expect(asked, isEmpty);
    });
  });

  testWidgets('local not found keeps the current server and says why', (t) async {
    up = {cloud};
    await withApp(t, {}, () async {
      await t.tap(find.byType(ServerButton));
      await settle(t, 1);
      await t.tap(find.text('محلي'));
      await settle(t, 8);
      expect(find.textContaining('لم أجد السيرفر المحلي'), findsOneWidget);
      expect(asked.toSet(), {cloud});
    });
  });

  test('typed addresses', () {
    expect(cleanServerUrl('192.168.1.10'), laptop);
    expect(cleanServerUrl(' http://192.168.1.10:9000/ '), 'http://192.168.1.10:9000');
    expect(cleanServerUrl('wattwise-79dq.onrender.com'), cloud);
    expect(cleanServerUrl(''), isNull);
    expect(isLocalUrl(laptop), isTrue);
    expect(isLocalUrl('http://172.20.10.4:8000'), isTrue); // iPhone hotspot
    expect(isLocalUrl(cloud), isFalse);
  });
}
