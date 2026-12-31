// "المساعد" tab (the app's first page): a chat with WattWise, like a messaging app.
//
// The owner types, speaks or taps a ready-made question; WattWise answers with real
// numbers. The agent also writes on its own: approval requests and warnings appear
// here as its messages. Nothing is switched from this page without a "yes":
// plans wait for "نعم، نفّذ", and the server checks every item again (Policy Guard).

import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:file_selector/file_selector.dart';
import 'package:flutter/foundation.dart' show defaultTargetPlatform, kIsWeb;
import 'package:flutter/services.dart' show Clipboard, ClipboardData, PlatformException;
import 'package:image_picker/image_picker.dart' show ImagePicker, ImageSource;
import 'package:material_ui/material_ui.dart';
import 'package:speech_to_text/speech_recognition_result.dart';
import 'package:speech_to_text/speech_to_text.dart';

import '../api.dart';
import '../splash.dart' show WattWiseMarkPainter;
import '../theme.dart';
import '../widgets/identify_card.dart';
import '../widgets/swap_card.dart';
import 'home_screen.dart' show AnomalyCard, ApprovalCard;

class AssistantScreen extends StatefulWidget {
  const AssistantScreen({
    super.key,
    required this.st,
    required this.api,
    required this.run,
    required this.onApprove,
    required this.onReject,
    required this.onOpenBill,
  });
  final Map<String, dynamic> st;
  final WattWiseApi api;
  final Future<void> Function(Future<void> Function()) run;
  final Future<void> Function(int id) onApprove;
  final Future<void> Function(int id) onReject;
  final VoidCallback onOpenBill;

  @override
  State<AssistantScreen> createState() => _AssistantScreenState();
}

class _AssistantScreenState extends State<AssistantScreen> {
  final input = TextEditingController();
  List<Map<String, dynamic>> messages = [];
  List<Map<String, dynamic>> starters = [];
  String brain = 'rules'; // llm = Claude answers; rules = offline answers
  bool loaded = false;
  bool thinking = false; // waiting for WattWise's answer
  bool reading = false; // ... about an attached bill (takes longer)
  Timer? timer;
  String _seen = ''; // pending approval + newest alert, to reload when the agent writes

  // Mic: speech to text on the phone (Arabic). Nothing is recorded or stored.
  final speech = SpeechToText();
  bool micReady = false;
  bool listening = false;

  @override
  void initState() {
    super.initState();
    _load();
    _recoverPhoto();
    // The agent may write on its own (a new approval or warning): check now and then.
    timer = Timer.periodic(const Duration(seconds: 8), (_) => _load());
  }

  @override
  void didUpdateWidget(covariant AssistantScreen old) {
    super.didUpdateWidget(old);
    final key = '${widget.st['pending']?['id']}|${widget.st['alerts']?['last_id']}|${widget.st['last_approval']?['status']}';
    if (key != _seen) {
      _seen = key;
      _load();
    }
  }

  @override
  void dispose() {
    timer?.cancel();
    speech.cancel();
    input.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    if (thinking) return;
    try {
      final r = await widget.api.chat();
      if (!mounted || thinking) return;
      setState(() {
        messages = (r['messages'] as List).cast<Map<String, dynamic>>();
        starters = (r['starters'] as List).cast<Map<String, dynamic>>();
        brain = '${r['brain'] ?? 'rules'}';
        loaded = true;
      });
    } catch (_) {
      // The app shell already shows the "server unreachable" banner.
    }
  }

  Future<void> send(String text) async {
    text = text.trim();
    if (text.isEmpty || thinking) return;
    input.clear();
    setState(() {
      thinking = true;
      messages = [...messages, {'id': 'local', 'role': 'user', 'kind': 'text', 'text': text, 'data': {}, 'suggestions': []}];
    });
    try {
      await widget.api.chatSay(text);
    } on ApiException catch (e) {
      if (mounted) wwSnack(context, e.message);
    } catch (_) {
      if (mounted) wwSnack(context, 'تعذّر الوصول إلى الخادم.');
    }
    thinking = false;
    await _load();
  }

  // ---------- attach a bill: camera, gallery or a PDF ----------

  static const maxFileBytes = 3500000; // same limit as the server

  /// The + button: choose where the bill comes from.
  Future<void> _attach() async {
    final choice = await showModalBottomSheet<String>(
      context: context,
      backgroundColor: Colors.white,
      showDragHandle: true,
      builder: (c) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          const Text('أرسل فاتورة الكهربا', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
          const SizedBox(height: 2),
          const Text('بقرأها مرة وحدة وما بحفظها.', style: TextStyle(fontSize: 13, color: WW.sub)),
          const SizedBox(height: 8),
          for (final (id, icon, label) in const [
            ('camera', Icons.photo_camera_outlined, 'صوّر الفاتورة'),
            ('gallery', Icons.image_outlined, 'صورة من المعرض'),
            ('file', Icons.picture_as_pdf_outlined, 'ملف PDF أو صورة من الملفات'),
          ])
            ListTile(
              leading: IconTile(icon: icon, bg: WW.accentBg, fg: WW.accentInk, size: 36, iconSize: 20, radius: 11),
              title: Text(label, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
              onTap: () => Navigator.pop(c, id),
            ),
          const SizedBox(height: 8),
        ]),
      ),
    );
    if (choice == null || !mounted) return;
    try {
      final XFile? file;
      if (choice == 'file') {
        file = await openFile(acceptedTypeGroups: const [
          XTypeGroup(
            label: 'PDF / image',
            extensions: ['pdf', 'jpg', 'jpeg', 'png', 'webp'],
            mimeTypes: ['application/pdf', 'image/jpeg', 'image/png', 'image/webp'],
            uniformTypeIdentifiers: ['com.adobe.pdf', 'public.jpeg', 'public.png', 'org.webmproject.webp'],
          ),
        ]);
      } else {
        // The phone shrinks the photo (max 1600 px, JPEG) so it uploads fast on a hotspot.
        file = await ImagePicker().pickImage(
            source: choice == 'camera' ? ImageSource.camera : ImageSource.gallery, maxWidth: 1600, maxHeight: 1600, imageQuality: 85);
      }
      if (file != null) await sendFile(await file.readAsBytes());
    } on PlatformException {
      if (mounted) wwSnack(context, 'تعذّر فتح الكاميرا أو الملفات. اسمح للتطبيق باستخدامها من إعدادات الهاتف.');
    }
  }

  /// Android may close the app while the camera is open. The photo is not lost: ask for it at start-up.
  Future<void> _recoverPhoto() async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) return;
    try {
      final lost = await ImagePicker().retrieveLostData();
      if (lost.file != null && mounted) await sendFile(await lost.file!.readAsBytes());
    } catch (_) {
      // Nothing to recover.
    }
  }

  Future<void> sendFile(Uint8List bytes) async {
    if (thinking || !mounted) return;
    if (bytes.length > maxFileBytes) {
      wwSnack(context, 'الملف كبير جدًا (الحد 3.5 ميغا). صوّر الفاتورة بدلًا منه.');
      return;
    }
    setState(() {
      thinking = reading = true;
      messages = [...messages, {'id': 'local', 'role': 'user', 'kind': 'file', 'text': 'أرسلت فاتورة', 'data': {}, 'suggestions': []}];
    });
    try {
      await widget.api.chatFile(base64Encode(bytes));
    } on ApiException catch (e) {
      if (mounted) wwSnack(context, e.message);
    } catch (_) {
      if (mounted) wwSnack(context, 'تعذّر الوصول إلى الخادم. جرّب مرة ثانية.');
    }
    thinking = reading = false;
    await _load();
    if (mounted) setState(() {});
  }

  Future<void> _plan(int id, bool yes) async {
    await widget.run(() => yes ? widget.api.chatConfirm(id) : widget.api.chatCancel(id));
    await _load();
  }

  Future<void> _newChat() async {
    try {
      await widget.api.chatNew();
    } catch (_) {}
    await _load();
  }

  Future<void> toggleMic() async {
    if (listening) {
      await speech.stop();
      if (mounted) setState(() => listening = false);
      return;
    }
    if (!micReady) {
      micReady = await speech.initialize(
        onError: (_) {
          if (mounted) setState(() => listening = false);
        },
        onStatus: (s) {
          if ((s == 'done' || s == 'notListening') && mounted) setState(() => listening = false);
        },
      );
      if (!micReady) {
        if (mounted) wwSnack(context, 'الميكروفون غير متاح هنا. اكتب رسالتك بدلًا من ذلك.');
        return;
      }
    }
    final locales = await speech.locales();
    String? locale;
    for (final want in ['ar_JO', 'ar-JO', 'ar']) {
      for (final l in locales) {
        if (l.localeId == want || (want == 'ar' && l.localeId.startsWith('ar'))) {
          locale = l.localeId;
          break;
        }
      }
      if (locale != null) break;
    }
    setState(() => listening = true);
    await speech.listen(
      onResult: (SpeechRecognitionResult r) {
        if (!mounted) return;
        setState(() => input.text = r.recognizedWords);
        if (r.finalResult) {
          setState(() => listening = false);
          send(input.text);
        }
      },
      listenOptions: SpeechListenOptions(
        localeId: locale,
        listenFor: const Duration(seconds: 15),
        pauseFor: const Duration(seconds: 3),
        partialResults: true,
        cancelOnError: true,
      ),
    );
  }

  // ---------- layout ----------

  @override
  Widget build(BuildContext context) {
    final st = widget.st;
    // Cards the agent shows live (not stored): device swap, device identification, unusual consumption.
    final live = <Widget>[
      if (st['swap'] != null) SwapCard(s: st['swap'] as Map<String, dynamic>, api: widget.api, run: widget.run),
      if (st['identify'] != null && st['identify']['status'] != 'idle') IdentifyCard(f: st['identify'] as Map<String, dynamic>),
      if (st['anomaly']?['open'] == true) AnomalyCard(a: st['anomaly'] as Map<String, dynamic>),
    ];
    final empty = loaded && messages.isEmpty && !thinking;
    final lastAgent = messages.lastWhere((m) => m['role'] == 'agent', orElse: () => const {});
    final chips = thinking ? const <String>[] : ((lastAgent['suggestions'] as List?) ?? const []).cast<String>();

    return Column(children: [
      _LiveStrip(st: st, onOpen: widget.onOpenBill),
      Expanded(
        child: empty
            ? _Welcome(starters: starters, onTap: send, live: live, brain: brain)
            : ListView(
                reverse: true, // newest at the bottom, like a messaging app
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
                children: [
                  if (thinking) _Typing(text: reading ? 'عم بقرأ الفاتورة، ممكن تاخذ دقيقة…' : 'عم بفكّر…'),
                  for (final w in live.reversed) _AgentRow(child: w),
                  for (final m in messages.reversed) _message(m),
                ],
              ),
      ),
      _Composer(
        controller: input,
        chips: chips,
        listening: listening,
        busy: thinking,
        onSend: () => send(input.text),
        onChip: send,
        onMic: toggleMic,
        onAttach: _attach,
        onNew: messages.isEmpty ? null : _newChat,
      ),
    ]);
  }

  Widget _message(Map<String, dynamic> m) {
    if (m['role'] == 'user') return Padding(padding: const EdgeInsets.only(top: 14), child: _UserBubble(text: '${m['text']}', file: m['kind'] == 'file'));
    final data = (m['data'] as Map?)?.cast<String, dynamic>() ?? const {};
    final id = '${m['id']}';
    final num = int.tryParse(id.substring(1)) ?? 0;
    switch (m['kind']) {
      case 'approval':
        final pending = widget.st['pending'] as Map<String, dynamic>?;
        if (data['status'] == 'pending' && pending != null && pending['id'] == data['approval_id']) {
          return _AgentRow(
            child: ApprovalCard(
              p: pending,
              onApprove: () => widget.run(() => widget.onApprove(pending['id'] as int)),
              onReject: () => widget.run(() => widget.onReject(pending['id'] as int)),
            ),
          );
        }
        return _AgentRow(child: _ApprovalDone(m: m, data: data));
      case 'alert':
        return _AgentRow(child: _AlertMessage(m: m, data: data, st: widget.st, api: widget.api, run: widget.run));
      default:
        return _AgentRow(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${m['text']}', style: const TextStyle(fontSize: 15, height: 1.7)),
            ..._extra(m['kind'] as String?, data, num),
          ]),
        );
    }
  }

  List<Widget> _extra(String? kind, Map<String, dynamic> data, int id) {
    switch (kind) {
      case 'why':
        final bars = ((data['bars'] as List?) ?? const []).cast<Map>();
        return [
          if (bars.isNotEmpty) ...[const SizedBox(height: 8), _Bars(bars: bars)],
          if ('${data['action'] ?? ''}'.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text('${data['action']}', style: const TextStyle(fontSize: 14, height: 1.6, color: WW.body)),
          ],
        ];
      case 'devices':
        final items = ((data['items'] as List?) ?? const []).cast<Map>();
        return [
          const SizedBox(height: 8),
          _DeviceList(items: items, more: (data['more'] as num?)?.toInt() ?? 0),
          if (data['warning'] != null) ...[
            const SizedBox(height: 8),
            Text('${data['warning']}', style: const TextStyle(fontSize: 14, height: 1.6, fontWeight: FontWeight.w600, color: WW.accentInk)),
          ],
        ];
      case 'plan':
        return [const SizedBox(height: 8), _PlanCard(data: data, onYes: () => _plan(id, true), onNo: () => _plan(id, false))];
      case 'goal':
        final steps = ((data['steps'] as List?) ?? const []).cast<String>();
        return [
          if (steps.isNotEmpty) ...[
            const SizedBox(height: 8),
            _Card(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('خطة الوكيل', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: WW.accentInk)),
                const SizedBox(height: 6),
                for (var i = 0; i < steps.length; i++)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 4),
                    child: Text('${i + 1}. ${steps[i]}', style: const TextStyle(fontSize: 13.5, height: 1.5, color: WW.body)),
                  ),
              ]),
            ),
          ],
        ];
      case 'report':
        final url = '${widget.api.baseUrl}${data['html']}';
        return [
          const SizedBox(height: 8),
          _Card(
            child: Row(children: [
              const IconTile(icon: Icons.description_outlined, bg: WW.accentBg, fg: WW.accentInk, size: 36, iconSize: 20, radius: 11),
              const SizedBox(width: 10),
              Expanded(child: Text(url, textDirection: TextDirection.ltr, style: const TextStyle(fontSize: 12.5, color: WW.sub))),
              TextButton(
                onPressed: () {
                  Clipboard.setData(ClipboardData(text: url));
                  wwSnack(context, 'نسخت الرابط. افتحه بالمتصفح.');
                },
                child: const Text('انسخ', style: TextStyle(fontWeight: FontWeight.w700, color: WW.accentInk)),
              ),
            ]),
          ),
        ];
      case 'bill':
        List<String> list(String key) => ((data[key] as List?) ?? const []).map((x) => '$x').toList();
        return [
          const SizedBox(height: 8),
          _Card(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Text('تحليل الفاتورة', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: WW.accentInk)),
              for (final x in [...list('explanation'), ...list('checks')])
                Padding(padding: const EdgeInsets.only(top: 6), child: Text('• $x', style: const TextStyle(fontSize: 13.5, height: 1.6, color: WW.body))),
              for (final x in list('ideas'))
                Padding(padding: const EdgeInsets.only(top: 6), child: Text('• $x', style: const TextStyle(fontSize: 13.5, height: 1.6, color: WW.green))),
              const SizedBox(height: 8),
              Text('${data['note'] ?? ''} الملف لم يُحفظ.', style: const TextStyle(fontSize: 11.5, color: WW.sub)),
            ]),
          ),
        ];
      default:
        return [
          if (data['open_bill'] == true)
            TextButton(
              onPressed: widget.onOpenBill,
              child: const Text('أدخل الأرقام يدويًا', style: TextStyle(fontWeight: FontWeight.w700, color: WW.accentInk)),
            ),
        ];
    }
  }
}

// ---------- pieces ----------

/// Thin line under the header: power now and the bill against the goal. Tap: the bill tab.
class _LiveStrip extends StatelessWidget {
  const _LiveStrip({required this.st, required this.onOpen});
  final Map<String, dynamic> st;
  final VoidCallback onOpen;

  @override
  Widget build(BuildContext context) {
    final w = ((st['meter']?['power_w'] ?? 0) as num).toDouble();
    final bill = st['bill'] as Map<String, dynamic>;
    final goal = (st['goal'] as Map?)?['bill_target_jd'] as num?;
    final agent = (st['agent'] as Map?) ?? const {};
    // When the agent cannot act, say it first (it used to be the home page's status card).
    final String? status = agent['estop'] == true
        ? 'WattWise متوقف (إيقاف طوارئ)'
        : st['online'] != true
            ? 'لا توجد قراءات من العدّاد'
            : agent['safe_mode'] == true
                ? 'وضع الأمان: الأجهزة رجعت لوضعها الطبيعي'
                : null;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 4),
      child: Material(
        color: Colors.white,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14), side: const BorderSide(color: WW.line)),
        child: InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: onOpen,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
            child: Row(children: [
              PulseDot(color: status == null ? WW.accentDeep : WW.red),
              const SizedBox(width: 8),
              if (status != null)
                Expanded(child: Text(status, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: WW.red)))
              else
              Expanded(
                child: Text.rich(
                  TextSpan(children: [
                    const TextSpan(text: 'الآن '),
                    TextSpan(text: WW.watts(w), style: WW.mono.copyWith(fontWeight: FontWeight.w700, color: WW.ink)),
                    const TextSpan(text: ' · الفاتورة '),
                    TextSpan(text: WW.fmt(bill['bill_now'] as num?, 2), style: WW.mono.copyWith(fontWeight: FontWeight.w700, color: WW.ink)),
                    if (goal != null) ...[
                      const TextSpan(text: ' من '),
                      TextSpan(text: WW.fmt(goal), style: WW.mono.copyWith(fontWeight: FontWeight.w700, color: WW.ink)),
                    ],
                    const TextSpan(text: ' دينار'),
                  ]),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 13, color: WW.sub),
                ),
              ),
              const Text('التفاصيل', style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: WW.accentInk)),
            ]),
          ),
        ),
      ),
    );
  }
}

/// Empty chat: hello, and the ready-made questions as cards.
class _Welcome extends StatelessWidget {
  const _Welcome({required this.starters, required this.onTap, required this.live, required this.brain});
  final String brain;
  final List<Map<String, dynamic>> starters;
  final List<Widget> live; // the agent's live cards, under the questions
  final ValueChanged<String> onTap;

  static const icons = {
    'receipt': Icons.receipt_long_outlined,
    'plug': Icons.power_outlined,
    'bolt': Icons.bolt_rounded,
    'target': Icons.track_changes_rounded,
    'clock': Icons.schedule_rounded,
    'report': Icons.insights_rounded,
  };

  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.fromLTRB(16, 18, 16, 12), children: [
        Center(
          child: Container(
            width: 56,
            height: 56,
            decoration: BoxDecoration(color: WW.accentBg, borderRadius: BorderRadius.circular(18)),
            child: const Icon(Icons.auto_awesome_outlined, size: 28, color: WW.accentInk),
          ),
        ),
        const SizedBox(height: 12),
        const Text('أهلًا، شو بدك نعمل اليوم؟', textAlign: TextAlign.center, style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
        const SizedBox(height: 4),
        const Text('اسألني أو أعطيني أمر. ما بطفّي إشي بدون موافقتك.', textAlign: TextAlign.center, style: TextStyle(fontSize: 14, color: WW.sub)),
        const SizedBox(height: 8),
        Center(
          child: brain == 'llm'
              ? const Pill('يعمل بـ Claude', icon: Icons.auto_awesome_outlined)
              : const Pill('بدون Claude الآن: أسئلة وأوامر معروفة', bg: WW.neutralBg, fg: WW.body),
        ),
        const SizedBox(height: 18),
        LayoutBuilder(builder: (context, c) {
          final w = (c.maxWidth - 10) / 2;
          return Wrap(spacing: 10, runSpacing: 10, children: [
            for (final s in starters)
              SizedBox(
                width: w,
                child: Material(
                  color: Colors.white,
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18), side: const BorderSide(color: WW.line)),
                  child: InkWell(
                    borderRadius: BorderRadius.circular(18),
                    onTap: () => onTap('${s['text']}'),
                    child: Padding(
                      padding: const EdgeInsets.fromLTRB(12, 12, 12, 11),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        IconTile(icon: icons[s['icon']] ?? Icons.chat_bubble_outline, bg: WW.accentBg, fg: WW.accentInk, size: 32, iconSize: 18, radius: 10),
                        const SizedBox(height: 8),
                        Text('${s['title']}', maxLines: 2, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600, height: 1.4)),
                        const SizedBox(height: 2),
                        Text('${s['sub']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12, color: WW.sub)),
                      ]),
                    ),
                  ),
                ),
              ),
          ]);
        }),
        for (final w in live) _AgentRow(child: w),
      ]);
}

/// WattWise's small avatar next to each of its messages.
class _Avatar extends StatelessWidget {
  const _Avatar();

  @override
  Widget build(BuildContext context) => Container(
        width: 28,
        height: 28,
        margin: const EdgeInsets.only(top: 2),
        decoration: BoxDecoration(color: WW.ink, borderRadius: BorderRadius.circular(9)),
        child: CustomPaint(painter: WattWiseMarkPainter()),
      );
}

class _AgentRow extends StatelessWidget {
  const _AgentRow({required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: 14),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const _Avatar(),
          const SizedBox(width: 10),
          Expanded(child: child),
        ]),
      );
}

class _UserBubble extends StatelessWidget {
  const _UserBubble({required this.text, this.file = false});
  final String text;
  final bool file; // an attached bill

  @override
  Widget build(BuildContext context) => Align(
        alignment: AlignmentDirectional.centerEnd,
        child: ConstrainedBox(
          constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.78),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 9),
            decoration: const BoxDecoration(
              color: WW.accentBg,
              borderRadius: BorderRadiusDirectional.only(
                topStart: Radius.circular(20),
                topEnd: Radius.circular(20),
                bottomStart: Radius.circular(20),
                bottomEnd: Radius.circular(6),
              ),
            ),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              if (file) ...[const Icon(Icons.receipt_long_outlined, size: 18, color: WW.accentInk), const SizedBox(width: 6)],
              Flexible(child: Text(text, style: const TextStyle(fontSize: 15, height: 1.5))),
            ]),
          ),
        ),
      );
}

class _Typing extends StatelessWidget {
  const _Typing({required this.text});
  final String text;

  @override
  Widget build(BuildContext context) => _AgentRow(
        child: Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Row(children: [
            const PulseDot(color: WW.accentDeep),
            const SizedBox(width: 8),
            Text(text, style: const TextStyle(fontSize: 14, color: WW.sub)),
          ]),
        ),
      );
}

class _Card extends StatelessWidget {
  const _Card({required this.child, this.accent = false});
  final Widget child;
  final bool accent;

  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: accent ? WW.accent : WW.line, width: accent ? 1.5 : 1),
        ),
        child: child,
      );
}

/// Where the money went: share of the bill per category (from load signatures).
class _Bars extends StatelessWidget {
  const _Bars({required this.bars});
  final List<Map> bars;

  @override
  Widget build(BuildContext context) => _Card(
        child: Column(children: [
          for (final b in bars)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(children: [
                SizedBox(width: 96, child: Text('${b['name']}', style: const TextStyle(fontSize: 12.5, color: WW.body))),
                Expanded(
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(4),
                    child: LinearProgressIndicator(
                      value: ((b['share'] as num?) ?? 0) / 100,
                      minHeight: 8,
                      color: WW.accent,
                      backgroundColor: WW.line,
                    ),
                  ),
                ),
                SizedBox(
                  width: 44,
                  child: Text('${b['share']}%', textAlign: TextAlign.end, textDirection: TextDirection.ltr,
                      style: WW.mono.copyWith(fontSize: 12.5, fontWeight: FontWeight.w700)),
                ),
              ]),
            ),
        ]),
      );
}

class _DeviceList extends StatelessWidget {
  const _DeviceList({required this.items, required this.more});
  final List<Map> items;
  final int more;

  @override
  Widget build(BuildContext context) => _Card(
        child: Column(children: [
          for (final d in items)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(children: [
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('${d['name']}', style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
                    Text(
                      d['protected'] == true ? '${d['room']} · محمي، يعمل دائمًا' : '${d['room']}',
                      style: const TextStyle(fontSize: 12, color: WW.sub),
                    ),
                  ]),
                ),
                if (d['empty_room'] == true) ...[const Pill('الغرفة فاضية'), const SizedBox(width: 8)],
                Text(WW.watts(d['w'] as num), textDirection: TextDirection.ltr, style: WW.mono.copyWith(fontSize: 13, fontWeight: FontWeight.w700)),
              ]),
            ),
          if (more > 0)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text('و$more أجهزة صغيرة كمان', style: const TextStyle(fontSize: 12, color: WW.sub)),
            ),
        ]),
      );
}

/// A plan from a command: each item already checked by the Policy Guard. Runs only after "نعم".
class _PlanCard extends StatelessWidget {
  const _PlanCard({required this.data, required this.onYes, required this.onNo});
  final Map<String, dynamic> data;
  final VoidCallback onYes, onNo;

  @override
  Widget build(BuildContext context) {
    final items = ((data['items'] as List?) ?? const []).cast<Map>();
    final state = data['state'];
    return _Card(
      accent: state == 'open',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Row(children: [
          Icon(Icons.verified_user_outlined, size: 14, color: WW.accentInk),
          SizedBox(width: 6),
          Text('فحصها حارس الأمان', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: WW.accentInk)),
        ]),
        const SizedBox(height: 6),
        for (final i in items) ...[
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
            margin: const EdgeInsets.only(bottom: 6),
            decoration: BoxDecoration(color: WW.soft, borderRadius: BorderRadius.circular(12), border: Border.all(color: WW.line)),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Padding(
                padding: const EdgeInsets.only(top: 3),
                child: Icon(i['ok'] == true ? Icons.check_rounded : Icons.close_rounded, size: 18, color: i['ok'] == true ? WW.green : WW.red),
              ),
              const SizedBox(width: 6),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('${i['label']}', style: const TextStyle(fontSize: 14)),
                  if ('${i['why'] ?? ''}'.isNotEmpty) Text('${i['why']}', style: const TextStyle(fontSize: 12, color: WW.sub)),
                ]),
              ),
            ]),
          ),
        ],
        if (state == 'open') ...[
          const SizedBox(height: 4),
          Row(children: [
            Expanded(child: WWButton('لا', onNo, kind: BtnKind.ghost, height: 44, radius: 14, fontSize: 14)),
            const SizedBox(width: 8),
            Expanded(flex: 2, child: WWButton('نعم، نفّذ', onYes, height: 44, radius: 14, fontSize: 14)),
          ]),
          const SizedBox(height: 6),
          const Text('ما بنفّذ إشي بدون موافقتك.', style: TextStyle(fontSize: 12, color: WW.sub)),
        ] else if (state == 'done')
          const Text('نفّذتها بعد موافقتك ✔', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: WW.green))
        else if (state == 'cancelled')
          const Text('رفضت، فما عملت إشي', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: WW.sub)),
      ]),
    );
  }
}

/// An approval request that is already answered (or expired): what happened, in one card.
class _ApprovalDone extends StatelessWidget {
  const _ApprovalDone({required this.m, required this.data});
  final Map<String, dynamic> m;
  final Map<String, dynamic> data;

  @override
  Widget build(BuildContext context) {
    final (String label, Color fg) = switch (data['status']) {
      'approved' => ('وافقت', WW.green),
      'rejected' => ('رفضت، فما عملنا إشي', WW.sub),
      'expired' => ('ما وصل رد، فما عملنا إشي', WW.sub),
      'pending' => ('بانتظار موافقتك', WW.accentInk),
      _ => ('أُلغي الطلب', WW.sub),
    };
    final before = data['power_before'] as num?, after = data['power_after'] as num?;
    return _Card(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('طلب موافقة من WattWise', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: WW.accentInk)),
        const SizedBox(height: 4),
        Text('${m['text']}', style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
        const SizedBox(height: 2),
        Text('${data['reason']}', style: const TextStyle(fontSize: 13.5, height: 1.6, color: WW.body)),
        const SizedBox(height: 6),
        Text(label, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: fg)),
        if (data['verified'] == true && before != null && after != null)
          Text('العدّاد أكّد: ${WW.watts(before)} ← ${WW.watts(after)}',
              style: WW.mono.copyWith(fontSize: 13, color: WW.green, fontWeight: FontWeight.w600)),
      ]),
    );
  }
}

/// A warning from the agent (also sent as a phone notification). Neutral card, lavender icon.
class _AlertMessage extends StatelessWidget {
  const _AlertMessage({required this.m, required this.data, required this.st, required this.api, required this.run});
  final Map<String, dynamic> m;
  final Map<String, dynamic> data;
  final Map<String, dynamic> st;
  final WattWiseApi api;
  final Future<void> Function(Future<void> Function()) run;

  @override
  Widget build(BuildContext context) {
    final id = data['alert_id'] as int;
    final live = ((st['alerts']?['items'] as List?) ?? const []).cast<Map>().where((a) => a['id'] == id).firstOrNull;
    final open = data['active'] == true && data['user_state'] == null && (live == null || live['user_state'] == null);
    final danger = data['level'] == 'danger';
    return _Card(
      accent: open,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          IconTile(icon: Icons.warning_amber_rounded, bg: danger ? WW.redBg : WW.accentBg, fg: danger ? WW.red : WW.accentInk, size: 32, iconSize: 18, radius: 10),
          const SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${m['text']}', style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
              const SizedBox(height: 2),
              Text('${data['body']}', style: const TextStyle(fontSize: 13.5, height: 1.6, color: WW.body)),
            ]),
          ),
        ]),
        if (open) ...[
          const SizedBox(height: 8),
          Row(mainAxisAlignment: MainAxisAlignment.end, children: [
            TextButton(
              onPressed: () => run(() => api.alertDismiss(id)),
              child: const Text('تجاهل', style: TextStyle(fontWeight: FontWeight.w600, color: WW.body)),
            ),
            if (live?['can_act'] == true) ...[
              const SizedBox(width: 6),
              WWButton('أطفئه؟', () => run(() => api.alertAct(id)), height: 40, radius: 12, fontSize: 14),
            ],
          ]),
        ],
      ]),
    );
  }
}

/// Suggested replies, then the message box: new chat, text, mic, send.
class _Composer extends StatelessWidget {
  const _Composer({
    required this.controller,
    required this.chips,
    required this.listening,
    required this.busy,
    required this.onSend,
    required this.onChip,
    required this.onMic,
    required this.onAttach,
    required this.onNew,
  });
  final TextEditingController controller;
  final List<String> chips;
  final bool listening, busy;
  final VoidCallback onSend, onMic, onAttach;
  final ValueChanged<String> onChip;
  final VoidCallback? onNew;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(12, 4, 12, 10),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (chips.isNotEmpty || onNew != null)
            SizedBox(
              height: 42,
              child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.only(bottom: 8), children: [
                for (var i = 0; i < chips.length; i++)
                  Padding(
                    padding: const EdgeInsetsDirectional.only(end: 8),
                    child: ActionChip(
                      label: Text(chips[i]),
                      onPressed: () => onChip(chips[i]),
                      backgroundColor: i == 0 ? WW.accentBg : Colors.white,
                      labelStyle: TextStyle(fontSize: 13, color: i == 0 ? WW.accentInk : WW.body, fontFamily: WW.font),
                      side: BorderSide(color: i == 0 ? WW.accent : WW.field),
                      shape: const StadiumBorder(),
                      visualDensity: VisualDensity.compact,
                    ),
                  ),
                if (onNew != null)
                  ActionChip(
                    avatar: const Icon(Icons.edit_square, size: 16, color: WW.body),
                    label: const Text('محادثة جديدة'),
                    onPressed: busy ? null : onNew,
                    backgroundColor: Colors.white,
                    labelStyle: const TextStyle(fontSize: 13, color: WW.body, fontFamily: WW.font),
                    side: const BorderSide(color: WW.field),
                    shape: const StadiumBorder(),
                    visualDensity: VisualDensity.compact,
                  ),
              ]),
            ),
          Container(
            padding: const EdgeInsets.all(5),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(26),
              border: Border.all(color: WW.field),
              boxShadow: const [BoxShadow(color: Color(0x0D141428), blurRadius: 10, offset: Offset(0, 2))],
            ),
            child: Row(children: [
              IconButton(
                tooltip: 'أرفق فاتورة',
                onPressed: busy ? null : onAttach,
                icon: const Icon(Icons.add_rounded, size: 22),
                color: WW.body,
              ),
              Expanded(
                child: TextField(
                  controller: controller,
                  minLines: 1,
                  maxLines: 4,
                  textInputAction: TextInputAction.send,
                  onSubmitted: (_) => onSend(),
                  style: const TextStyle(fontSize: 15),
                  decoration: InputDecoration(
                    hintText: listening ? 'عم بسمعك…' : 'اكتب لـ WattWise…',
                    hintStyle: const TextStyle(color: WW.muted),
                    border: InputBorder.none,
                    isDense: true,
                    contentPadding: const EdgeInsets.symmetric(horizontal: 4, vertical: 10),
                  ),
                ),
              ),
              IconButton(
                tooltip: listening ? 'إيقاف' : 'تحدّث',
                onPressed: busy ? null : onMic,
                icon: Icon(listening ? Icons.stop_rounded : Icons.mic_none_rounded, size: 22),
                color: listening ? WW.red : WW.body,
              ),
              SizedBox(
                width: 40,
                height: 40,
                child: IconButton.filled(
                  tooltip: 'أرسل',
                  onPressed: busy ? null : onSend,
                  style: IconButton.styleFrom(backgroundColor: WW.ink, foregroundColor: Colors.white, disabledBackgroundColor: WW.muted),
                  icon: const Icon(Icons.arrow_upward_rounded, size: 20),
                ),
              ),
            ]),
          ),
        ]),
      );
}
