// Which server the app talks to: the online one (Render) or a local one (the laptop on
// the same Wi-Fi). The owner picks it in the sheet below, opened from the button in the
// header. The choice is saved and the app never leaves it on its own.

import 'package:material_ui/material_ui.dart';

import 'discovery.dart';
import 'theme.dart';

/// True for an address on the local network (the laptop), false for one on the internet.
bool isLocalUrl(String url) {
  final host = Uri.tryParse(url)?.host ?? '';
  return host == 'localhost' ||
      host.endsWith('.local') ||
      RegExp(r'^(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)').hasMatch(host);
}

/// Cleans a typed address: "192.168.1.10" becomes "http://192.168.1.10:8000".
/// Returns null when it is not an address.
String? cleanServerUrl(String typed) {
  var text = typed.trim().replaceAll(RegExp(r'/+$'), '');
  if (text.isEmpty) return null;
  if (!text.contains('://')) {
    final local = isLocalUrl('http://$text');
    text = '${local ? 'http' : 'https'}://$text';
    if (local && !Uri.parse(text).hasPort) text = '$text:8000';
  }
  final uri = Uri.tryParse(text);
  if (uri == null || uri.host.isEmpty || !uri.scheme.startsWith('http')) return null;
  return text;
}

/// Small button in the header: says where the app is connected. Tap to change it.
class ServerButton extends StatelessWidget {
  const ServerButton({super.key, required this.url, required this.offline, required this.onTap});
  final String url;
  final bool offline; // the server does not answer right now
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final local = isLocalUrl(url);
    final color = offline ? WW.red : WW.accentInk;
    return Tooltip(
      message: 'غيّر السيرفر',
      child: Material(
        color: offline ? WW.redBg : WW.accentBg,
        shape: const StadiumBorder(),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsetsDirectional.fromSTEB(12, 9, 8, 9),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Icon(local ? Icons.wifi_rounded : Icons.cloud_outlined, size: 17, color: color),
              const SizedBox(width: 6),
              Text(local ? 'محلي' : 'أونلاين', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: color)),
              Icon(Icons.expand_more_rounded, size: 18, color: color),
            ]),
          ),
        ),
      ),
    );
  }
}

/// Choose the server: online, local, QR code, or a typed address.
/// Closes with the chosen address, or [scan] when the owner wants to scan the QR code.
class ServerSheet extends StatefulWidget {
  const ServerSheet({
    super.key,
    required this.notFound,
    required this.current,
    required this.cloud,
    required this.lastLocal,
    required this.scan,
    this.check = isWattWise,
    this.search = findServer,
  });
  final bool notFound;
  final String? current; // the server in use now
  final String cloud, lastLocal, scan;
  // Replaced by fakes in the tests.
  final Future<bool> Function(String url) check;
  final Future<String?> Function() search;

  @override
  State<ServerSheet> createState() => _ServerSheetState();
}

class _ServerSheetState extends State<ServerSheet> {
  late final ctrl = TextEditingController(text: widget.lastLocal);
  bool busy = false;
  String msg = '';

  @override
  void dispose() {
    ctrl.dispose();
    super.dispose();
  }

  /// Runs [find]; closes the sheet with the address it gives, or shows [error].
  Future<void> _try(Future<String?> Function() find, String error) async {
    setState(() { busy = true; msg = ''; });
    final url = await find();
    if (!mounted) return;
    if (url != null) return Navigator.pop(context, url);
    setState(() { busy = false; msg = error; });
  }

  /// The last laptop address first; if it changed, look for the laptop on the Wi-Fi.
  void _local() => _try(() async {
        if (widget.lastLocal.isNotEmpty && await widget.check(widget.lastLocal)) return widget.lastLocal;
        return widget.search();
      }, 'لم أجد السيرفر المحلي. تأكد أن WattWise يعمل على اللابتوب، وأن الهاتف على نفس شبكة Wi-Fi، أو امسح رمز QR.');

  void _typed() {
    final url = cleanServerUrl(ctrl.text);
    if (url == null) {
      setState(() => msg = 'اكتب عنوانًا مثل 192.168.1.10');
      return;
    }
    _try(() async => await widget.check(url) ? url : null, 'لا يوجد رد من $url');
  }

  Widget _option(String title, String sub, IconData icon, bool selected, VoidCallback onTap) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Material(
          color: selected ? WW.accentBg : Colors.white,
          shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(16), side: BorderSide(color: selected ? WW.accent : WW.line, width: selected ? 1.5 : 1)),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: busy ? null : onTap,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              child: Row(children: [
                Icon(icon, size: 22, color: selected ? WW.accentInk : WW.ink),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
                    Text(sub, style: const TextStyle(fontSize: 12.5, color: WW.sub)),
                  ]),
                ),
                if (selected) const Icon(Icons.check_circle_rounded, size: 22, color: WW.accentInk),
              ]),
            ),
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final now = widget.current;
    final local = now != null && isLocalUrl(now);
    return Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.of(context).viewInsets.bottom),
      child: SafeArea(
        top: false,
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 12, 20, 22),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Center(child: Container(width: 40, height: 5, decoration: BoxDecoration(color: const Color(0xFFDCDCE3), borderRadius: BorderRadius.circular(3)))),
            const SizedBox(height: 14),
            Text(widget.notFound ? 'تعذّر الوصول إلى السيرفر' : 'على أي سيرفر تريد العمل؟',
                style: TextStyle(fontSize: 21, fontWeight: FontWeight.w700, color: widget.notFound ? WW.red : WW.ink)),
            if (now != null)
              Text.rich(
                TextSpan(children: [const TextSpan(text: 'المستخدم الآن: '), TextSpan(text: '\u2066$now\u2069')]),
                style: const TextStyle(fontSize: 12.5, color: WW.sub),
              ),
            const SizedBox(height: 14),
            _option('أونلاين', 'السيرفر على الإنترنت، يعمل من أي مكان', Icons.cloud_outlined, now == widget.cloud, () => Navigator.pop(context, widget.cloud)),
            _option('محلي', 'اللابتوب على نفس شبكة Wi-Fi، دون إنترنت', Icons.wifi_rounded, local, _local),
            _option('امسح رمز QR', 'من لوحة التحكم على اللابتوب', Icons.qr_code_2_rounded, false, () => Navigator.pop(context, widget.scan)),
            const SizedBox(height: 6),
            const Text('أو اكتب العنوان بنفسك', style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
            const SizedBox(height: 6),
            Row(children: [
              Expanded(
                child: TextField(
                  controller: ctrl,
                  textDirection: TextDirection.ltr,
                  keyboardType: TextInputType.url,
                  autocorrect: false,
                  decoration: wwField('192.168.1.10'),
                  onSubmitted: (_) => busy ? null : _typed(),
                ),
              ),
              const SizedBox(width: 8),
              WWButton('اتصل', busy ? null : _typed, height: 52, radius: 14),
            ]),
            if (busy) ...[
              const SizedBox(height: 12),
              const Row(children: [
                SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2.5, color: WW.accentDeep)),
                SizedBox(width: 10),
                Text('أبحث عن السيرفر…', style: TextStyle(fontSize: 13.5, color: WW.body)),
              ]),
            ],
            if (msg.isNotEmpty) ...[
              const SizedBox(height: 12),
              Text(msg, style: const TextStyle(fontSize: 13.5, height: 1.6, color: WW.red)),
            ],
          ]),
        ),
      ),
    );
  }
}
