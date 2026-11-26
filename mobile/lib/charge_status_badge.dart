import 'package:flutter/material.dart';

class ChargeStatusBadge extends StatelessWidget {
  const ChargeStatusBadge({
    super.key,
    required this.status,
    required this.label,
  });

  final String? status;
  final String label;

  @override
  Widget build(BuildContext context) {
    final (background, foreground, border, icon) = switch (status) {
      'cancelled' => (
        const Color(0xFFF0ECEF),
        const Color(0xFF614654),
        const Color(0xFFCBBCC5),
        Icons.cancel_outlined,
      ),
      'paid' => (
        const Color(0xFFE8F5E9),
        const Color(0xFF1B5E20),
        const Color(0xFFA5D6A7),
        Icons.check_circle_outline,
      ),
      'pending' => (
        const Color(0xFFFFF8CC),
        const Color(0xFF6B4F00),
        const Color(0xFFE8C867),
        Icons.schedule,
      ),
      'overdue' => (
        const Color(0xFFFFE8B3),
        const Color(0xFF7A4000),
        const Color(0xFFD7A648),
        Icons.warning_amber_rounded,
      ),
      'scheduled' => (
        const Color(0xFFEAF0F6),
        const Color(0xFF324B64),
        const Color(0xFFC2CFDD),
        Icons.event_outlined,
      ),
      'no_charge' => (
        const Color(0xFFEAF4F2),
        const Color(0xFF285E53),
        const Color(0xFFAED2CB),
        Icons.volunteer_activism_outlined,
      ),
      _ => (
        const Color(0xFFF1F3F5),
        const Color(0xFF454B54),
        const Color(0xFFCFD4DA),
        Icons.info_outline,
      ),
    };

    final darkColors = Theme.of(context).brightness == Brightness.dark
        ? ColorScheme.fromSeed(
            seedColor: foreground,
            brightness: Brightness.dark,
          )
        : null;
    final textColor = darkColors?.onPrimaryContainer ?? foreground;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: darkColors?.primaryContainer ?? background,
        border: Border.all(color: darkColors?.outline ?? border),
        borderRadius: BorderRadius.circular(14),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 20, color: textColor),
          const SizedBox(width: 8),
          Flexible(
            child: Text(
              label,
              style: Theme.of(context).textTheme.labelLarge
                  ?.copyWith(color: textColor, fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
    );
  }
}
