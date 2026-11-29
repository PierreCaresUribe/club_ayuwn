import 'package:flutter/material.dart';

/// Presentation only: all values and actions belong to the authenticated screen.
class HomeWelcome extends StatelessWidget {
  const HomeWelcome({
    super.key,
    required this.role,
    required this.title,
    required this.description,
  });
  final String role;
  final String title;
  final String description;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.all(24),
      decoration: BoxDecoration(
        color: colors.primaryContainer,
        borderRadius: BorderRadius.circular(24),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(Icons.sports_gymnastics, color: colors.onPrimaryContainer),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  role,
                  style: TextStyle(
                    color: colors.onPrimaryContainer,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 18),
          Text(
            title,
            style: Theme.of(context).textTheme.headlineSmall?.copyWith(
              fontWeight: FontWeight.w700,
              color: colors.onPrimaryContainer,
            ),
          ),
          const SizedBox(height: 10),
          Text(description, style: TextStyle(color: colors.onPrimaryContainer)),
        ],
      ),
    );
  }
}

class HomeNoticeSummary extends StatelessWidget {
  const HomeNoticeSummary({
    super.key,
    required this.unread,
    required this.onOpen,
  });
  final int? unread;
  final VoidCallback onOpen;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final count = unread;
    return Card.outlined(
      key: const ValueKey('home-notice-summary'),
      margin: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onOpen,
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: colors.secondaryContainer,
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Icon(
                  count == 0
                      ? Icons.notifications_none
                      : Icons.notifications_active_outlined,
                  color: colors.onSecondaryContainer,
                ),
              ),
              const SizedBox(width: 16),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      count == null
                          ? 'Mantente al día'
                          : count == 0
                          ? 'Estás al día'
                          : '$count ${count == 1 ? 'aviso sin leer' : 'avisos sin leer'}',
                      key: const ValueKey('home-unread-status'),
                      style: Theme.of(context).textTheme.titleMedium
                          ?.copyWith(fontWeight: FontWeight.w600),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      count == 0
                          ? 'No tienes avisos sin leer.'
                          : count == null
                          ? 'Consulta las novedades del club.'
                          : 'Revisa las novedades que tienes pendientes.',
                    ),
                    const SizedBox(height: 10),
                    Text(
                      'Ver avisos',
                      style: TextStyle(
                        color: colors.primary,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              const Icon(Icons.chevron_right),
            ],
          ),
        ),
      ),
    );
  }
}

typedef HomeAction = (String, String, IconData, VoidCallback);

/// Measures shared text areas rather than clipping large accessibility text.
class HomeActionGrid extends StatelessWidget {
  const HomeActionGrid({super.key, required this.actions});
  final List<HomeAction> actions;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final columns = constraints.maxWidth >= 760
          ? (actions.length == 4 ? 4 : 3)
          : (constraints.maxWidth >= 330 ? 2 : 1);
      final width = (constraints.maxWidth - 12 * (columns - 1)) / columns;
      final theme = Theme.of(context);
      final titleStyle = theme.textTheme.titleMedium?.copyWith(
        fontWeight: FontWeight.w600,
      );
      final subtitleStyle = theme.textTheme.bodyMedium;
      double textHeight(String text, TextStyle? style) {
        final painter = TextPainter(
          text: TextSpan(text: text, style: style),
          textDirection: Directionality.of(context),
          textScaler: MediaQuery.textScalerOf(context),
          locale: Localizations.maybeLocaleOf(context),
        )..layout(maxWidth: width - 36);
        final height = painter.height.ceilToDouble();
        painter.dispose();
        return height;
      }

      var titleHeight = 0.0;
      var subtitleHeight = 0.0;
      for (final (title, subtitle, _, _) in actions) {
        final measuredTitle = textHeight(title, titleStyle);
        final measuredSubtitle = textHeight(subtitle, subtitleStyle);
        if (measuredTitle > titleHeight) titleHeight = measuredTitle;
        if (measuredSubtitle > subtitleHeight)
          subtitleHeight = measuredSubtitle;
      }
      return Wrap(
        spacing: 12,
        runSpacing: 12,
        children: [
          for (final (title, subtitle, icon, action) in actions)
            SizedBox(
              width: width,
              child: Card.outlined(
                key: ValueKey('home-action-$title'),
                margin: EdgeInsets.zero,
                clipBehavior: Clip.antiAlias,
                child: InkWell(
                  onTap: action,
                  child: Padding(
                    padding: const EdgeInsets.all(18),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Container(
                          padding: const EdgeInsets.all(10),
                          decoration: BoxDecoration(
                            color: theme.colorScheme.secondaryContainer,
                            borderRadius: BorderRadius.circular(14),
                          ),
                          child: Icon(
                            icon,
                            size: 26,
                            color: theme.colorScheme.onSecondaryContainer,
                          ),
                        ),
                        const SizedBox(height: 16),
                        SizedBox(
                          height: titleHeight,
                          child: Text(title, style: titleStyle),
                        ),
                        const SizedBox(height: 6),
                        SizedBox(
                          height: subtitleHeight,
                          child: Text(subtitle, style: subtitleStyle),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
        ],
      );
    },
  );
}
