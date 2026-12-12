// NILM "fingerprint" card for the phone app.
//
// When a device switches on or off, the meter jumps. While the jump is
// settling, the backend says status = "identifying" and we show
// "جاري التعرّف على البصمة…" with three pulsing dots. When it settles, the
// backend compares the jump with the saved fingerprints and we show the
// result (recognised / known / unknown). Data comes from st['identify'],
// built by backend/nilm.py identify_state(). Information only: nothing here
// switches a device.

import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../theme.dart';

class IdentifyCard extends StatelessWidget {
  const IdentifyCard({super.key, required this.f});
  final Map<String, dynamic> f;

  static String _w(num? v) {
    final n = (v ?? 0).round();
    return '${n > 0 ? '+' : n < 0 ? '−' : ''}${n.abs()} W';
  }

  @override
  Widget build(BuildContext context) {
    final room = f['room_name'] as String?;
    final where = room != null ? ' في $room' : '';
    if (f['status'] == 'identifying') {
      return WWBox(
        color: WW.accentBg,
        border: WW.accent,
        borderWidth: 1.5,
        radius: 20,
        padding: 14,
        child: Row(children: [
          const _Dots(),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Text('جاري التعرّف على البصمة…', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: WW.accentInk)),
              const SizedBox(height: 2),
              Text.rich(TextSpan(children: [
                TextSpan(text: 'تغيّر العدّاد$where '),
                TextSpan(text: _w(f['delta_w'] as num?), style: WW.mono),
                TextSpan(text: f['ai'] == true
                    ? '. لا توجد بصمة محفوظة تطابقه، فالذكاء الاصطناعي يحلّل الواط ومعامل القدرة والغرفة والوقت ليعرف ما هو.'
                    : '. أنتظر حتى يثبت لأقارنه بالبصمات المحفوظة.'),
              ]), style: const TextStyle(fontSize: 13, height: 1.6, color: WW.body)),
            ]),
          ),
        ]),
      );
    }
    final outcome = f['outcome'] as String?;
    final ok = outcome == 'recognised' || outcome == 'known' || outcome == 'teach';
    final unknown = outcome == 'unknown';
    final head = switch (outcome) {
      'recognised' || 'known' => 'تعرّفت على البصمة',
      'unknown' => 'جهاز بلا بصمة محفوظة',
      'teach' => 'التقطت بصمة جديدة',
      _ => 'انتهى الفحص',
    };
    final (Color bg, Color border, Color fg, IconData icon) = ok
        ? (WW.greenBg, WW.greenBright, WW.green, Icons.check_rounded)
        : unknown
            ? (WW.pendingBg, WW.warnBorder, WW.pendingFg, Icons.help_outline_rounded)
            : (Colors.white, WW.line, WW.sub, Icons.more_horiz_rounded);
    final pf = f['pf'] as num?;
    return WWBox(
      color: bg,
      border: border,
      borderWidth: 1.5,
      radius: 20,
      padding: 14,
      child: Row(children: [
        IconTile(icon: icon, bg: Colors.white, fg: fg, size: 36, iconSize: 20, radius: 18),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Flexible(child: Text('$head: ${f['title'] ?? ''}', style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: fg))),
              if (unknown && f['by'] != null) ...[
                const SizedBox(width: 6),
                Pill(f['by'] == 'ai' ? 'AI' : 'قواعد', size: 11),
              ],
            ]),
            const SizedBox(height: 2),
            Text.rich(TextSpan(children: [
              TextSpan(text: _w(f['step_w'] as num?), style: WW.mono),
              if (pf != null) TextSpan(text: ' · PF ${WW.fmt(pf, 2)}', style: WW.mono),
              TextSpan(text: '$where · ${f['detail'] ?? ''}'),
            ]), style: const TextStyle(fontSize: 13, height: 1.6, color: WW.body)),
          ]),
        ),
      ]),
    );
  }
}

/// Three dots that pulse one after the other ("thinking").
class _Dots extends StatefulWidget {
  const _Dots();

  @override
  State<_Dots> createState() => _DotsState();
}

class _DotsState extends State<_Dots> with SingleTickerProviderStateMixin {
  late final AnimationController c = AnimationController(vsync: this, duration: const Duration(milliseconds: 1100))..repeat();

  @override
  void dispose() {
    c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Container(
        width: 36,
        height: 36,
        decoration: const BoxDecoration(color: Colors.white, shape: BoxShape.circle),
        alignment: Alignment.center,
        child: AnimatedBuilder(
          animation: c,
          builder: (_, _) => Row(mainAxisSize: MainAxisSize.min, children: [
            for (var i = 0; i < 3; i++) ...[
              if (i > 0) const SizedBox(width: 3),
              Opacity(
                opacity: 0.35 + 0.65 * (0.5 - 0.5 * math.cos((c.value - i * 0.15) * 2 * math.pi)),
                child: Container(width: 6, height: 6, decoration: const BoxDecoration(color: WW.accentInk, shape: BoxShape.circle)),
              ),
            ],
          ]),
        ),
      );
}
