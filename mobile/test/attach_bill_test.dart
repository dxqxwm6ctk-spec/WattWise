// The + button in the chat must offer camera, gallery and file, and an analysed bill must be drawn.
// (The + used to start a new chat, so there was no way to send a bill from the chat.)

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:wattwise_app/api.dart';
import 'package:wattwise_app/screens/assistant_screen.dart';

class FakeApi extends WattWiseApi {
  FakeApi() : super(baseUrl: 'http://127.0.0.1:1', site: 'lab');
  String? sent;
  List<Map<String, dynamic>> messages = [];

  @override
  Future<Map<String, dynamic>> chat() async => {'messages': messages, 'starters': <Map<String, dynamic>>[], 'brain': 'llm'};

  @override
  Future<Map<String, dynamic>> chatFile(String fileB64) async {
    sent = fileB64;
    messages = [
      {'id': 'm1', 'role': 'user', 'kind': 'file', 'text': 'أرسلت فاتورة', 'data': {}, 'suggestions': []},
      {
        'id': 'm2', 'role': 'agent', 'kind': 'bill', 'text': 'قرأت فاتورتك: 450 ك.و.س.', 'suggestions': ['ليش فاتورتي هيك؟'],
        'data': {'explanation': ['شرح'], 'checks': ['فحص التعرفة'], 'ideas': ['فكرة توفير'], 'note': 'ملاحظة.'},
      },
    ];
    return {'messages': messages};
  }
}

void main() {
  final st = jsonDecode(File('test/fixtures/lab_state_no_meter.json').readAsStringSync()) as Map<String, dynamic>;

  Future<FakeApi> open(WidgetTester t) async {
    final api = FakeApi();
    await t.pumpWidget(MaterialApp(
      home: Directionality(
        textDirection: TextDirection.rtl,
        child: Scaffold(
          body: AssistantScreen(st: st, api: api, run: (f) => f(), onApprove: (_) async {}, onReject: (_) async {}, onOpenBill: () {}),
        ),
      ),
    ));
    await t.pump(const Duration(milliseconds: 100));
    return api;
  }

  testWidgets('the + button offers camera, gallery and file', (t) async {
    await open(t);
    await t.tap(find.byTooltip('أرفق فاتورة'));
    await t.pump();
    await t.pump(const Duration(milliseconds: 500));
    expect(find.text('صوّر الفاتورة'), findsOneWidget);
    expect(find.text('صورة من المعرض'), findsOneWidget);
    expect(find.text('ملف PDF أو صورة من الملفات'), findsOneWidget);
    expect(t.takeException(), isNull);
  });

  testWidgets('a sent bill shows its analysis, and new chat is still there', (t) async {
    final api = await open(t);
    final state = t.state(find.byType(AssistantScreen)) as dynamic;
    await state.sendFile(Uint8List.fromList([1, 2, 3]));
    await t.pump(const Duration(milliseconds: 100));
    expect(api.sent, base64Encode([1, 2, 3]));
    expect(find.textContaining('فحص التعرفة'), findsOneWidget);
    expect(find.textContaining('فكرة توفير'), findsOneWidget);
    await t.dragUntilVisible(find.text('محادثة جديدة'), find.text('ليش فاتورتي هيك؟'), const Offset(60, 0));
    expect(t.takeException(), isNull);
  });

  testWidgets('a file over the limit is not sent', (t) async {
    final api = await open(t);
    final state = t.state(find.byType(AssistantScreen)) as dynamic;
    await state.sendFile(Uint8List(3500001));
    await t.pump(const Duration(milliseconds: 100));
    expect(api.sent, isNull);
    expect(find.textContaining('الملف كبير'), findsOneWidget);
    await t.pump(const Duration(seconds: 10));
  });
}
