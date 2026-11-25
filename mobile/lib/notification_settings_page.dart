import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show kIsWeb;

import 'notification_device_controller.dart';

class NotificationSettingsPage extends StatefulWidget {
  const NotificationSettingsPage({super.key, required this.controller});
  final NotificationDeviceController controller;

  @override
  State<NotificationSettingsPage> createState() =>
      _NotificationSettingsPageState();
}

class _NotificationSettingsPageState extends State<NotificationSettingsPage> {
  StreamSubscription<void>? _changes;
  @override
  void initState() {
    super.initState();
    _changes = widget.controller.changes.listen((_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    _changes?.cancel();
    super.dispose();
  }

  Future<void> _run(Future<void> Function() action) async {
    await action();
    if (mounted && widget.controller.expired) Navigator.of(context).pop(true);
  }

  @override
  Widget build(BuildContext context) {
    final controller = widget.controller;
    return Scaffold(
      appBar: AppBar(title: const Text('Notificaciones')),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          if (kIsWeb) ...[
            const Icon(Icons.phone_android_outlined, size: 40),
            const SizedBox(height: 20),
            const Text(
              'Los avisos en este navegador',
              style: TextStyle(fontSize: 22),
            ),
            const SizedBox(height: 16),
            const Text(
              'Puedes consultar los avisos del club desde el menú Avisos. Las notificaciones del dispositivo están disponibles en la aplicación Android de este prototipo.',
            ),
          ] else ...[
            const Text(
              'Avisos en este dispositivo',
              style: TextStyle(fontSize: 22),
            ),
            const SizedBox(height: 16),
            const Text(
              'El permiso es opcional. Puedes seguir consultando los avisos del club dentro de la app.',
            ),
            const SizedBox(height: 20),
            if (controller.busy) ...[
              const LinearProgressIndicator(),
              const SizedBox(height: 12),
              const Text('Comprobando este dispositivo…'),
            ],
            if (controller.message != null) ...[
              const SizedBox(height: 16),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Row(
                    children: [
                      Icon(
                        controller.enabled
                            ? Icons.notifications_active_outlined
                            : Icons.info_outline,
                        color: controller.enabled
                            ? Theme.of(context).colorScheme.primary
                            : null,
                      ),
                      const SizedBox(width: 12),
                      Expanded(child: Text(controller.message!)),
                    ],
                  ),
                ),
              ),
            ],
            const SizedBox(height: 20),
            if (!controller.canDisable)
              FilledButton.icon(
                onPressed: controller.busy
                    ? null
                    : () => _run(controller.activate),
                icon: const Icon(Icons.notifications_outlined),
                label: const Text('Activar en este dispositivo'),
              ),
            if (controller.canDisable)
              OutlinedButton.icon(
                onPressed: controller.busy
                    ? null
                    : () => _run(controller.deactivate),
                icon: const Icon(Icons.notifications_off_outlined),
                label: Text(
                  controller.enabled
                      ? 'Desactivar en este dispositivo'
                      : 'Reintentar desactivación',
                ),
              ),
          ],
        ],
      ),
    );
  }
}
