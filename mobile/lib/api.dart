// Talks to the WattWise backend. The same API the web dashboard uses.
//
// The phone and the laptop running the backend must be on the same Wi-Fi.
// No internet is needed.

import 'dart:convert';

import 'package:flutter/foundation.dart' show ValueNotifier;
import 'package:http/http.dart' as http;

/// The latest state from the server (refreshed every second by the app shell).
/// Full-screen pages such as the add-device wizards listen to it to stay live.
final liveState = ValueNotifier<Map<String, dynamic>?>(null);

class ApiException implements Exception {
  ApiException(this.message);
  final String message; // Arabic text from the backend, safe to show
  @override
  String toString() => message;
}

class WattWiseApi {
  WattWiseApi({required this.baseUrl, this.site = 'home', this.controlKey = ''});

  final String baseUrl; // for example http://192.168.1.10:8000
  final String site;
  // Online copy only: changing a REAL device site (the lab) needs the control key
  // (WATTWISE_CONTROL_KEY on the server). Empty on the laptop demo, where no key is needed.
  final String controlKey;

  Map<String, String> get _json => {
        'Content-Type': 'application/json',
        if (controlKey.isNotEmpty) 'X-Control-Key': controlKey,
      };

  Uri _uri(String path) => Uri.parse('$baseUrl/api/sites/$site$path');

  /// The same server, another site (home / building / lab). Used by the schedule tab.
  WattWiseApi forSite(String other) =>
      other == site ? this : WattWiseApi(baseUrl: baseUrl, site: other, controlKey: controlKey);

  Future<Map<String, dynamic>> schedules() async {
    final res = await http.get(_uri('/schedules')).timeout(const Duration(seconds: 4));
    return _decode(res);
  }

  Future<Map<String, dynamic>> getState() async {
    final res = await http.get(_uri('/state')).timeout(const Duration(seconds: 4));
    return _decode(res);
  }

  // Changes get more time than reads: the free online server can be slow to answer,
  // and giving up too early made a saved schedule look like it failed.
  static const _writeTimeout = Duration(seconds: 15);

  Future<Map<String, dynamic>> post(String path, [Map<String, dynamic>? body]) async {
    final res = await http
        .post(_uri(path), headers: _json, body: jsonEncode(body ?? {}))
        .timeout(_writeTimeout);
    return _decode(res);
  }

  Future<void> delete(String path) async {
    final res = await http.delete(_uri(path), headers: _json).timeout(_writeTimeout);
    _decode(res); // show the server's reason (for example a missing control key) instead of failing silently
  }

  // --- actions (each one goes through the Policy Guard on the server) ---
  Future<void> approve(int id) => post('/approvals/$id/approve');
  Future<void> reject(int id) => post('/approvals/$id/reject');
  Future<void> emergencyStop() => post('/estop');
  Future<void> reset() => post('/reset');
  Future<void> setTariff(String type) => post('/tariff', {'type': type});
  Future<void> toggle(String id, bool on, {bool confirmed = false}) =>
      post('/devices/$id/toggle', {'on': on, 'confirmed': confirmed});
  Future<void> setpoint(String id, num value) => post('/devices/$id/setpoint', {'value': value});
  Future<void> startLearning(String kind) => post('/learn', {'kind': kind});
  // A relay socket now feeds a different device (backend/swap.py): yes = move the relay to it.
  Future<void> swapAccept(int id, {String? kind, String? name}) =>
      post('/swap/$id/accept', {'kind': ?kind, 'name': ?name});
  Future<void> swapDismiss(int id) => post('/swap/$id/dismiss');
  Future<void> cancelLearning() => delete('/learn');
  // labelW: watts from the device's label, when the meter cannot measure (lab without a working PZEM).
  Future<void> addDevice({required String kind, required String room, required String name, required bool allow, num? labelW}) =>
      post('/devices', {'kind': kind, 'room': room, 'name': name, 'allow': allow, 'label_w': ?labelW});

  // --- warnings: "أطفئه؟" only creates an approval request, it switches nothing ---
  Future<void> alertAct(int id) => post('/alerts/$id/act');
  Future<void> alertDismiss(int id) => post('/alerts/$id/dismiss');
  // --- WiFi smart plugs (Shelly, TP-Link Tapo/Kasa, Tuya, Sonoff/Tasmota, simulated) ---
  Future<Map<String, dynamic>> plugBrands() async {
    final res = await http.get(Uri.parse('$baseUrl/api/plugs/brands')).timeout(const Duration(seconds: 4));
    return _decode(res);
  }

  /// Looks for plugs on the local Wi-Fi. Takes a few seconds.
  Future<List<dynamic>> scanPlugs() async {
    final res = await http.get(_uri('/plugs/scan')).timeout(const Duration(seconds: 20));
    return (_decode(res)['plugs'] as List?) ?? [];
  }

  Future<Map<String, dynamic>> checkPlug(Map<String, dynamic> target, String kind) async {
    final res = await http
        .post(_uri('/plugs/check'), headers: _json, body: jsonEncode({...target, 'kind': kind}))
        .timeout(const Duration(seconds: 15));
    return _decode(res);
  }

  Future<void> addPlug(Map<String, dynamic> body) async {
    final res = await http
        .post(_uri('/plugs'), headers: _json, body: jsonEncode(body))
        .timeout(const Duration(seconds: 15));
    _decode(res);
  }

  Future<void> removePlug(String deviceId) => delete('/plugs/$deviceId');

  // --- goal, commands, schedules, analysis (new design) ---
  Future<void> setGoal(String text) => post('/goal', {'text': text});
  // Cancel the goal: the agent stops working on it and a waiting request is cancelled.
  Future<void> cancelGoal() => post('/goal/cancel');
  // The assistant chat (first tab). The answer can come from the LLM, so it may take longer.
  Future<Map<String, dynamic>> chat() async {
    final res = await http.get(_uri('/chat')).timeout(const Duration(seconds: 6));
    return _decode(res);
  }

  Future<Map<String, dynamic>> chatSay(String text) async {
    final res = await http
        .post(_uri('/chat'), headers: _json, body: jsonEncode({'text': text}))
        .timeout(const Duration(seconds: 90));
    return _decode(res);
  }

  /// A bill (photo or PDF) attached in the chat. The server reads it once and never saves it.
  Future<Map<String, dynamic>> chatFile(String fileB64) async {
    final res = await http
        .post(_uri('/chat/file'), headers: _json, body: jsonEncode({'file_b64': fileB64}))
        .timeout(const Duration(seconds: 130));
    return _decode(res);
  }

  Future<Map<String, dynamic>> chatNew() => post('/chat/new');
  Future<Map<String, dynamic>> chatConfirm(int msgId) => post('/chat/$msgId/confirm');
  Future<Map<String, dynamic>> chatCancel(int msgId) => post('/chat/$msgId/cancel');

  Future<Map<String, dynamic>> parseCommand(String text) => post('/command/parse', {'text': text});
  Future<Map<String, dynamic>> runCommand(String text) => post('/command/run', {'text': text});
  Future<void> addSchedule(String deviceId, String? on, String? off, {List<int>? days}) =>
      post('/schedules', {'device_id': deviceId, 'on_time': on, 'off_time': off, 'days': days});
  /// The review step: the Policy Guard checks the schedule and we get an estimate. Nothing is saved.
  Future<Map<String, dynamic>> previewSchedule(String deviceId, String? on, String? off, List<int> days) =>
      post('/schedules', {'device_id': deviceId, 'on_time': on, 'off_time': off, 'days': days, 'preview': true});
  Future<void> setScheduleEnabled(int id, bool enabled) => post('/schedules/$id/enabled', {'enabled': enabled});
  Future<void> deleteSchedule(int id) => delete('/schedules/$id');
  /// A one-off timer. turnOn = the state at the END. runNow = "for N minutes" (switch to the
  /// opposite now, then back). The server runs it, so it fires even with the app closed.
  Future<void> addTimer(String deviceId, int minutes, {bool runNow = false, bool turnOn = false}) =>
      post('/timers', {'device_id': deviceId, 'minutes': minutes, 'turn_on': turnOn, 'run_now': runNow});
  /// Tell me only after the room has been empty this many minutes (0 = right away, for the demo).
  Future<void> setEmptyDelay(num minutes) => post('/empty-delay', {'minutes': minutes});
  Future<void> deleteTimer(int id) => delete('/timers/$id');
  Future<Map<String, dynamic>> suggestHeater(String hint) => post('/heater/suggest', {'hint': hint});
  Future<void> applyHeater(String deviceId, List<dynamic> items) => post('/heater/apply', {
        'device_id': deviceId,
        'windows': [for (final i in items) {'on_time': i['on_time'], 'off_time': i['off_time']}],
      });

  Future<Map<String, dynamic>> why() async {
    final res = await http.get(_uri('/why')).timeout(const Duration(seconds: 6));
    return _decode(res);
  }

  // --- bill photo (Claude reads it on the server) or bill numbers typed by hand ---
  Future<Map<String, dynamic>> billStatus() async {
    final res = await http.get(Uri.parse('$baseUrl/api/bill/status')).timeout(const Duration(seconds: 4));
    return _decode(res);
  }

  Future<Map<String, dynamic>> billPhoto(String imageB64) async {
    // Reading a photo can take up to a minute, so this one waits longer.
    final res = await http
        .post(_uri('/bill/photo'), headers: _json, body: jsonEncode({'image_b64': imageB64}))
        .timeout(const Duration(seconds: 75));
    return _decode(res);
  }

  Future<Map<String, dynamic>> billManual(double kwh, double? days, double? amountJod) =>
      post('/bill/manual', {'kwh': kwh, 'days': days, 'amount_jod': amountJod});

  Future<String> weeklyReport() async {
    final res = await http.get(_uri('/weekly.txt')).timeout(const Duration(seconds: 6));
    if (res.statusCode >= 400) throw ApiException('تعذّر تجهيز التقرير.');
    return utf8.decode(res.bodyBytes);
  }

  Map<String, dynamic> _decode(http.Response res) {
    final body = utf8.decode(res.bodyBytes);
    final data = body.isEmpty ? <String, dynamic>{} : jsonDecode(body);
    if (res.statusCode >= 400) {
      final detail = data is Map ? data['detail'] : null;
      throw ApiException(detail is String ? detail : 'خطأ من الخادم (${res.statusCode})');
    }
    return data is Map<String, dynamic> ? data : <String, dynamic>{};
  }
}
