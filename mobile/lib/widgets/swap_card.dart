// "A different device on the fan's socket?" card (backend/swap.py).
//
// When a relay switches and the meter's jump does not match the device that
// socket is supposed to feed (a phone charger plugged in where the fan was),
// the backend asks the owner. The guesses come from the fingerprint (rules or
// AI). "أضِفه" moves the relay to the new device; "لا" keeps the old device and
// updates its fingerprint. Nothing switches by itself.

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../theme.dart';

class SwapCard extends StatelessWidget {
  const SwapCard({super.key, required this.s, required this.api, required this.run});
  final Map<String, dynamic> s;
  final WattWiseApi api;
  final Future<void> Function(Future<void> Function()) run;

  @override
  Widget build(BuildContext context) {
    final id = s['id'] as int;
    final guesses = ((s['guess'] as List?) ?? const []).cast<Map<String, dynamic>>().take(2).toList();
    final back = s['back_name'] as String?;
    final pf = s['pf'] as num?;
    final dev = '${s['device_name']}';
    return WWBox(
      color: Colors.white,
      border: WW.accent,
      borderWidth: 1.5,
      radius: 20,
      padding: 16,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('على ${s['socket']} جهاز آخر غير $dev', style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
        const SizedBox(height: 6),
        Text(
          'العدّاد قاس ${(s['watts'] as num).round()} W${pf != null ? ' · PF ${pf.toStringAsFixed(2)}' : ''} لمّا تحرّك الريليه، '
          'وبصمة $dev ${s['expected_w']} W. '
          '${back != null ? 'بصمته تطابق $back اللي عندنا. نحطّه على هذا المخرج؟' : 'غالبًا ${guesses.isEmpty ? 'جهاز' : guesses.first['label']}${s['by'] == 'ai' ? ' (AI)' : ''}. هل هو جهاز جديد؟'}',
          style: const TextStyle(fontSize: 14, height: 1.6, color: WW.body),
        ),
        if (s['ai_reason'] != null) ...[
          const SizedBox(height: 4),
          Text('${s['ai_reason']}', style: const TextStyle(fontSize: 13, height: 1.6, color: WW.sub)),
        ],
        const SizedBox(height: 12),
        if (back != null)
          WWButton('نعم، $back', () => run(() => api.swapAccept(id)), kind: BtnKind.accent, height: 46)
        else
          for (final (i, g) in guesses.indexed) ...[
            if (i > 0) const SizedBox(height: 8),
            WWButton('أضِفه: ${g['label']}', () => run(() => api.swapAccept(id, kind: '${g['kind']}', name: '${g['label']}')),
                kind: i == 0 ? BtnKind.accent : BtnKind.outline, height: 46),
          ],
        const SizedBox(height: 8),
        WWButton('لا، هو نفس $dev', () => run(() => api.swapDismiss(id)), kind: BtnKind.ghost, height: 44),
      ]),
    );
  }
}
