import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Only the theme name is stored locally; no account or session data.
class AppearanceController extends ChangeNotifier {
  static const preferenceKey = 'club_appearance_v1';
  ThemeMode _mode = ThemeMode.light;
  int _revision = 0;
  bool _disposed = false;
  Future<void> _saving = Future<void>.value();

  ThemeMode get mode => _mode;

  Future<void> load() async {
    final revision = _revision;
    try {
      final preferences = await SharedPreferences.getInstance();
      final value = preferences.getString(preferenceKey);
      if (_disposed || revision != _revision) return;
      if (value == 'dark' || value == 'light') {
        _mode = value == 'dark' ? ThemeMode.dark : ThemeMode.light;
        notifyListeners();
      }
    } catch (_) {
      // A blocked preference store must not prevent opening the application.
    }
  }

  Future<void> setMode(ThemeMode mode) {
    if (_disposed || !{ThemeMode.light, ThemeMode.dark}.contains(mode)) {
      return Future<void>.value();
    }
    _revision++;
    _mode = mode;
    notifyListeners();
    // Serialize rapid clicks so the last selected theme is also the last saved.
    _saving = _saving.then((_) async {
      try {
        final preferences = await SharedPreferences.getInstance();
        await preferences.setString(preferenceKey, mode.name);
      } catch (_) {
        // The chosen appearance still applies to the current open app.
      }
    });
    return _saving;
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}

class AppearanceScope extends InheritedNotifier<AppearanceController> {
  const AppearanceScope({
    super.key,
    required AppearanceController controller,
    required super.child,
  }) : super(notifier: controller);

  static AppearanceController? maybeOf(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AppearanceScope>()?.notifier;
}

ThemeData clubTheme(Brightness brightness) => ThemeData(
  colorScheme: ColorScheme.fromSeed(
    seedColor: const Color(0xFF225A50),
    brightness: brightness,
  ),
  inputDecorationTheme: InputDecorationTheme(
    border: OutlineInputBorder(borderRadius: BorderRadius.circular(14)),
  ),
  filledButtonTheme: FilledButtonThemeData(
    style: FilledButton.styleFrom(
      minimumSize: const Size(0, 48),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
    ),
  ),
);

bool get isDesktopAppearance =>
    kIsWeb ||
    {
      TargetPlatform.windows,
      TargetPlatform.linux,
      TargetPlatform.macOS,
    }.contains(defaultTargetPlatform);

/// PC shortcut. Android and iOS use the appearance settings screen.
class DesktopThemeToggle extends StatelessWidget {
  const DesktopThemeToggle({super.key, this.showLabel = false});
  final bool showLabel;

  @override
  Widget build(BuildContext context) {
    final controller = AppearanceScope.maybeOf(context);
    if (!isDesktopAppearance || controller == null)
      return const SizedBox.shrink();
    final dark = controller.mode == ThemeMode.dark;
    final label = dark ? 'Activar modo claro' : 'Activar modo oscuro';
    final icon = dark ? Icons.light_mode_outlined : Icons.dark_mode_outlined;
    void toggle() =>
        unawaited(controller.setMode(dark ? ThemeMode.light : ThemeMode.dark));
    return showLabel
        ? TextButton.icon(
            onPressed: toggle,
            icon: Icon(icon),
            label: Text(dark ? 'Modo claro' : 'Modo oscuro'),
          )
        : IconButton(tooltip: label, onPressed: toggle, icon: Icon(icon));
  }
}

class AppearanceSettingsPage extends StatelessWidget {
  const AppearanceSettingsPage({super.key});

  @override
  Widget build(BuildContext context) {
    final controller = AppearanceScope.maybeOf(context)!;
    return Scaffold(
      appBar: AppBar(title: const Text('Configuración')),
      body: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 650),
          child: ListView(
            padding: const EdgeInsets.all(24),
            children: [
              Text(
                'Apariencia',
                style: Theme.of(context).textTheme.headlineSmall,
              ),
              const SizedBox(height: 12),
              const Text('Elige cómo se ve Club Ayüwn en este dispositivo.'),
              const SizedBox(height: 24),
              SegmentedButton<ThemeMode>(
                segments: const [
                  ButtonSegment(
                    value: ThemeMode.light,
                    label: Text('Claro'),
                    icon: Icon(Icons.light_mode_outlined),
                  ),
                  ButtonSegment(
                    value: ThemeMode.dark,
                    label: Text('Oscuro'),
                    icon: Icon(Icons.dark_mode_outlined),
                  ),
                ],
                selected: {controller.mode},
                onSelectionChanged: (value) =>
                    unawaited(controller.setMode(value.single)),
              ),
              const SizedBox(height: 16),
              const Text('Esta preferencia se conserva al cerrar sesión.'),
            ],
          ),
        ),
      ),
    );
  }
}
